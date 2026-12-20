"""Operator and signed-stand boundaries of the download-only slice."""

import base64
import ctypes as c
import hashlib
import hmac
import io
import json
import os
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import espsecure
from esptool import FatalError

from test_manager_firmware import application, sign
from test_manager_releases import OperatorTest, OPERATOR, SECOND, place
from test_manager import stand_key
from stand_harness import Stand as NativeStand, library


class FirmwareDownload(OperatorTest):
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
        self.target = self.polled(1)
        self.put_draft([place(1, stand=1)])
        release = self.approve().json()
        self.now = release["start_time"] + SECOND
        self.revision = release["revision"]
        self.image_id = self.client.post("/api/firmware", headers=OPERATOR,
            json={"image": base64.b64encode(self.image).decode()}).json()["sha256"]
        self.report()

    def report(self, **fields):
        values = dict(playing=self.revision, stored_revision=self.revision,
                      updater=4, restore_rescue=1, firmware_sha256="1" * 64, fallback=True, display="show",
                      identify_seen=0, test_seen=0, test_remaining=0)
        return self.target.poll(**(values | fields))

    def test_operator_selects_playing_stand_and_receives_boot_bound_offer(self):
        result = self.client.post("/api/firmware/download", headers=OPERATOR,
                                  json={"mac": self.target.mac, "sha256": self.image_id})
        self.assertEqual(result.status_code, 200, result.text)
        offer = self.report().json()["firmware_download"]
        self.assertEqual(offer["sha256"], hashlib.sha256(self.image).hexdigest())
        self.assertEqual(offer["boot_id"], self.target.boot_id)
        self.assertEqual(offer["size"], len(self.image))
        self.assertEqual(offer["version"], "0.4.0")
        self.assertEqual(offer["url"], "/stand/v1/firmware/range")

    def test_signed_ranges_are_bound_to_live_attempt_and_cannot_be_replayed(self):
        self.client.post("/api/firmware/download", headers=OPERATOR,
                         json={"mac": self.target.mac, "sha256": self.image_id})
        offer = self.report().json()["firmware_download"]
        raw = json.dumps({"mac": self.target.mac, "boot_id": self.target.boot_id,
                          "id": offer["id"], "counter": 1, "offset": 0, "length": 4096}).encode()
        signature = hmac.digest(stand_key(self.target.mac), raw, "sha256").hex()
        path = "/stand/v1/firmware/range"
        self.assertEqual(self.client.post(path, content=raw).status_code, 403)
        response = self.client.post(path, content=raw, headers={"X-Stand-Signature": signature})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.content, self.image[:4096])
        self.assertEqual(self.client.post(path, content=raw, headers={"X-Stand-Signature": signature}).status_code, 403)
        self.assertEqual(self.client.post(f"/api/firmware/{self.image_id}/delete", headers=OPERATOR,
                                          json={}).status_code, 409)
        self.client.post("/api/firmware/download/cancel", headers=OPERATOR, json={"id": offer["id"]})
        self.assertNotIn("sha256", self.report().json()["firmware_download"])
        raw = json.dumps({"mac": self.target.mac, "boot_id": self.target.boot_id,
                          "id": offer["id"], "counter": 2, "offset": 4096, "length": 4096}).encode()
        signature = hmac.digest(stand_key(self.target.mac), raw, "sha256").hex()
        self.assertEqual(self.client.post(path, content=raw, headers={"X-Stand-Signature": signature}).status_code, 403)

    def test_ranges_reject_other_boots_stands_attempts_and_invalid_bounds(self):
        started = self.client.post("/api/firmware/download", headers=OPERATOR,
                                   json={"mac": self.target.mac, "sha256": self.image_id}).json()
        base = {"mac": self.target.mac, "boot_id": self.target.boot_id, "id": started["attempt"]["id"],
                "counter": 1, "offset": 0, "length": 4096}
        cases = ({"mac": "ffffffffffff"}, {"boot_id": "old-boot"}, {"id": base["id"] + 1},
                 {"offset": -1}, {"offset": 4096, "length": 4097}, {"length": 0})
        for changes in cases:
            body = base | changes
            raw = json.dumps(body).encode()
            signature = hmac.digest(stand_key(body["mac"]), raw, "sha256").hex()
            self.assertEqual(self.client.post("/stand/v1/firmware/range", content=raw,
                                              headers={"X-Stand-Signature": signature}).status_code, 403)

    def test_ineligible_target_and_release_approval_cancel(self):
        path = "/api/firmware/download"
        start = {"mac": self.target.mac, "sha256": self.image_id}
        for fields in ({"fallback": False}, {"display": "identify"}, {"playing": 0},
                       {"firmware_sha256": self.image_id}):
            self.report(**fields)
            self.assertEqual(self.client.post(path, headers=OPERATOR, json=start).status_code, 409)
        peer = self.polled(2, test_seen=0, test_remaining=0)
        self.report()
        self.assertEqual(self.client.post(path, headers=OPERATOR, json=start).status_code, 200)
        targets = [s["mac"] for s in self.client.get("/api/device-test").json()["targets"]]
        self.assertNotIn(self.target.mac, targets)
        self.assertIn(peer.mac, targets)
        draft = self.draft()
        test = {"place": 1, "places": draft["places"], "cues": draft["cues"]}
        self.assertEqual(self.client.post("/api/device-test", headers=OPERATOR,
                                          json=test | {"mac": self.target.mac}).status_code, 409)
        self.assertEqual(self.client.post("/api/device-test", headers=OPERATOR,
                                          json=test | {"mac": peer.mac}).status_code, 200)
        self.assertEqual(self.approve().status_code, 200)
        self.assertNotIn("sha256", self.report().json()["firmware_download"])

    def test_pending_release_blocks_start_even_when_old_release_is_still_playing(self):
        self.assertEqual(self.approve().status_code, 200)
        self.report()
        response = self.client.post("/api/firmware/download", headers=OPERATOR,
                                    json={"mac": self.target.mac, "sha256": self.image_id})
        self.assertEqual(response.status_code, 409)
        self.assertIn("pending", response.json()["error"])

    def test_manager_restart_withdraws_offer_and_requires_a_new_attempt(self):
        path = "/api/firmware/download"
        selection = {"mac": self.target.mac, "sha256": self.image_id}
        old = self.client.post(path, headers=OPERATOR, json=selection).json()["attempt"]
        self.client = self.start()
        self.target.client = self.client
        self.assertNotIn("sha256", self.report().json()["firmware_download"])
        self.assertEqual(self.client.get(path).json()["attempt"]["state"], "cancelled")
        new = self.client.post(path, headers=OPERATOR, json=selection).json()["attempt"]
        self.assertGreater(new["id"], old["id"])

    def test_device_failure_is_reported_and_requires_fresh_attempt(self):
        path = "/api/firmware/download"
        selection = {"mac": self.target.mac, "sha256": self.image_id}
        old = self.client.post(path, headers=OPERATOR, json=selection).json()["attempt"]
        self.report(download_id=old["id"], download_offset=4096, download_state="failed",
                    download_error="Image verification failed")
        status = self.client.get(path).json()["attempt"]
        self.assertEqual((status["state"], status["error"]), ("failed", "Image verification failed"))
        self.assertGreater(self.client.post(path, headers=OPERATOR, json=selection).json()["attempt"]["id"], old["id"])

    def test_identify_withdraws_an_unswitched_download(self):
        self.client.post("/api/firmware/download", headers=OPERATOR,
                         json={"mac": self.target.mac, "sha256": self.image_id})
        self.assertEqual(self.client.post(f"/api/stands/{self.target.mac}/identify",
                                          headers=OPERATOR, json={}).status_code, 200)
        self.assertNotIn("sha256", self.report().json()["firmware_download"])

    def test_progress_and_verification_are_bound_to_this_attempt_and_boot(self):
        started = self.client.post("/api/firmware/download", headers=OPERATOR,
                                   json={"mac": self.target.mac, "sha256": self.image_id}).json()
        attempt = started["attempt"]["id"]
        self.report(download_id=attempt + 1, download_offset=len(self.image), download_state="verified")
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["offset"], 0)
        self.report(download_id=attempt, download_offset=4096, download_state="downloading")
        status = self.client.get("/api/firmware/download").json()["attempt"]
        self.assertEqual((status["offset"], status["state"]), (4096, "downloading"))
        self.report(download_id=attempt, download_offset=4096, download_state="verified")
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "downloading")
        self.report(download_id=attempt, download_offset=len(self.image), download_state="verified")
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "rebooting")
        self.target.boot_id, self.target.counter = "boot-2", 0
        self.report(download_id=attempt, download_offset=len(self.image), download_state="verified")
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "rebooting")

    def test_native_stand_downloads_signed_ranges_while_show_continues(self):
        peer = self.polled(2)
        self.put_draft([place(1, stand=1), place(2, stand=2)])
        published = self.approve().json()
        self.now, self.revision = published["start_time"] + SECOND, published["revision"]
        self.report()
        native = NativeStand(self.target.mac)
        other = NativeStand(peer.mac)
        native.level(100)
        other.level(100)
        local = 50 * SECOND
        native.time_sample(local, self.now, self.now, local)
        other.time_sample(local, self.now, self.now, local)
        release = self.client.get("/api/live").json()["playing"]
        pp01 = base64.b64decode(release["pp01"])
        self.assertTrue(native.release(pp01, release["start_time"], local))
        self.assertTrue(other.release(pp01, release["start_time"], local))
        local += SECOND
        before = native.frame(local)
        peer_before = other.frame(local)
        self.assertEqual(native.poll_fields(local).playing, self.revision)
        self.client.post("/api/firmware/download", headers=OPERATOR,
                         json={"mac": self.target.mac, "sha256": self.image_id})
        offer = self.report().json()["firmware_download"]
        start = native.lib.stand_download_offer
        start.argtypes = [c.c_void_p, c.c_char_p, c.c_char_p, c.c_uint32, c.c_uint32, c.c_int64]
        start.restype = c.c_bool
        chunk = native.lib.stand_download_chunk
        chunk.argtypes = [c.c_void_p, c.c_uint32, c.c_uint32, c.c_uint32, c.c_int64]
        chunk.restype = c.c_bool
        self.assertTrue(start(native.state, b"boot-1", offer["boot_id"].encode(), offer["id"],
                              offer["size"], local))
        image = bytearray()
        for counter, offset in enumerate((0, 4096), 1):
            raw = json.dumps({"mac": self.target.mac, "boot_id": "boot-1", "id": offer["id"],
                              "counter": counter, "offset": offset, "length": 4096}).encode()
            signature = hmac.digest(stand_key(self.target.mac), raw, "sha256").hex()
            reply = self.client.post(offer["url"], content=raw, headers={"X-Stand-Signature": signature})
            self.assertEqual(reply.status_code, 200)
            image.extend(reply.content)
            self.assertTrue(chunk(native.state, offer["id"], offset, len(reply.content), local))
            local += 299 * SECOND
        self.assertEqual(hashlib.sha256(image).hexdigest(), offer["sha256"])
        public = self.key.public_key().public_bytes(serialization.Encoding.PEM,
                                                     serialization.PublicFormat.SubjectPublicKeyInfo)
        callback = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.c_size_t)
        @callback
        def verify(data, size):
            try:
                espsecure.verify_signature_v2(False, None, io.BytesIO(public), io.BytesIO(c.string_at(data, size)))
            except FatalError:
                return False
            return True
        hash_callback = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.c_size_t, c.c_void_p)
        @hash_callback
        def full_hash(data, size, out):
            c.memmove(out, hashlib.sha256(c.string_at(data, size)).digest(), 32)
            return True
        check = library().stand_verify_download
        check.argtypes = [c.c_char_p, c.c_size_t, c.c_char_p, hash_callback, callback]
        check.restype = c.c_bool
        self.assertTrue(check(bytes(image), len(image), offer["sha256"].encode(), full_hash, verify))
        self.assertEqual(native.frame(local), before)
        self.assertEqual(other.frame(local), peer_before)
        self.assertEqual(native.poll_fields(local).playing, self.revision)
        self.report(download_id=offer["id"], download_offset=len(image), download_state="verified")
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "rebooting")
