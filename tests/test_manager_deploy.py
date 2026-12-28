import io
import os
import re
import subprocess
import sys
import tarfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import yaml
from starlette.testclient import TestClient

from manager.app import create_app
from test_manager import ManagerTest, Stand


def run_backup(database, key_file):
    env = os.environ | {
        "MANAGER_DATABASE": str(database),
        "MANAGER_FLEET_KEY": str(key_file),
    }
    return subprocess.run(
        [sys.executable, "-m", "manager.backup"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        check=True,
    ).stdout


class Backup(ManagerTest):
    def test_a_backup_restores_the_stands_and_the_fleet_key(self):
        self.stand("a0b1c2d3e4f5").poll()
        self.stand("b0b1c2d3e4f5").poll()

        # The Manager keeps running while the backup is taken.
        archive = run_backup(self.database, self.key_file)

        restored = self.folder / "restored"
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            self.assertEqual(sorted(tar.getnames()), ["fleet_key", "manager.sqlite3"])
            tar.extractall(restored, filter="data")
        client = TestClient(
            create_app(restored / "manager.sqlite3", restored / "fleet_key")
        )
        self.addCleanup(client.close)
        answer = Stand(client, "b0b1c2d3e4f5", boot_id="boot-2").poll()

        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer.json()["stand_number"], 2)


class Compose(unittest.TestCase):

    def setUp(self):
        self.compose = yaml.safe_load((ROOT / "compose.yaml").read_text())
        self.manager = self.compose["services"]["manager"]
        self.labels = self.manager["labels"]

    def routers(self):
        routers = {}
        for key, value in self.labels.items():
            match = re.fullmatch(r"traefik\.http\.routers\.([^.]+)\.(.+)", key)
            if match:
                routers.setdefault(match[1], {})[match[2]] = value
        return routers

    def middleware(self, name):
        prefix = f"traefik.http.middlewares.{name}."
        return {k[len(prefix) :]: v for k, v in self.labels.items() if k.startswith(prefix)}

    def test_basicauth_exceptions(self):
        routers = self.routers()
        public = routers.pop("phosphor-manager-public")
        self.assertNotIn("middlewares", public)
        self.assertIn("tls.certresolver", public)
        host, methods, paths = public["rule"].split(" && ")
        self.assertEqual(host, "Host(`manager.phosphor-phreak.de`)")
        self.assertEqual(methods, "(Method(`GET`) || Method(`HEAD`))")
        self.assertTrue(paths.startswith("(") and paths.endswith(")"))
        self.assertCountEqual(paths[1:-1].split(" || "), [
            "Path(`/`)", "Path(`/api/public/live`)", "Path(`/api/public/map`)", "Path(`/favicon.svg`)",
            "Path(`/static/engine.wasm`)", "PathPrefix(`/static/ui/assets/`)",
            "Path(`/fonts/Hack-Regular.ttf`)", "Path(`/fonts/Jersey10-Regular.ttf`)",
        ])
        stand = [n for n, r in routers.items() if "PathPrefix(`/stand/`)" in r["rule"]]
        self.assertEqual(len(stand), 1)
        self.assertNotIn("middlewares", routers[stand[0]])
        uploads = [n for n, r in routers.items() if "Path(`/api/ci/firmware-bundles`)" in r["rule"]]
        self.assertEqual(len(uploads), 1)
        self.assertIn("Method(`POST`)", routers[uploads[0]]["rule"])
        self.assertNotIn("middlewares", routers[uploads[0]])
        self.assertEqual(routers[uploads[0]]["priority"], "100")
        for name, router in routers.items():
            self.assertIn("Host(`manager.phosphor-phreak.de`)", router["rule"])
            self.assertIn("tls.certresolver", router)
            if name in stand + uploads:
                continue
            self.assertNotIn("PathPrefix", router["rule"])
            middlewares = router["middlewares"].split(",")
            self.assertTrue(
                any("basicauth.users" in self.middleware(m) for m in middlewares),
                f"router {name} has no basicauth",
            )

    def test_upload_configuration_is_optional_and_never_uses_an_operator_or_fleet_secret(self):
        verification = yaml.safe_load((ROOT / "compose.firmware.yaml").read_text())
        self.assertEqual(verification["services"]["manager"]["secrets"], ["firmware_public.pem"])
        overlay = yaml.safe_load((ROOT / "compose.firmware-upload.yaml").read_text())
        self.assertIn("firmware_upload_token", overlay["services"]["manager"]["secrets"])
        self.assertEqual(overlay["secrets"]["firmware_upload_token"]["file"],
                         "/etc/phosphor-phreak/firmware_upload_token")
        self.assertNotIn("firmware_upload_token", self.manager["secrets"])

    def test_the_manager_runs_behind_traefik_only(self):
        self.assertEqual(self.manager["restart"], "unless-stopped")
        self.assertNotIn("ports", self.manager)
        self.assertIn("proxy-net", self.manager["networks"])
        self.assertTrue(self.compose["networks"]["proxy-net"]["external"])
        self.assertEqual(self.labels["traefik.docker.network"], "proxy-net")

    def test_the_database_is_on_a_named_volume_and_the_key_a_secret(self):
        volume, target = self.manager["volumes"][0].split(":")[:2]
        self.assertIn(volume, self.compose["volumes"])
        self.assertEqual(target, "/data")
        self.assertIn("fleet_key", self.manager["secrets"])
        self.assertIn("file", self.compose["secrets"]["fleet_key"])


class Image(unittest.TestCase):
    """The image's preview engine is engine.rs built with the native flags, never a local copy."""

    def stages(self):
        stages = []
        for line in (ROOT / "manager" / "Dockerfile").read_text().splitlines():
            if line.startswith("FROM "):
                stages.append([])
            elif stages and line.strip() and not line.startswith("#"):
                stages[-1].append(line)
        return stages

    def test_runtime_includes_the_shared_bundle_verifier(self):
        self.assertIn("!firmware/bundle.py", (ROOT / ".dockerignore").read_text().splitlines())
        self.assertIn("COPY firmware/bundle.py firmware/", self.stages()[-1])

    def test_the_engine_stage_builds_engine_rs_for_wasm_with_the_native_script(self):
        engine, *_, runtime = self.stages()
        self.assertTrue(
            any(
                "firmware/build-engine.sh" in line and "--target wasm32-unknown-unknown" in line
                for line in engine
                if line.startswith("RUN")
            )
        )
        copied = [line for line in runtime if line.startswith("COPY --from=engine ")]
        self.assertEqual(
            copied, [
                "COPY --from=engine /src/engine.wasm manager/static/engine.wasm",
                "COPY --from=engine /src/firmware/libphosphor.so firmware/libphosphor.so",
            ]
        )

    def test_a_locally_built_engine_stays_out_of_the_build_context_and_git(self):
        ignored = (ROOT / ".dockerignore").read_text().splitlines()
        self.assertIn("manager/static/engine.wasm", ignored)
        for needed in ("!firmware/engine.rs", "!firmware/ffi/*.rs", "!firmware/build-engine.sh",
                       "!firmware/Cargo.toml", "!firmware/ffi/Cargo.toml", "!firmware/Cargo.lock"):
            self.assertIn(needed, ignored)
        self.assertIn("manager/static/engine.wasm", (ROOT / ".gitignore").read_text().splitlines())


if __name__ == "__main__":
    unittest.main()
