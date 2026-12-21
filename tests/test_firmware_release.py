"""Release CLI contract; HTTP fixtures follow GitHub's documented REST API."""

import base64
import hashlib
import json
import os
import subprocess
import sys
import threading
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from test_firmware_bundle import boot_image, partition_table
from test_manager_firmware import application

ROOT = Path(__file__).resolve().parents[1]
REPO = "/repos/CTreffOS/phosphor-phreak"


class GitHub(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        state = self.server.state
        state["requests"].append(("GET", self.path))
        if self.path == REPO:
            data = {"default_branch": "main"}
        elif self.path == REPO + "/immutable-releases":
            if self.headers.get("Authorization") != "Bearer settings-read-only":
                self.send_error(403)
                return
            data = state.get("settings", {"enabled": True, "enforced_by_owner": False})
        elif self.path == REPO + "/branches/main":
            data = {"protected": state["protected"]}
        elif self.path == REPO + "/compare/" + "a" * 40 + "...main":
            data = {"status": state["ancestry"]}
        elif self.path in [REPO + "/releases/tags/v0.4.0", REPO + "/releases/1"]:
            data = state["release"]
        elif self.path == REPO + "/git/ref/tags/v0.4.0":
            data = {"ref": "refs/tags/v0.4.0", "object": {"sha": "a" * 40, "type": "commit"}}
        elif self.path == REPO + "/releases?per_page=100&page=1":
            data = []
        elif self.path == REPO + "/actions/runs/123/artifacts?per_page=100&page=1":
            data = {"artifacts": state["artifacts"]}
        elif self.path == REPO + "/releases/assets/2":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(state["bundle"])
            return
        else:
            data = None
        self.send_response(404 if data is None else 200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_POST(self):
        state = self.server.state
        data = self.rfile.read(int(self.headers["Content-Length"]))
        state["requests"].append(("POST", self.path))
        if self.path == REPO + "/releases":
            self.assert_draft(data)
            state["release"] = {
                "id": 1, "tag_name": "v0.4.0", "draft": True, "immutable": False,
                "assets": [], "upload_url": state["api"] + "/uploads{?name,label}",
            }
            response, status = state["release"], 201
        elif self.path == "/uploads?name=firmware-0.4.0.zip":
            state["bundle"] = data
            response = {"id": 2, "name": "firmware-0.4.0.zip", "state": "uploaded"}
            state["release"]["assets"].append(response)
            status = 201
        elif self.path == "/api/ci/firmware-bundles":
            state["deliveries"].append((dict(self.headers), data))
            response, status = state.get("receipt", {}), state["delivery_status"]
        else:
            response, status = {}, 404
        self.send_response(status)
        self.end_headers()
        self.wfile.write(response if isinstance(response, bytes) else json.dumps(response).encode())

    def assert_draft(self, data):
        if json.loads(data) != {
            "tag_name": "v0.4.0", "target_commitish": "a" * 40,
            "name": "Firmware 0.4.0", "draft": True, "prerelease": False,
        }:
            raise AssertionError("Unexpected GitHub Create release request")

    def do_PATCH(self):
        state = self.server.state
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        state["requests"].append(("PATCH", self.path))
        if self.path != REPO + "/releases/1" or data != {"draft": False}:
            self.send_error(400)
            return
        state["release"].update(draft=False, immutable=True)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(state["release"]).encode())


class ReleaseCLI(unittest.TestCase):
    def setUp(self):
        self.state = {"protected": True, "ancestry": "ahead", "release": None,
                      "artifacts": [], "requests": []}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
        self.server.state = self.state
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.api = f"http://127.0.0.1:{self.server.server_port}"
        self.state.update(api=self.api, deliveries=[], delivery_status=201)

    def cli(self, *args, **env):
        return subprocess.run(
            [sys.executable, "-m", "firmware.release", *args], cwd=ROOT,
            env=os.environ | {
                "GITHUB_REPOSITORY": "CTreffOS/phosphor-phreak",
                "GITHUB_REF_NAME": "v0.4.0", "GITHUB_SHA": "a" * 40,
                "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1",
                "GITHUB_EVENT_NAME": "push", "GITHUB_REF_PROTECTED": "true",
                "GITHUB_REF_TYPE": "tag", "GITHUB_API_URL": self.api,
                "GITHUB_TOKEN": "github-test-token",
                "FIRMWARE_SETTINGS_TOKEN": "settings-read-only",
            } | env, capture_output=True, text=True,
        )

    def test_only_stable_descriptor_sized_tag_versions_are_accepted(self):
        for tag in ["v01.2.3", "v1.02.3", "v1.2.03", "v1.2.3-rc1",
                    "1.2.3", "v" + "1" * 28 + ".0.0", "v1.2.3\n"]:
            with self.subTest(tag=tag):
                result = self.cli("plan", GITHUB_REF_NAME=tag)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("stable version", result.stderr)

    def test_preflight_requires_canonical_protected_tag_on_protected_default_branch(self):
        result = self.cli("plan")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("source=build", result.stdout)
        for env in [
            {"GITHUB_REPOSITORY": "someone/fork"}, {"GITHUB_REF_PROTECTED": "false"},
            {"GITHUB_REF_TYPE": "branch"}, {"GITHUB_EVENT_NAME": "workflow_dispatch"},
        ]:
            with self.subTest(env=env):
                result = self.cli("plan", **env)
                self.assertNotEqual(result.returncode, 0)
        self.state["protected"] = False
        self.assertNotEqual(self.cli("plan").returncode, 0)
        self.state["protected"] = True
        for ancestry in ["behind", "diverged"]:
            self.state["ancestry"] = ancestry
            self.assertNotEqual(self.cli("plan").returncode, 0)

    def test_reruns_reuse_durable_release_or_exact_same_run_artifact_never_resign(self):
        self.state["artifacts"] = [{
            "id": 789, "name": "firmware-bundle", "expired": False,
            "workflow_run": {"id": 123, "head_sha": "a" * 40},
        }]
        result = self.cli("plan", GITHUB_RUN_ATTEMPT="2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("source=artifact\nartifact_id=789", result.stdout)
        self.state["artifacts"][0]["expired"] = True
        result = self.cli("plan", GITHUB_RUN_ATTEMPT="2")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to sign again", result.stderr)
        self.assertIn("new version", result.stderr)
        self.state["release"] = {
            "id": 1, "tag_name": "v0.4.0", "draft": False, "immutable": True,
            "assets": [{"id": 2, "name": "firmware-0.4.0.zip", "state": "uploaded"}],
        }
        result = self.cli("plan", GITHUB_RUN_ATTEMPT="3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("source=release", result.stdout)
        self.state["release"]["immutable"] = False
        self.assertNotEqual(self.cli("plan").returncode, 0)

    def test_bundle_cli_publication_and_failed_delivery_retry_keep_exact_bytes(self):
        from firmware.bundle import load

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            private = rsa.generate_private_key(65537, 3072)
            key, public = root / "key.pem", root / "public.pem"
            key.write_bytes(private.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption()))
            public.write_bytes(private.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
            (root / "phosphor_phreak.bin").write_bytes(application(usb4=True))
            (root / "bootloader").mkdir()
            (root / "bootloader/bootloader.bin").write_bytes(boot_image())
            (root / "partition_table").mkdir()
            (root / "partition_table/partition-table.bin").write_bytes(partition_table())
            (root / "ota_data_initial.bin").write_bytes(b"\xff" * 8192)
            signed = subprocess.run([
                sys.executable, "-I", "-m", "espsecure", "sign_data", "--version", "2",
                "--keyfile", str(key), "--output", str(root / "signed.bin"),
                str(root / "phosphor_phreak.bin"),
            ], capture_output=True, text=True)
            self.assertEqual(signed.returncode, 0, signed.stderr)
            bundle = root / "firmware-0.4.0.zip"
            assembled = subprocess.run([
                sys.executable, "-m", "firmware.bundle", "--build", str(root),
                "--key", str(key), "--source-commit", "a" * 40, "--output", str(bundle),
            ], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(assembled.returncode, 0, assembled.stderr)
            verified = load(bundle, public.read_bytes())
            self.assertEqual(verified["version"], "0.4.0")
            saved = bundle.read_bytes()
            key.unlink()  # Publication and retries cannot sign.
            env = {
                "MANAGER_FIRMWARE_UPLOAD_URL": self.api + "/api/ci/firmware-bundles",
                "MANAGER_FIRMWARE_UPLOAD_TOKEN": "upload-only-test-token",
            }
            args = ["publish", "--bundle", str(bundle), "--public-key", str(public)]
            for settings in (None, {"enabled": False}, {}):
                self.state["settings"] = settings
                refused = self.cli(*args, **env)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("immutable releases", refused.stderr)
                self.assertTrue(self.state["release"]["draft"])
                self.assertFalse(self.state["deliveries"])
                self.assertNotIn(("PATCH", REPO + "/releases/1"), self.state["requests"])
            del self.state["settings"]
            self.state["delivery_status"] = 503
            failed = self.cli(*args, **env)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("Release retained", failed.stderr)
            self.assertTrue(self.state["release"]["immutable"])
            self.assertEqual(self.state["bundle"], saved)
            self.state["delivery_status"] = 200
            receipt = {"bundle": True, "bundle_id": verified["identity"], "version": "0.4.0",
                       "source_commit": "a" * 40, "sha256": hashlib.sha256(verified["application"]).hexdigest()}
            self.state["receipt"] = receipt
            bundle.unlink()  # Expired Actions artifacts do not prevent delivery.
            retry = self.cli(*args, **env)
            self.assertEqual(retry.returncode, 0, retry.stderr)
            self.assertEqual([body for _, body in self.state["deliveries"]], [saved, saved])
            for headers, _ in self.state["deliveries"]:
                self.assertEqual(headers["Authorization"], "Bearer upload-only-test-token")
                self.assertEqual(headers["Content-Type"], "application/zip")
            writes = [r for r in self.state["requests"] if r[0] != "GET"]
            self.assertEqual(writes, [
                ("POST", REPO + "/releases"), ("POST", "/uploads?name=firmware-0.4.0.zip"),
                ("PATCH", REPO + "/releases/1"),
                ("POST", "/api/ci/firmware-bundles"), ("POST", "/api/ci/firmware-bundles"),
            ])
            self.state["delivery_status"] = 201
            self.assertEqual(self.cli(*args, **env).returncode, 0)
            for status, body in [(202, receipt), (200, {}), (201, b"not JSON"), (200, []),
                                 *((200, receipt | {field: "wrong"}) for field in receipt)]:
                with self.subTest(status=status, body=body):
                    self.state.update(delivery_status=status, receipt=body)
                    result = self.cli(*args, **env)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Release retained", result.stderr)
                    self.assertEqual(self.state["deliveries"][-1][1], saved)

    def test_conflicting_published_bundle_is_never_replaced_or_delivered(self):
        from test_firmware_bundle import bundle_files, make_bundle

        private = rsa.generate_private_key(65537, 3072)
        files = bundle_files(private)
        self.state["bundle"] = make_bundle(private, files)
        self.state["release"] = {
            "id": 1, "tag_name": "v0.4.0", "draft": False, "immutable": True,
            "assets": [{"id": 2, "name": "firmware-0.4.0.zip", "state": "uploaded"}],
        }
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            bundle, public = root / "bundle.zip", root / "public.pem"
            bundle.write_bytes(make_bundle(private, files | {"bootloader.bin": boot_image(2)}))
            public.write_bytes(private.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
            result = self.cli("publish", "--bundle", str(bundle), "--public-key", str(public))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("never overwrite", result.stderr)
            self.assertTrue(all(method == "GET" for method, _ in self.state["requests"]))
            self.assertFalse(self.state["deliveries"])

    def test_existing_draft_cannot_publish_unrelated_assets(self):
        from test_firmware_bundle import make_bundle

        private = rsa.generate_private_key(65537, 3072)
        self.state["bundle"] = make_bundle(private)
        self.state["release"] = {
            "id": 1, "tag_name": "v0.4.0", "draft": True, "immutable": False,
            "assets": [{"id": 2, "name": "firmware-0.4.0.zip", "state": "uploaded"},
                       {"id": 3, "name": "unreviewed.bin", "state": "uploaded"}],
        }
        with tempfile.TemporaryDirectory() as folder:
            bundle, public = Path(folder) / "bundle.zip", Path(folder) / "public.pem"
            bundle.write_bytes(self.state["bundle"])
            public.write_bytes(private.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
            result = self.cli("publish", "--bundle", str(bundle), "--public-key", str(public))
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(self.state["release"]["draft"])
            self.assertTrue(all(method == "GET" for method, _ in self.state["requests"]))


class Workflow(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / ".github/workflows/firmware.yml").read_text()
        self.workflow = yaml.safe_load(self.text)
        self.jobs = self.workflow["jobs"]

    def test_tag_is_the_only_authorization_and_jobs_isolate_credentials(self):
        # PyYAML follows YAML 1.1 and interprets the Actions `on` key as True.
        self.assertEqual(self.workflow[True], {"push": {"tags": ["v*"]}})
        self.assertEqual(set(self.jobs), {"firmware-build", "firmware-sign", "firmware-publish"})
        build, sign, publish = [self.jobs[name] for name in (
            "firmware-build", "firmware-sign", "firmware-publish")]
        self.assertNotIn("secrets.", yaml.safe_dump(build))
        self.assertNotIn("MANAGER_", yaml.safe_dump(sign))
        self.assertNotIn("FIRMWARE_SETTINGS_TOKEN", yaml.safe_dump(sign))
        self.assertIn("secrets.FIRMWARE_SETTINGS_TOKEN", yaml.safe_dump(publish))
        self.assertNotIn("SIGNING_KEY", yaml.safe_dump(publish))
        self.assertNotIn("actions/checkout@", yaml.safe_dump(sign))
        self.assertEqual(sign["environment"], "firmware-signing")
        self.assertEqual(publish["environment"], "firmware-delivery")
        self.assertIn("github.repository == 'CTreffOS/phosphor-phreak'", build["if"])
        self.assertIn("github.ref_protected", build["if"])
        self.assertIn("github.event.created", build["if"])
        self.assertIn("needs.firmware-build.outputs.source == 'build'", sign["if"])
        self.assertIn("always()", publish["if"])
        self.assertIn("needs.firmware-sign.result == 'skipped'", publish["if"])
        self.assertEqual(build["runs-on"], "ubuntu-24.04")
        self.assertEqual(sign["runs-on"], "ubuntu-24.04")
        self.assertEqual(publish["runs-on"], "ubuntu-24.04")
        self.assertFalse(self.workflow["concurrency"]["cancel-in-progress"])
        for job in self.jobs.values():
            for step in job["steps"]:
                if "uses" in step:
                    self.assertRegex(step["uses"], r"@[0-9a-f]{40}$")
                if "download-artifact@" in step.get("uses", ""):
                    self.assertNotIn("run-id", step["with"])
                    self.assertNotIn("repository", step["with"])

    def test_signing_uses_pinned_bundle_tooling_and_complete_data_only_build(self):
        build = self.jobs["firmware-build"]
        upload = next(s for s in build["steps"] if "upload-artifact@" in s.get("uses", ""))
        for name in ["phosphor_phreak.bin", "bootloader/bootloader.bin",
                     "partition_table/partition-table.bin", "ota_data_initial.bin"]:
            self.assertIn(name, upload["with"]["path"])
        sign = yaml.safe_dump(self.jobs["firmware-sign"])
        for name in ["firmware/bundle.py", "manager/firmware.py", "pyproject.toml", "uv.lock"]:
            self.assertIn(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), sign)
        self.assertIn("sha256sum -c", sign)
        self.assertIn("firmware/bundle.py", sign)
        self.assertIn("manager/firmware.py", sign)
        self.assertIn("uv.lock", sign)
        self.assertIn("--locked", sign)
        self.assertIn("-m firmware.bundle", sign)
        self.assertIn("--source-commit", sign)
        self.assertIn("GITHUB_RUN_ATTEMPT", sign)
        self.assertIn("new version", sign)
        self.assertIn("MANAGER_FIRMWARE_UPLOAD_TOKEN", self.text)
        self.assertIn("vars.MANAGER_FIRMWARE_UPLOAD_URL", self.text)
        self.assertNotIn("overwrite: true", sign)

    def test_failed_publication_job_rechecks_durable_release_before_artifact_download(self):
        steps = self.jobs["firmware-publish"]["steps"]
        retry = next((s for s in steps if s.get("id") == "retry"), None)
        self.assertIsNotNone(retry, "Original job outputs go stale when Actions artifacts expire.")
        self.assertIn("firmware.release plan", retry["run"])
        download = next(s for s in steps if "download-artifact@" in s.get("uses", ""))
        self.assertLess(steps.index(retry), steps.index(download))
        self.assertEqual(download["if"], "steps.retry.outputs.source == 'artifact'")
        self.assertEqual(download["with"]["artifact-ids"], "${{ steps.retry.outputs.artifact_id }}")

    def test_real_signing_step_never_imports_artifact_supplied_python(self):
        from firmware.bundle import load

        step = next(s for s in self.jobs["firmware-sign"]["steps"]
                    if s.get("name") == "Sign application and assemble verified complete bundle")
        self.assertEqual(step["working-directory"], "${{ runner.temp }}/trusted")
        self.assertEqual(step["env"]["PYTHONPATH"], "")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            trusted, build = root / "trusted", root / "unsigned"
            build.mkdir()
            for name in ["firmware/bundle.py", "manager/firmware.py"]:
                path = trusted / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT / name).read_bytes())
                (path.parent / "__init__.py").touch()
            (trusted / ".venv").symlink_to(sys.prefix, target_is_directory=True)
            for name in ["espsecure.py", "cryptography.py", "sitecustomize.py", "json.py"]:
                (build / name).write_text("raise RuntimeError('artifact Python executed')\n")
            (build / "phosphor_phreak.bin").write_bytes(application(usb4=True))
            for name, data in [
                ("bootloader/bootloader.bin", boot_image()),
                ("partition_table/partition-table.bin", partition_table()),
                ("ota_data_initial.bin", b"\xff" * 8192),
            ]:
                path = build / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data)
            key = rsa.generate_private_key(65537, 3072)
            public = key.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
            env = os.environ | {
                "RUNNER_TEMP": str(root), "GITHUB_REF_NAME": "v0.4.0", "SOURCE_COMMIT": "a" * 40,
                "FIRMWARE_PUBLIC_KEY": public.decode(), "PYTHONPATH": "",
                "FIRMWARE_SIGNING_KEY_B64": base64.b64encode(key.private_bytes(
                    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption())).decode(),
            }
            result = subprocess.run(["bash", "-c", step["run"]], cwd=trusted, env=env,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            verified = load(root / "firmware-0.4.0.zip", public)
            self.assertEqual(verified["source_commit"], "a" * 40)
            self.assertEqual(verified["files"]["bootloader.bin"], boot_image())
            self.assertFalse(list(root.glob("firmware-key.*")))


if __name__ == "__main__":
    unittest.main()
