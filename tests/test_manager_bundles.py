import base64
import hashlib
import io
import json
import os
import sqlite3
import tarfile
import zipfile
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from starlette.testclient import TestClient

from manager.app import create_app
from test_firmware_bundle import boot_image
from test_manager import ManagerTest
from test_manager_deploy import run_backup
from test_manager_firmware import API, OPERATOR, application, sign


def bundle(key, image=None, bootloader=None, source_commit="a" * 40, version="0.4.0"):
    """Independent publisher fixture: sign exactly the declared manifest bytes."""
    import struct

    partitions = b"".join(struct.pack("<HBBII16sI", 0x50AA, kind, subtype, offset, size, name, 0)
                          for kind, subtype, offset, size, name in [
                              (1, 2, 0x9000, 0x6000, b"nvs"),
                              (1, 0, 0xf000, 0x2000, b"otadata"),
                              (1, 0x40, 0x11000, 0x1000, b"identity"),
                              (0, 0x10, 0x20000, 0x1e0000, b"ota_0"),
                              (0, 0x11, 0x200000, 0x1e0000, b"ota_1"),
                          ]).ljust(0x1000, b"\xff")
    files = [
        ("bootloader", "bootloader.bin", 0, boot_image() if bootloader is None else bootloader),
        ("partition_table", "partition-table.bin", 0x8000, partitions),
        ("ota_data", "ota-data.bin", 0xf000, b"\xff" * 8192),
        ("application", "application.bin", 0x20000, image or sign(application(usb4=True), key)),
    ]
    manifest = {"schema": 1, "version": version, "source_commit": source_commit,
                "files": [{"role": role, "name": name, "address": address, "size": len(data),
                           "sha256": hashlib.sha256(data).hexdigest()} for role, name, address, data in files]}
    raw = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    signature = key.sign(raw, padding.PKCS1v15(), hashes.SHA256())
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("manifest.json", raw)
        archive.writestr("manifest.sig", signature)
        for _, name, _, data in files:
            archive.writestr(name, data)
    return output.getvalue(), manifest, {name: data for _, name, _, data in files}


