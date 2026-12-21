import base64
import hashlib
import io
import os
import struct
from unittest.mock import patch

import espsecure
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from test_manager import ManagerTest

API = "/api/firmware"
OPERATOR = {"X-Manager": "1"}
SLOT = 1_966_080


def application(project=b"phosphor_phreak", chip=5, size=4096, recovery=True, usb4=False, recovery_version=4,
                version=b"0.4.0"):
    # ESP-IDF image header, one mapped segment with esp_app_desc_t, checksum and digest.
    descriptor = struct.pack("<I12x32s32s", 0xABCD5432, version, project).ljust(256, b"\0")
    segment = (descriptor + (f"PP-RECOVERY-PROTOCOL-{recovery_version}".encode() if recovery else b"") +
               (b"PP-USB-RECOVERY-PROTOCOL-4" if usb4 else b"")).ljust(size - 80, b"\0")
    header = struct.pack("<BBBBIB3xH9xBII", 0xE9, 1, 2, 0x20, 0x40380000, 0xEE,
                         chip, 1, 0x3C000020, len(segment))
    checksum = 0xEF
    for byte in segment:
        checksum ^= byte
    image = header + segment + bytes(15) + bytes([checksum])
    return image + hashlib.sha256(image).digest()


def sign(image, key):
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    block = espsecure.generate_signature_block_using_private_key([io.BytesIO(pem)], image)
    return image + block.ljust(4096, b"\xff")


class Firmware(ManagerTest):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(65537, 3072)
        cls.image = sign(application(), cls.key)

    def setUp(self):
        super().setUp()
        public = self.folder / "firmware.pem"
        public.write_bytes(self.key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        self.enterContext(patch.dict(os.environ, MANAGER_FIRMWARE_PUBLIC_KEY=str(public)))
        self.client = self.start()

    def upload(self, image, headers=OPERATOR):
        return self.client.post(API, headers=headers, json={"image": base64.b64encode(image).decode()})

    def test_signed_upload_survives_restart_without_offering_an_update(self):
        identity = {"version": "0.4.0", "sha256": hashlib.sha256(self.image).hexdigest(),
                    "size": len(self.image)}
        response = self.upload(self.image)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json(), identity)
        self.client = self.start()
        self.assertEqual(self.upload(self.image).status_code, 200)
        self.assertEqual(self.client.get(API).json(), [identity | {"usb_recovery": False}])
        reply = self.stand("a0b1c2d3e4f5").poll().json()
        self.assertNotIn("firmware", reply)

    def test_only_one_trusted_signature_and_a_valid_c3_application_are_accepted(self):
        wrong_key = rsa.generate_private_key(65537, 3072)
        for image, reason in [
            (application(), "signature"),
            (sign(application(), wrong_key), "signature"),
            (self.image[:100] + b"!" + self.image[101:], "signature"),
            (self.image[:-1] + b"!", "signature"),
            (sign(application(chip=2), self.key), "ESP32-C3"),
            (sign(application(project=b"other"), self.key), "project"),
            (sign(bytes(4096), self.key), "application"),
            (sign(application()[:-32] + bytes(32), self.key), "application"),
            (sign(application() + bytes(4096), self.key), "application"),
        ]:
            with self.subTest(reason=reason):
                result = self.upload(image)
                self.assertEqual(result.status_code, 400, result.text)
                self.assertIn(reason, result.json()["error"])
        self.assertEqual(self.client.get(API).json(), [])

    def test_limit_includes_signature_sector(self):
        image = sign(application(size=SLOT - 4096), self.key)
        self.assertEqual(len(image), SLOT)
        self.assertEqual(self.upload(image).status_code, 201)
        for oversized in (image + b"\0", sign(application(size=SLOT), self.key)):
            self.assertIn("1,966,080", self.upload(oversized).json()["error"])
        self.assertEqual(len(self.client.get(API).json()), 1)

    def test_signed_legacy_image_cannot_be_used_as_an_ota_target(self):
        for legacy in (application(recovery=False), application(recovery_version=3)):
            response = self.upload(sign(legacy, self.key))
            self.assertEqual(response.status_code, 400)
            self.assertIn("recovery", response.json()["error"].lower())

    def test_legacy_version_remains_reserved_after_payload_deletion(self):
        first = self.upload(self.image).json()
        other = sign(application(size=8192), self.key)
        self.assertEqual(self.upload(other).status_code, 400)
        delete = f"{API}/{first['sha256']}/delete"
        self.assertEqual(self.client.post(delete, headers=OPERATOR, json={}).status_code, 200)
        self.client = self.start()
        self.assertEqual(self.upload(other).status_code, 400)
        self.assertEqual(self.client.get(API).json(), [])
        self.assertEqual(self.upload(self.image).json(), first)

    def test_operator_can_delete_and_restore_exact_image_independently_of_version(self):
        self.assertEqual(self.upload(self.image, {}).status_code, 403)
        first = self.upload(self.image).json()
        second = self.upload(sign(application(version=b"0.4.1"), self.key)).json()
        delete = f"{API}/{first['sha256']}/delete"
        self.assertEqual(self.client.post(delete, json={}).status_code, 403)
        for path in (API, delete):
            self.assertEqual(self.client.post(path, headers=OPERATOR, content=b"{}").status_code, 415)
        self.assertEqual(self.client.post(delete, headers=OPERATOR, json={}).status_code, 200)
        self.client = self.start()
        self.assertEqual(self.client.get(API).json(), [second | {"usb_recovery": False}])
        self.assertEqual(self.client.post(delete, headers=OPERATOR, json={}).status_code, 404)
        self.assertEqual(self.upload(self.image).json(), first)
        self.assertEqual(self.client.get(API).json(), [first | {"usb_recovery": False}, second | {"usb_recovery": False}])

    def test_the_library_says_which_images_a_usb_upgrade_can_install_and_serves_them(self):
        usb = sign(application(usb4=True, version=b"0.4.1"), self.key)
        self.upload(self.image)
        self.upload(usb)
        listed = {i["sha256"]: i["usb_recovery"] for i in self.client.get(API).json()}
        self.assertEqual(listed, {hashlib.sha256(self.image).hexdigest(): False,
                                  hashlib.sha256(usb).hexdigest(): True})
        response = self.client.get(f"{API}/{hashlib.sha256(usb).hexdigest()}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/octet-stream")
        self.assertEqual(response.content, usb)
        self.assertEqual(self.client.get(f"{API}/{'0' * 64}").status_code, 404)

    def test_upload_fails_closed_without_a_public_key(self):
        for path in (self.folder / "missing", self.key_file):
            with patch.dict(os.environ, MANAGER_FIRMWARE_PUBLIC_KEY=str(path)):
                self.client = self.start()
            response = self.upload(self.image)
            self.assertEqual(response.status_code, 400)
            self.assertIn("public key", response.json()["error"])
            self.assertEqual(self.client.get(API).json(), [])
