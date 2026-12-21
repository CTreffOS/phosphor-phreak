import base64
import os
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from test_firmware_bundle import boot_image, bundle_files, make_bundle
from test_manager import ManagerTest

UPLOAD = "/api/ci/firmware-bundles"
TOKEN = "disposable-ci-token-for-tests-only-123456"
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/zip"}


class CIUpload(ManagerTest):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(65537, 3072)
        cls.files = bundle_files(cls.key)
        cls.bundle = make_bundle(cls.key, cls.files)

    def setUp(self):
        super().setUp()
        public = self.folder / "public.pem"
        public.write_bytes(self.key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        token = self.folder / "upload-token"
        token.write_text(TOKEN + "\n")
        self.enterContext(patch.dict(os.environ, MANAGER_FIRMWARE_PUBLIC_KEY=str(public),
                                    MANAGER_FIRMWARE_UPLOAD_TOKEN_FILE=str(token)))
        self.client = self.start()

    def test_delivery_import_and_operator_import_are_the_same_idempotent_operation(self):
        first = self.client.post(UPLOAD, headers=HEADERS, content=self.bundle)
        self.assertEqual(first.status_code, 201, first.text)
        self.client = self.start()
        retry = self.client.post(UPLOAD, headers=HEADERS, content=self.bundle)
        self.assertEqual(retry.status_code, 200, retry.text)
        manual = self.client.post("/api/firmware", headers={"X-Manager": "1"},
                                  json={"bundle": base64.b64encode(self.bundle).decode()})
        self.assertEqual(manual.status_code, 200, manual.text)
        self.assertEqual(first.json(), retry.json())
        self.assertEqual(first.json(), manual.json())
        self.assertEqual(self.client.get("/api/firmware").json(), [first.json()])
        self.assertNotIn("firmware", self.stand("a0b1c2d3e4f5").poll().json())

    def test_authentication_fails_closed_before_import(self):
        for headers in [
            {}, {"X-Manager": "1"}, HEADERS | {"Authorization": "Bearer wrong"},
            HEADERS | {"Authorization": "Basic " + TOKEN},
            HEADERS | {"Authorization": "Bearer "},
        ]:
            response = self.client.post(UPLOAD, headers=headers, content=self.bundle)
            self.assertEqual(response.status_code, 401, response.text)
        for token in ("", "too-short", "x" * 257, "x" * 32 + " space", "é" * 32,
                      " " + TOKEN, TOKEN + "\t\n", TOKEN + "\n\n", TOKEN + "\r"):
            (self.folder / "upload-token").write_text(token)
            self.client = self.start()
            self.assertEqual(self.client.post(UPLOAD, headers=HEADERS, content=self.bundle).status_code, 401)
        with patch.dict(os.environ, MANAGER_FIRMWARE_UPLOAD_TOKEN_FILE=str(self.folder / "missing")):
            self.client = self.start()
        self.assertEqual(self.client.post(UPLOAD, headers=HEADERS, content=self.bundle).status_code, 401)
        self.assertEqual(self.client.get("/api/firmware").json(), [])

    def test_bearer_cannot_read_or_change_any_operator_or_stand_resource(self):
        for method, path in [
            ("GET", "/api/firmware"), ("GET", "/api/firmware/" + "a" * 64),
            ("GET", "/api/firmware/" + "a" * 64 + "/bundle/bootloader.bin"),
            ("POST", "/api/firmware/" + "a" * 64 + "/delete"),
            ("POST", "/api/firmware"), ("POST", "/api/provision"),
            ("PUT", "/api/draft"), ("POST", "/api/release/approve"),
            ("POST", "/api/firmware/download"), ("POST", "/api/firmware/visual"),
            ("POST", "/api/firmware/rollout/start"), ("POST", "/api/firmware/rollout/control"),
            ("POST", "/stand/v1/poll"), ("POST", UPLOAD + "/"),
        ]:
            with self.subTest(method=method, path=path):
                result = self.client.request(method, path, headers=HEADERS | {"X-Manager": "1"}, json={})
                self.assertEqual(result.status_code, 403, result.text)
        self.assertEqual(self.client.get(UPLOAD, headers=HEADERS).status_code, 405)

    def test_validation_size_and_conflicts_match_manual_import_and_leave_no_partial_bundle(self):
        from manager.firmware import MAX_BUNDLE_SIZE

        self.assertEqual(self.client.post(UPLOAD, headers=HEADERS | {"Content-Type": "application/json"},
                                          content=self.bundle).status_code, 415)
        self.assertEqual(self.client.post(UPLOAD, headers=HEADERS,
                                          content=b"x" * (MAX_BUNDLE_SIZE + 1)).status_code, 413)
        chunks = (b"x" * (MAX_BUNDLE_SIZE // 2), b"x" * (MAX_BUNDLE_SIZE // 2), b"x")
        self.assertEqual(self.client.post(UPLOAD, headers=HEADERS,
                                          content=iter(chunks)).status_code, 413)
        for bad in (b"not zip", self.bundle[:-20]):
            ci = self.client.post(UPLOAD, headers=HEADERS, content=bad)
            manual = self.client.post("/api/firmware", headers={"X-Manager": "1"},
                                      json={"bundle": base64.b64encode(bad).decode()})
            self.assertEqual(ci.status_code, 400, ci.text)
            self.assertEqual(ci.json(), manual.json())
        self.assertEqual(self.client.get("/api/firmware").json(), [])
        first = self.client.post(UPLOAD, headers=HEADERS, content=self.bundle).json()
        conflict = make_bundle(self.key, self.files | {"bootloader.bin": boot_image(2)})
        self.assertEqual(self.client.post(UPLOAD, headers=HEADERS, content=conflict).status_code, 400)
        self.client.post(f"/api/firmware/{first['sha256']}/delete",
                         headers={"X-Manager": "1"}, json={})
        self.client = self.start()
        self.assertEqual(self.client.post(UPLOAD, headers=HEADERS, content=conflict).status_code, 400)
        self.assertEqual(self.client.post(UPLOAD, headers=HEADERS, content=self.bundle).status_code, 201)
        with patch.dict(os.environ, MANAGER_FIRMWARE_PUBLIC_KEY=str(self.folder / "missing")):
            self.client = self.start()
        missing_key = self.client.post(UPLOAD, headers=HEADERS, content=self.bundle)
        self.assertEqual(missing_key.status_code, 400)
        self.assertIn("public key", missing_key.json()["error"])