class Bundles(ManagerTest):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(65537, 3072)

    def setUp(self):
        super().setUp()
        public = self.folder / "firmware.pem"
        public.write_bytes(self.key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        self.enterContext(patch.dict(os.environ, MANAGER_FIRMWARE_PUBLIC_KEY=str(public)))
        self.client = self.start()

    def import_bundle(self, data, headers=OPERATOR):
        return self.client.post(API, headers=headers, json={"bundle": base64.b64encode(data).decode()})

    def test_operator_import_persists_matched_files_and_never_starts_playback_or_update(self):
        data, manifest, files = bundle(self.key)
        result = self.import_bundle(data)
        self.assertEqual(result.status_code, 201, result.text)
        identity = result.json()
        self.assertTrue(identity["bundle"])
        self.assertEqual(identity["source_commit"], "a" * 40)
        self.assertEqual(identity["sha256"], hashlib.sha256(files["application.bin"]).hexdigest())
        self.client = self.start()
        self.assertEqual(self.import_bundle(data).status_code, 200)
        self.assertEqual(self.client.get(API).json(), [identity])
        prefix = f"{API}/{identity['sha256']}/bundle"
        self.assertEqual(self.client.get(prefix + "/manifest.json").json(), manifest)
        for name, content in files.items():
            self.assertEqual(self.client.get(prefix + "/" + name).content, content)
        self.assertEqual(self.client.get(prefix + "/not-declared.bin").status_code, 404)
        self.assertEqual(self.client.get(f"{API}/{identity['sha256']}").content, files["application.bin"])
        self.assertNotIn("firmware_download", self.stand("a0b1c2d3e4f5").poll().json())
        archive = run_backup(self.database, self.key_file)
        restored = self.folder / "restored"
        with tarfile.open(fileobj=io.BytesIO(archive)) as backup:
            backup.extractall(restored, filter="data")
        self.client = TestClient(create_app(restored / "manager.sqlite3", restored / "fleet_key"))
        self.addCleanup(self.client.close)
        self.assertEqual(self.client.get(API).json(), [identity])
        for name, content in files.items():
            self.assertEqual(self.client.get(prefix + "/" + name).content, content)

    def test_operator_import_fails_closed_and_bounds_streaming_uploads(self):
        data, _, _ = bundle(self.key)
        self.assertEqual(self.import_bundle(data, {}).status_code, 403)
        self.assertEqual(self.client.post(API, headers=OPERATOR, content=b"{}").status_code, 415)
        with patch.dict(os.environ, MANAGER_FIRMWARE_PUBLIC_KEY=str(self.folder / "missing")):
            self.client = self.start()
        result = self.import_bundle(data)
        self.assertEqual(result.status_code, 400)
        self.assertIn("public key", result.json()["error"])
        result = self.client.post(API, headers=OPERATOR | {"Content-Type": "application/json"},
                                  content=iter([b'{"bundle":"', b"A" * (4 * 1024 * 1024 + 1024), b'"}']))
        self.assertEqual(result.status_code, 413)
        self.assertEqual(self.client.get(API).json(), [])

    def test_rejected_archives_leave_no_usable_payload_or_version_reservation(self):
        data, _, files = bundle(self.key)
        changed = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(changed, "w") as target:
            for entry in source.infolist():
                target.writestr(entry.filename, b"tampered" if entry.filename == "bootloader.bin"
                                else source.read(entry))
        for invalid in (b"not a zip", changed.getvalue(), data[:100], bytes(3 * 1024 * 1024 + 1)):
            with self.subTest(size=len(invalid)):
                self.assertIn(self.import_bundle(invalid).status_code, (400, 413))
                self.assertEqual(self.client.get(API).json(), [])
                appsha = hashlib.sha256(files["application.bin"]).hexdigest()
                self.assertEqual(self.client.get(f"{API}/{appsha}").status_code, 404)
        self.assertEqual(self.import_bundle(data).status_code, 201)

    def test_version_reservation_survives_deletion_restart_and_backup_restore(self):
        image = sign(application(usb4=True), self.key)
        data, _, _ = bundle(self.key, image=image)
        original = self.import_bundle(data).json()
        prefix = f"{API}/{original['sha256']}"
        self.assertEqual(self.client.post(prefix + "/delete", headers=OPERATOR, json={}).status_code, 200)
        self.assertEqual(self.client.get(prefix + "/bundle/bootloader.bin").status_code, 404)
        archive = run_backup(self.database, self.key_file)
        restored = self.folder / "deleted-backup"
        with tarfile.open(fileobj=io.BytesIO(archive)) as backup:
            backup.extractall(restored, filter="data")
        for restart in (
            self.start,
            lambda: TestClient(create_app(restored / "manager.sqlite3", restored / "fleet_key")),
        ):
            self.client = restart()
            self.addCleanup(self.client.close)
            for changed in (
                bundle(self.key, image=image, bootloader=boot_image(2))[0],
                bundle(self.key, image=image, source_commit="b" * 40)[0],
                bundle(self.key, image=sign(application(usb4=True, size=8192), self.key))[0],
            ):
                result = self.import_bundle(changed)
                self.assertEqual(result.status_code, 400, result.text)
                self.assertIn("reserved", result.json()["error"])
            self.assertEqual(self.client.get(API).json(), [])
            result = self.import_bundle(data)
            self.assertEqual(result.status_code, 201, result.text)
            self.assertEqual(result.json(), original)
            self.assertEqual(self.import_bundle(data).status_code, 200)
            self.assertEqual(self.client.post(prefix + "/delete", headers=OPERATOR, json={}).status_code, 200)

    def test_failed_storage_commit_does_not_reserve_or_leave_application_bytes(self):
        image = sign(application(usb4=True), self.key)
        data, _, _ = bundle(self.key, image=image)
        with sqlite3.connect(self.database) as db:
            db.execute("CREATE TRIGGER fail_bundle BEFORE INSERT ON firmware_bundle_files"
                       " BEGIN SELECT RAISE(ABORT, 'simulated storage failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.import_bundle(data)
        self.assertEqual(self.client.get(API).json(), [])
        self.assertEqual(self.client.get(f"{API}/{hashlib.sha256(image).hexdigest()}").status_code, 404)
        with sqlite3.connect(self.database) as db:
            db.execute("DROP TRIGGER fail_bundle")
        changed, _, _ = bundle(self.key, image=image, source_commit="b" * 40)
        self.assertEqual(self.import_bundle(changed).status_code, 201)
