"""Sequential rollout through operator requests and signed stand polls."""

from test_firmware_confirmation import Confirmation
from test_manager_releases import OPERATOR, SECOND, place


class Rollout(Confirmation):
    def setup_queue(self):
        peers = [self.polled(2), self.polled(3)]
        self.put_draft([place(n, stand=n) for n in (1, 2, 3)])
        release = self.approve().json()
        self.now, self.revision = release["start_time"] + SECOND, release["revision"]
        for peer in peers:
            self.peer_report(peer)
        attempt, _ = self.start_trial()
        self.confirm(self.target, attempt, first=True)
        result = self.client.post("/api/firmware/rollout/start", headers=OPERATOR,
                                  json={"id": attempt["id"], "targets": [p.mac for p in peers]})
        self.assertEqual(result.status_code, 200, result.text)
        return attempt["id"], peers

    def peer_report(self, peer, **extra):
        return peer.poll(**(dict(playing=self.revision, stored_revision=self.revision, updater=2,
                                 firmware_sha256="1" * 64, fallback=True, display="show",
                                 identify_seen=0, test_seen=0, test_remaining=0) | extra))

    def confirm(self, peer, attempt, first=False):
        report = self.report if first else lambda **fields: self.peer_report(peer, **fields)
        if not first:
            self.assertIn("firmware_switch", report(download_id=attempt["id"], download_offset=len(self.image),
                                                     download_state="verified").json())
        peer.boot_id, peer.counter = peer.boot_id + "-new", 0
        proof = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                 "trial_sha256": self.image_id, "trial_revision": self.revision,
                 "trial_state": "proof", "firmware_sha256": self.image_id, "firmware": "0.4.0"}
        self.assertIn("firmware_confirm", report(**proof).json())
        self.assertIn("firmware_outcome_ack", report(**(proof | {"trial_state": "confirmed", "trial_boot": peer.boot_id})).json())
        if first:
            self.assertEqual(self.client.post("/api/firmware/visual", headers=OPERATOR,
                json={"id": attempt["id"], "sha256": self.image_id, "approved": True}).status_code, 200)

    def control(self, id, action):
        return self.client.post("/api/firmware/rollout/control", headers=OPERATOR,
                                json={"id": id, "action": action})

    def test_only_confirmed_target_advances_and_pause_blocks_next(self):
        id, (second, third) = self.setup_queue()
        first_offer = self.peer_report(second).json()["firmware_download"]
        self.assertNotIn("firmware_download", self.peer_report(third).json())
        self.assertEqual(self.control(id, "pause").status_code, 200)
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.assertEqual(attempt["id"], first_offer["id"])
        self.confirm(second, attempt)
        self.assertNotIn("firmware_download", self.peer_report(third).json())
        self.assertEqual(self.control(id, "resume").status_code, 200)
        self.assertIn("firmware_download", self.peer_report(third).json())

    def test_show_approval_withdraws_download_and_resume_rechecks(self):
        id, (second, third) = self.setup_queue()
        offer = self.peer_report(second).json()["firmware_download"]
        self.assertEqual(self.approve().status_code, 200)
        self.assertNotIn("sha256", self.peer_report(second).json()["firmware_download"])
        self.assertEqual(self.client.get("/api/firmware/download").json()["rollout"]["state"], "paused")
        history = self.client.get("/api/firmware/download").json()["history"][0]
        self.assertEqual(history["targets"][0]["attempts"][0]["state"], "cancelled")
        self.assertEqual(self.control(id, "resume").status_code, 200)
        status = self.client.get("/api/firmware/download").json()["rollout"]
        self.assertEqual(status["state"], "paused")
        self.assertIn("pending", status["reason"])
        self.assertNotIn("firmware_download", self.peer_report(third).json())
        self.assertEqual(offer["id"], self.client.get("/api/firmware/download").json()["attempt"]["id"])

    def test_stop_withdraws_unswitched_work(self):
        id, (second, third) = self.setup_queue()
        self.peer_report(second)
        self.assertEqual(self.control(id, "stop").status_code, 200)
        self.assertNotIn("sha256", self.peer_report(second).json()["firmware_download"])
        self.assertNotIn("firmware_download", self.peer_report(third).json())
        self.assertEqual(self.client.get("/api/firmware/download").json()["rollout"]["state"], "stopped")

    def test_failure_and_missing_confirmation_pause_without_advancing(self):
        id, (second, third) = self.setup_queue()
        offer = self.peer_report(second).json()["firmware_download"]
        self.peer_report(second, download_id=offer["id"], download_offset=4096,
                         download_state="failed", download_error="write failed")
        status = self.client.get("/api/firmware/download").json()["rollout"]
        self.assertEqual(status["state"], "paused")
        self.assertEqual(status["targets"][0]["error"], "write failed")
        self.assertEqual(self.control(id, "resume").status_code, 409)
        self.assertNotIn("firmware_download", self.peer_report(third).json())

    def test_show_approval_during_reboot_preserves_proof_but_pauses_queue(self):
        id, (second, third) = self.setup_queue()
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.assertIn("firmware_switch", self.peer_report(second, download_id=attempt["id"],
                      download_offset=len(self.image), download_state="verified").json())
        self.assertEqual(self.approve().status_code, 200)
        second.boot_id, second.counter = "second-new-boot", 0
        proof = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                 "trial_sha256": self.image_id, "trial_revision": self.revision,
                 "trial_state": "proof", "firmware_sha256": self.image_id, "firmware": "0.4.0"}
        self.assertIn("firmware_confirm", self.peer_report(second, **proof).json())
        self.assertIn("firmware_outcome_ack", self.peer_report(second, **(proof | {
            "trial_state": "confirmed", "trial_boot": second.boot_id})).json())
        status = self.client.get("/api/firmware/download").json()["rollout"]
        self.assertEqual(status["state"], "paused")
        self.assertEqual(status["targets"][0]["state"], "complete")
        self.assertNotIn("firmware_download", self.peer_report(third).json())

    def test_target_rechecked_after_previous_confirmation(self):
        id, (second, third) = self.setup_queue()
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.peer_report(third, fallback=False)
        self.confirm(second, attempt)
        status = self.client.get("/api/firmware/download").json()["rollout"]
        self.assertEqual(status["state"], "paused")
        self.assertIn("fallback", status["reason"])
        self.assertNotIn("firmware_download", self.peer_report(third).json())

    def test_stopped_history_survives_image_deletion(self):
        id, (second, third) = self.setup_queue()
        self.control(id, "stop")
        self.assertEqual(self.client.post(f"/api/firmware/{self.image_id}/delete", headers=OPERATOR,
                                          json={}).status_code, 200)
        history = self.client.get("/api/firmware/download").json()["history"]
        self.assertEqual(history[0]["id"], id)
        self.assertEqual(history[0]["sha256"], self.image_id)
        self.assertEqual([t["mac"] for t in history[0]["targets"]], [second.mac, third.mac])

    def test_new_rollout_cannot_reuse_previous_visual_approval(self):
        id, (second, third) = self.setup_queue()
        self.control(id, "stop")
        self.peer_report(second)
        result = self.client.post("/api/firmware/download", headers=OPERATOR,
                                  json={"mac": second.mac, "sha256": self.image_id})
        self.assertEqual(result.status_code, 200, result.text)
        fresh = result.json()["attempt"]
        path = "/api/firmware/rollout/start"
        self.assertEqual(self.client.post(path, headers=OPERATOR,
                                          json={"id": id, "targets": [third.mac]}).status_code, 409)
        self.assertEqual(self.client.post(path, headers=OPERATOR,
                                          json={"id": fresh["id"], "targets": [third.mac]}).status_code, 409)
        self.assertNotIn("firmware_download", self.peer_report(third).json())

    def test_successful_confirmation_advances_once_and_completes_queue(self):
        id, (second, third) = self.setup_queue()
        second_attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.confirm(second, second_attempt)
        third_attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.assertNotEqual(second_attempt["id"], third_attempt["id"])
        self.assertEqual(third_attempt["mac"], third.mac)
        self.confirm(third, third_attempt)
        status = self.client.get("/api/firmware/download").json()["rollout"]
        self.assertEqual(status["state"], "complete")
        self.assertEqual([t["state"] for t in status["targets"]], ["complete", "complete"])
        self.assertEqual(self.client.post(f"/api/firmware/{self.image_id}/delete", headers=OPERATOR,
                                          json={}).status_code, 200)

    def test_missing_confirmation_is_unknown_and_blocks_the_queue(self):
        id, (second, third) = self.setup_queue()
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.peer_report(second, download_id=attempt["id"], download_offset=len(self.image), download_state="verified")
        self.now += 75 * SECOND
        status = self.client.get("/api/firmware/download").json()["rollout"]
        self.assertEqual(status["state"], "paused")
        self.assertEqual(status["targets"][0]["attempt_state"], "unknown")
        self.assertEqual(self.control(id, "resume").status_code, 409)
        self.assertNotIn("firmware_download", self.peer_report(third).json())

    def test_selection_requires_visual_approval_and_is_frozen(self):
        peer = self.polled(2)
        newcomer = self.polled(3)
        self.put_draft([place(n, stand=n) for n in (1, 2, 3)])
        release = self.approve().json()
        self.now, self.revision = release["start_time"] + SECOND, release["revision"]
        fields = dict(playing=self.revision, stored_revision=self.revision, updater=2,
                      firmware_sha256="1" * 64, fallback=True, display="show",
                      identify_seen=0, test_seen=0, test_remaining=0)
        peer.poll(**fields)
        newcomer.poll(**(fields | {"fallback": False}))
        attempt, _ = self.start_trial()
        path = "/api/firmware/rollout/start"
        selection = {"id": attempt["id"], "targets": [peer.mac]}
        self.assertEqual(self.client.post(path, headers=OPERATOR, json=selection).status_code, 409)
        self.target.boot_id, self.target.counter = "boot-2", 0
        proof = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                 "trial_sha256": self.image_id, "trial_revision": self.revision,
                 "trial_state": "proof", "firmware_sha256": self.image_id, "firmware": "0.4.0"}
        self.assertIn("firmware_confirm", self.report(**proof).json())
        self.report(**(proof | {"trial_state": "confirmed", "trial_boot": "boot-2"}))
        self.client.post("/api/firmware/visual", headers=OPERATOR,
                         json={"id": attempt["id"], "sha256": self.image_id, "approved": True})
        self.client = self.start()
        peer.client = self.client
        newcomer.client = self.client
        peer.poll(**fields)
        self.assertEqual(self.client.get("/api/firmware/download").json()["rollout"]["state"], "choosing")
        result = self.client.post(path, headers=OPERATOR, json=selection)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual([t["mac"] for t in result.json()["rollout"]["targets"]], [peer.mac])
        self.assertEqual(self.client.post(path, headers=OPERATOR, json=selection).status_code, 409)
        newcomer.poll(**fields)
        self.assertNotIn("firmware_download", newcomer.poll(**fields).json())
        self.assertEqual(self.client.post(f"/api/firmware/{self.image_id}/delete", headers=OPERATOR,
                                          json={}).status_code, 409)
