import io
import os
import subprocess
import sys
import re
import tarfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "editor")]
import yaml
from starlette.testclient import TestClient

from manager.app import create_app
from test_manager import ManagerTest, Stand


def run_backup(database, key_file):
    env = os.environ | {
        "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "editor")]),
        "MANAGER_DATABASE": str(database),
        "MANAGER_FLEET_KEY": str(key_file),
    }
    return subprocess.run(
        [sys.executable, "-m", "manager.backup"],
        env=env,
        capture_output=True,
        check=True,
    ).stdout


class Backup(ManagerTest):
    def test_a_backup_restores_the_stands_and_their_keys(self):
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
    """The deploy file keeps basicauth on everything but the stands' path."""

    def setUp(self):
        self.compose = yaml.safe_load((ROOT / "compose.yaml").read_text())
        self.manager = self.compose["services"]["manager"]
        labels = self.manager["labels"]
        if isinstance(labels, list):
            labels = dict(label.split("=", 1) for label in labels)
        self.labels = labels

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

    def test_only_the_stand_path_skips_basicauth(self):
        routers = self.routers()
        stand = [n for n, r in routers.items() if "PathPrefix(`/stand/`)" in r["rule"]]
        self.assertEqual(len(stand), 1)
        self.assertNotIn("middlewares", routers[stand[0]])
        for name, router in routers.items():
            self.assertIn("Host(`manager.phosphor-phreak.de`)", router["rule"])
            self.assertIn("tls.certresolver", router)
            if name in stand:
                continue
            self.assertNotIn("PathPrefix", router["rule"])
            middlewares = router["middlewares"].split(",")
            self.assertTrue(
                any("basicauth.users" in self.middleware(m) for m in middlewares),
                f"router {name} has no basicauth",
            )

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


if __name__ == "__main__":
    unittest.main()
