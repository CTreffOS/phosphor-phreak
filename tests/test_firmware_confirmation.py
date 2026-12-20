"""One signed poll exchange through the complete firmware trial."""

import base64
import ctypes as c
import os
import hashlib
import sqlite3
from unittest.mock import patch
from pathlib import Path
from starlette.testclient import TestClient

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from test_manager_firmware import application, sign
from test_manager_releases import OperatorTest, OPERATOR, SECOND, place
from test_stand_firmware import Trial
from stand_harness import Stand as NativeStand
from manager.app import create_app


class Confirmation(OperatorTest):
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
        values = dict(playing=self.revision, stored_revision=self.revision, updater=4, restore_rescue=1,
                      firmware_sha256="1" * 64, fallback=True, display="show",
                      identify_seen=0, test_seen=0, test_remaining=0)
        return self.target.poll(**(values | fields))

    def start_trial(self):
        self.report()
        result = self.client.post("/api/firmware/download", headers=OPERATOR,
                                  json={"mac": self.target.mac, "sha256": self.image_id})
        self.assertEqual(result.status_code, 200, result.text)
        attempt = result.json()["attempt"]
        response = self.report(download_id=attempt["id"], download_offset=len(self.image),
                               download_state="verified")
        return attempt, response.json()

    def test_verified_image_is_authorized_for_this_boot_and_release(self):
        attempt, response = self.start_trial()
        self.assertEqual(response["firmware_switch"], {
            "id": attempt["id"], "boot_id": self.target.boot_id,
            "sha256": self.image_id, "revision": self.revision, "ttl": 5 * SECOND,
        })
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "rebooting")

    def test_old_updater_requires_usb_bootstrap(self):
        for updater in (1, 2, 3):
            with self.subTest(updater=updater):
                self.report(updater=updater)
                target = self.client.get("/api/firmware/download").json()["targets"][0]
                self.assertIn("USB", " ".join(target["reasons"]))
                response = self.client.post("/api/firmware/download", headers=OPERATOR,
                                            json={"mac": self.target.mac, "sha256": self.image_id})
                self.assertEqual(response.status_code, 409)
                self.assertIn("USB", response.json()["error"])
        for missing in (None, 0, True):
            self.report(updater=4, restore_rescue=missing)
            response = self.client.post("/api/firmware/download", headers=OPERATOR,
                                        json={"mac": self.target.mac, "sha256": self.image_id})
            self.assertEqual(response.status_code, 409)
            self.assertIn("USB", response.json()["error"])

    def test_target_must_report_the_restoration_capability_before_confirmation(self):
        attempt, _ = self.start_trial()
        self.target.boot_id, self.target.counter = "target-boot", 0
        outcome = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                   "trial_sha256": self.image_id, "trial_revision": self.revision,
                   "trial_state": "proof", "firmware_sha256": self.image_id,
                   "firmware": "0.4.0"}
        for bad in ({"updater": 3}, {"restore_rescue": 0}, {"restore_rescue": None}):
            self.assertNotIn("firmware_confirm", self.report(**(outcome | bad)).json())
        self.assertIn("firmware_confirm", self.report(**outcome).json())

    def test_existing_legacy_image_cannot_be_used_for_a_downgrade(self):
        for binary in (application(recovery=False), application(recovery_version=3)):
            legacy = sign(binary, self.key)
            digest = hashlib.sha256(legacy).hexdigest()
            with sqlite3.connect(self.database) as db:
                db.execute("INSERT INTO firmware_images VALUES (?, ?, ?)", (digest, "legacy", len(legacy)))
                db.execute("INSERT INTO firmware_files VALUES (?, ?)", (digest, legacy))
            self.report()
            response = self.client.post("/api/firmware/download", headers=OPERATOR,
                                        json={"mac": self.target.mac, "sha256": digest})
            self.assertEqual(response.status_code, 409)
            self.assertIn("recovery", response.json()["error"].lower())

    def test_existing_image_with_marker_outside_its_segments_is_not_recovery_capable(self):
        legacy = application(recovery=False)
        marker = b"PP-RECOVERY-PROTOCOL-4"
        image = sign(legacy[:-len(marker)] + marker, self.key)
        digest = hashlib.sha256(image).hexdigest()
        with sqlite3.connect(self.database) as db:
            db.execute("INSERT INTO firmware_images VALUES (?, ?, ?)", (digest, "legacy", len(image)))
            db.execute("INSERT INTO firmware_files VALUES (?, ?)", (digest, image))
        self.report()
        response = self.client.post("/api/firmware/download", headers=OPERATOR,
                                    json={"mac": self.target.mac, "sha256": digest})
        self.assertEqual(response.status_code, 409)
        self.assertIn("recovery", response.json()["error"].lower())

    def test_ineligible_or_legacy_stand_is_never_authorized_to_switch(self):
        self.report()
        attempt = self.client.post("/api/firmware/download", headers=OPERATOR,
                                   json={"mac": self.target.mac, "sha256": self.image_id}).json()["attempt"]
        report = {"download_id": attempt["id"], "download_offset": len(self.image), "download_state": "verified"}
        self.assertNotIn("firmware_switch", self.report(**(report | {"updater": 1})).json())
        self.assertNotIn("firmware_switch", self.report(**(report | {"fallback": False})).json())
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "ineligible")

    def test_only_matching_new_boot_and_playback_proof_is_acknowledged(self):
        attempt, _ = self.start_trial()
        self.target.boot_id, self.target.counter = "boot-2", 0
        proof = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                 "trial_sha256": self.image_id, "trial_revision": self.revision,
                 "trial_state": "proof", "firmware_sha256": self.image_id, "firmware": "0.4.0"}
        for change in ({"trial_id": attempt["id"] + 1}, {"trial_previous_boot": "wrong"},
                       {"trial_sha256": "0" * 64}, {"trial_revision": self.revision + 1},
                       {"firmware_sha256": "0" * 64}, {"firmware": "wrong"}, {"playing": self.revision + 1},
                       {"display": "offline"}):
            self.assertNotIn("firmware_confirm", self.report(**(proof | change)).json())
        answer = self.report(**proof).json()
        self.assertEqual(answer["firmware_confirm"], {
            "id": attempt["id"], "mac": self.target.mac, "previous_boot": attempt["boot"],
            "boot_id": "boot-2", "sha256": self.image_id, "revision": self.revision,
        })
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "confirming")

    def test_silence_at_proof_deadline_is_unknown_and_cannot_start_another(self):
        attempt, _ = self.start_trial()
        self.now += 75 * SECOND
        self.target.boot_id, self.target.counter = "boot-2", 0
        reply = self.report(trial_id=attempt["id"], trial_previous_boot=attempt["boot"],
                            trial_sha256=self.image_id, trial_revision=self.revision,
                            trial_state="proof", firmware_sha256=self.image_id, firmware="0.4.0")
        self.assertNotIn("firmware_confirm", reply.json())
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "unknown")
        self.assertEqual(self.client.post("/api/firmware/download/cancel", headers=OPERATOR,
                                          json={"id": attempt["id"]}).status_code, 409)
        self.assertEqual(self.client.post("/api/firmware/download", headers=OPERATOR,
                                          json={"mac": self.target.mac, "sha256": self.image_id}).status_code, 409)

    def test_proof_immediately_before_deadline_is_acknowledged(self):
        attempt, _ = self.start_trial()
        self.now += 75 * SECOND - 1
        self.target.boot_id, self.target.counter = "boot-2", 0
        response = self.report(trial_id=attempt["id"], trial_previous_boot=attempt["boot"],
                               trial_sha256=self.image_id, trial_revision=self.revision,
                               trial_state="proof", firmware_sha256=self.image_id, firmware="0.4.0")
        self.assertIn("firmware_confirm", response.json())

    def test_switch_authorization_is_short_and_cannot_outlive_trial_deadline(self):
        attempt, initial = self.start_trial()
        ttl = initial["firmware_switch"]["ttl"]
        report = {"download_id": attempt["id"], "download_offset": len(self.image), "download_state": "verified"}
        self.now += 74 * SECOND
        self.assertEqual(self.report(**report).json()["firmware_switch"]["ttl"], 950_000)
        self.now += 950_000
        self.assertNotIn("firmware_switch", self.report(**report).json())
        self.now += 50_000
        self.assertNotIn("firmware_switch", self.report(**report).json())
        self.assertEqual(self.client.post("/api/firmware/download/isolate", headers=OPERATOR,
            json={"id": attempt["id"], "verification": "isolated", "note": "Separated"}).status_code, 200)
        self.assertNotIn("firmware_switch", self.report(**report).json())
        valid = NativeStand(self.target.mac).lib.stand_trial_authorization_valid
        valid.argtypes = [c.c_int64, c.c_int64, c.c_int64]
        valid.restype = c.c_bool
        self.assertFalse(valid(ttl, 0, 75 * SECOND))

    def test_host_reboot_quarantines_an_in_flight_switch_before_isolation(self):
        attempt, _ = self.start_trial()
        ticks = [100 * SECOND]
        read_text = Path.read_text
        def fake_read(path, *args, **kwargs):
            if str(path) == "/proc/sys/kernel/random/boot_id":
                return "new-host-boot"
            return read_text(path, *args, **kwargs)
        with patch("manager.app.now_us", lambda: self.now), \
             patch("manager.app.time.clock_gettime_ns", lambda _: ticks[0] * 1000), \
             patch.object(Path, "read_text", fake_read):
            self.client = TestClient(create_app(self.database, self.key_file))
            self.addCleanup(self.client.close)
            self.target.client = self.client
            self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "unknown")
            body = {"id": attempt["id"], "verification": "isolated", "note": "Separated"}
            path = "/api/firmware/download/isolate"
            self.assertEqual(self.client.post(path, headers=OPERATOR, json=body).status_code, 409)
            ticks[0] += 5 * SECOND + 50_000 - 1
            self.assertEqual(self.client.post(path, headers=OPERATOR, json=body).status_code, 409)
            ticks[0] += 1
            self.assertEqual(self.client.post(path, headers=OPERATOR, json=body).status_code, 200)

    def test_original_boot_cannot_prove_its_own_reboot(self):
        attempt, _ = self.start_trial()
        response = self.report(trial_id=attempt["id"], trial_previous_boot=attempt["boot"],
                               trial_sha256=self.image_id, trial_revision=self.revision,
                               trial_state="proof", firmware_sha256=self.image_id, firmware="0.4.0")
        self.assertNotIn("firmware_confirm", response.json())

    def test_final_report_and_visual_decision_are_bound_to_this_rollout(self):
        attempt, _ = self.start_trial()
        self.target.boot_id, self.target.counter = "boot-2", 0
        proof = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                 "trial_sha256": self.image_id, "trial_revision": self.revision,
                 "trial_state": "proof", "firmware_sha256": self.image_id, "firmware": "0.4.0"}
        self.assertIn("firmware_confirm", self.report(**proof).json())
        path = "/api/firmware/visual"
        decision = {"id": attempt["id"], "sha256": self.image_id, "approved": False}
        self.assertEqual(self.client.post(path, headers=OPERATOR, json=decision).status_code, 409)
        self.target.boot_id, self.target.counter = attempt["boot"], 100
        self.report(**(proof | {"trial_state": "confirmed", "trial_boot": "boot-2"}))
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "confirming")
        self.target.boot_id, self.target.counter = "boot-2", 100
        self.report(**(proof | {"trial_state": "confirmed", "trial_boot": "wrong"}))
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "confirming")
        self.report(**(proof | {"trial_state": "confirmed", "trial_boot": "boot-2"}))
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "awaiting_visual")
        self.assertEqual(self.client.post(path, headers=OPERATOR,
                                         json=decision | {"sha256": "0" * 64}).status_code, 409)
        self.assertEqual(self.client.post(path, headers=OPERATOR, json=decision).status_code, 200)
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "rejected")
        self.assertEqual(self.client.post(path, headers=OPERATOR, json=decision).status_code, 409)

    def test_only_a_definitive_rollback_report_resolves_unknown(self):
        attempt, _ = self.start_trial()
        self.now += 75 * SECOND
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "unknown")
        self.target.boot_id, self.target.counter = "boot-3", 0
        outcome = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                   "trial_sha256": self.image_id, "trial_revision": self.revision,
                   "trial_state": "rollback", "firmware_sha256": "1" * 64}
        self.report(**(outcome | {"firmware_sha256": "2" * 64}))
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "unknown")
        answer = self.report(**outcome).json()
        self.assertEqual(answer["firmware_outcome_ack"]["id"], attempt["id"])
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "rolled_back")

    def test_unknown_first_stand_requires_isolation_and_never_grants_visual_approval(self):
        attempt, _ = self.start_trial()
        self.now += 75 * SECOND
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "unknown")
        path = "/api/firmware/download/isolate"
        record = {"id": attempt["id"], "verification": "powered_off", "note": "Unplugged"}
        self.assertEqual(self.client.post(path, headers=OPERATOR, json=record | {"note": ""}).status_code, 400)
        response = self.client.post(path, headers=OPERATOR, json=record)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["attempt"]["state"], "withdrawn")
        self.assertEqual(response.json()["attempt"]["verification"], "powered_off")
        self.target.boot_id, self.target.counter = "late", 0
        outcome = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                   "trial_sha256": self.image_id, "trial_revision": self.revision,
                   "trial_state": "rollback", "firmware_sha256": "1" * 64}
        self.assertEqual(self.report(**outcome).json()["firmware_outcome_ack"]["id"], attempt["id"])
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "withdrawn")
        self.assertEqual(self.client.post("/api/firmware/visual", headers=OPERATOR,
            json={"id": attempt["id"], "sha256": self.image_id, "approved": True}).status_code, 409)
        self.assertEqual(self.client.post(f"/api/firmware/{self.image_id}/delete", headers=OPERATOR, json={}).status_code, 200)
        self.client = self.start()
        records = self.client.get("/api/firmware/download").json()["isolation_history"]
        self.assertEqual(records[0]["attempt"], attempt["id"])
        self.assertEqual(records[0]["verification"], "powered_off")
        self.assertEqual(records[0]["note"], "Unplugged")
        self.assertEqual(records[0]["sha256"], self.image_id)

    def test_isolated_confirmed_outcome_needs_the_original_proof(self):
        attempt, _ = self.start_trial()
        self.target.boot_id, self.target.counter = "trial-boot", 0
        proof = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                 "trial_sha256": self.image_id, "trial_revision": self.revision,
                 "trial_state": "proof", "firmware_sha256": self.image_id, "firmware": "0.4.0"}
        self.assertIn("firmware_confirm", self.report(**proof).json())
        self.now += 195 * SECOND
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "unknown")
        self.assertEqual(self.client.post("/api/firmware/download/isolate", headers=OPERATOR,
            json={"id": attempt["id"], "verification": "isolated", "note": "Separated"}).status_code, 200)
        self.target.boot_id, self.target.counter = "returning", 0
        outcome = proof | {"trial_state": "confirmed", "trial_boot": "trial-boot"}
        self.assertNotIn("firmware_outcome_ack", self.report(**(outcome | {"trial_boot": "wrong"})).json())
        self.assertIn("firmware_outcome_ack", self.report(**outcome).json())
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "withdrawn")

    def test_restart_while_awaiting_visual_decision_preserves_but_does_not_grant_it(self):
        attempt, _ = self.start_trial()
        self.target.boot_id, self.target.counter = "visual-boot", 0
        proof = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                 "trial_sha256": self.image_id, "trial_revision": self.revision,
                 "trial_state": "proof", "firmware_sha256": self.image_id, "firmware": "0.4.0"}
        self.assertIn("firmware_confirm", self.report(**proof).json())
        self.report(**(proof | {"trial_state": "confirmed", "trial_boot": self.target.boot_id}))
        self.client = self.start()
        self.target.client = self.client
        status = self.client.get("/api/firmware/download").json()
        self.assertEqual(status["attempt"]["state"], "awaiting_visual")
        self.assertIsNone(status["rollout"])
        self.assertEqual(self.client.post("/api/firmware/rollout/start", headers=OPERATOR,
            json={"id": attempt["id"], "targets": []}).status_code, 409)
        self.assertEqual(self.client.post("/api/firmware/visual", headers=OPERATOR,
            json={"id": attempt["id"], "sha256": self.image_id, "approved": True}).status_code, 200)
        self.assertEqual(self.client.get("/api/firmware/download").json()["rollout"]["state"], "choosing")

    def test_lost_final_report_is_unknown_until_a_matching_report_arrives(self):
        attempt, _ = self.start_trial()
        self.target.boot_id, self.target.counter = "boot-2", 0
        proof = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                 "trial_sha256": self.image_id, "trial_revision": self.revision,
                 "trial_state": "proof", "firmware_sha256": self.image_id, "firmware": "0.4.0"}
        self.assertIn("firmware_confirm", self.report(**proof).json())
        self.now += 195 * SECOND
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "unknown")
        answer = self.report(**(proof | {"trial_state": "confirmed", "trial_boot": "boot-2"})).json()
        self.assertIn("firmware_outcome_ack", answer)
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "awaiting_visual")

    def test_manager_restart_keeps_an_authorized_trial_and_its_proof_window(self):
        attempt, _ = self.start_trial()
        self.client = self.start()
        self.target.client = self.client
        self.target.boot_id, self.target.counter = "boot-2", 0
        response = self.report(trial_id=attempt["id"], trial_previous_boot=attempt["boot"],
                               trial_sha256=self.image_id, trial_revision=self.revision,
                               trial_state="proof", firmware_sha256=self.image_id, firmware="0.4.0")
        self.assertIn("firmware_confirm", response.json())
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "confirming")

    def test_approval_during_reboot_does_not_repeat_the_switch_offer(self):
        attempt, _ = self.start_trial()
        self.assertEqual(self.approve().status_code, 200)
        reply = self.report(download_id=attempt["id"], download_offset=len(self.image), download_state="verified")
        self.assertNotIn("firmware_switch", reply.json())
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "rebooting")

    def test_first_and_only_returning_stand_does_not_update_current_peer(self):
        peer = self.polled(2)
        self.put_draft([place(1, stand=1), place(2, stand=2)])
        release = self.approve().json()
        self.now, self.revision = release["start_time"] + SECOND, release["revision"]
        peer.poll(playing=self.revision, stored_revision=self.revision, updater=4, restore_rescue=1,
                  firmware_sha256=self.image_id, fallback=True, display="show",
                  identify_seen=0, test_seen=0, test_remaining=0)
        self.report()
        status = self.client.get("/api/firmware/download", params={"sha256": self.image_id}).json()
        peer_target = next(t for t in status["targets"] if t["mac"] == peer.mac)
        self.assertIn("Stand already runs this image.", peer_target["reasons"])
        attempt, _ = self.start_trial()
        peer_reply = peer.poll(playing=self.revision, stored_revision=self.revision).json()
        self.assertNotIn("firmware_switch", peer_reply)
        self.assertNotIn("firmware_download", peer_reply)
        self.target.boot_id, self.target.counter = "boot-2", 0
        proof = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                 "trial_sha256": self.image_id, "trial_revision": self.revision,
                 "trial_state": "proof", "firmware_sha256": self.image_id, "firmware": "0.4.0"}
        self.assertIn("firmware_confirm", self.report(**proof).json())
        self.report(**(proof | {"trial_state": "confirmed", "trial_boot": "boot-2"}))
        result = self.client.post("/api/firmware/visual", headers=OPERATOR,
                                  json={"id": attempt["id"], "sha256": self.image_id, "approved": True})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["attempt"]["state"], "approved")

    def test_native_playback_and_manager_exchange_share_the_trial_identity(self):
        attempt, switch = self.start_trial()
        native = NativeStand(self.target.mac)
        native.time_sample(SECOND, self.now, self.now, SECOND)
        release = self.client.get("/api/live").json()["playing"]
        self.assertTrue(native.release(base64.b64decode(release["pp01"]), release["start_time"], SECOND))
        check = native.lib.stand_trial_confirmable
        check.argtypes = [c.c_void_p, c.POINTER(Trial), c.POINTER(Trial), c.c_int64]
        check.restype = c.c_bool
        self.target.boot_id, self.target.counter = "boot-2", 0
        mac = (c.c_uint8 * 6).from_buffer_copy(bytes.fromhex(self.target.mac))
        trial = Trial(attempt["id"], self.revision, mac, attempt["boot"].encode(), b"boot-2", self.image_id.encode())
        self.assertEqual(switch["firmware_switch"]["sha256"], self.image_id)
        proof = {"trial_id": trial.id, "trial_previous_boot": trial.previous_boot.decode(),
                 "trial_sha256": trial.sha256.decode(), "trial_revision": trial.revision,
                 "trial_state": "proof", "playing": native.poll_fields(2 * SECOND).playing,
                 "firmware_sha256": self.image_id, "firmware": "0.4.0"}
        ack = self.report(**proof).json()["firmware_confirm"]
        confirmation = Trial(ack["id"], ack["revision"], mac, ack["previous_boot"].encode(),
                             ack["boot_id"].encode(), ack["sha256"].encode())
        self.assertTrue(check(native.state, c.byref(trial), c.byref(confirmation), 2 * SECOND))
        answer = self.report(**(proof | {"trial_state": "confirmed", "trial_boot": "boot-2"})).json()
        self.assertIn("firmware_outcome_ack", answer)
        self.assertEqual(self.client.get("/api/firmware/download").json()["attempt"]["state"], "awaiting_visual")
