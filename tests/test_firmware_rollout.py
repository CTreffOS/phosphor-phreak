"""Sequential rollout through operator requests and signed stand polls."""

from test_firmware_confirmation import Confirmation
from test_manager_releases import OPERATOR, SECOND, place


class Rollout(Confirmation):
    def test_bundle_application_requires_operator_rollout_and_files_stay_while_in_use(self):
        import base64
        import hashlib

        from test_manager_bundles import bundle
        from test_manager_firmware import application, sign

        image = sign(application(usb4=True, version=b"0.4.1"), self.key)
        data, _, files = bundle(self.key, image=image, version="0.4.1")
        before = self.client.get("/api/firmware/download").json()
        imported = self.client.post("/api/firmware", headers=OPERATOR,
                                   json={"bundle": base64.b64encode(data).decode()})
        self.assertEqual(imported.status_code, 201, imported.text)
        self.assertEqual(self.client.get("/api/firmware/download").json(), before)
        self.assertNotIn("firmware_download", self.report().json())
        self.image = image
        self.image_id = hashlib.sha256(image).hexdigest()
        self.setup_queue(version="0.4.1")
        self.assertEqual(self.client.get("/api/firmware/download").json()["rollout"]["sha256"], self.image_id)
        prefix = f"/api/firmware/{self.image_id}"
        self.assertEqual(self.client.post(prefix + "/delete", headers=OPERATOR, json={}).status_code, 409)
        self.assertEqual(self.client.get(prefix).content, image)
        for name, content in files.items():
            self.assertEqual(self.client.get(prefix + "/bundle/" + name).content, content)

    def test_bundle_migration_preserves_duplicate_legacy_versions_and_rollout_history(self):
        import base64
        import hashlib
        import sqlite3

        from test_manager_bundles import bundle
        from test_manager_firmware import application, sign

        rollout_id, _ = self.setup_queue()
        self.assertEqual(self.control(rollout_id, "stop").status_code, 200)
        legacy = sign(application(usb4=True), self.key)
        second = hashlib.sha256(legacy).hexdigest()
        with sqlite3.connect(self.database) as db:
            db.execute("INSERT INTO firmware_images VALUES (?, ?, ?)", (second, "0.4.0", len(legacy)))
            db.execute("INSERT INTO firmware_files VALUES (?, ?)", (second, legacy))
        self.assertEqual(self.client.post(f"/api/firmware/{second}/delete",
                                         headers=OPERATOR, json={}).status_code, 200)
        before_images = self.client.get("/api/firmware").json()
        before_history = self.client.get("/api/firmware/download").json()["history"]
        # Simulate the pre-bundle schema without changing any legacy records.
        with sqlite3.connect(self.database) as db:
            db.execute("DROP TABLE firmware_bundle_files")
            db.execute("DROP TABLE firmware_bundles")
        self.client = self.start()
        data, _, _ = bundle(self.key, image=legacy)
        response = self.client.post("/api/firmware", headers=OPERATOR,
                                    json={"bundle": base64.b64encode(data).decode()})
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("legacy", response.json()["error"])
        self.assertEqual(self.client.get("/api/firmware").json(), before_images)
        self.assertEqual(self.client.get("/api/firmware/download").json()["history"], before_history)
        # The deleted duplicate retains its original identity too.
        restored = self.client.post("/api/firmware", headers=OPERATOR,
                                   json={"image": base64.b64encode(legacy).decode()})
        self.assertEqual(restored.json()["sha256"], second)

    def setup_queue(self, version="0.4.0"):
        peers = [self.polled(2), self.polled(3)]
        self.put_draft([place(n, stand=n) for n in (1, 2, 3)])
        release = self.approve().json()
        self.now, self.revision = release["start_time"] + SECOND, release["revision"]
        for peer in peers:
            self.peer_report(peer)
        attempt, _ = self.start_trial()
        self.confirm(self.target, attempt, first=True, version=version)
        result = self.client.post("/api/firmware/rollout/start", headers=OPERATOR,
                                  json={"id": attempt["id"], "targets": [p.mac for p in peers]})
        self.assertEqual(result.status_code, 200, result.text)
        return attempt["id"], peers

    def peer_report(self, peer, **extra):
        return peer.poll(**(dict(playing=self.revision, stored_revision=self.revision, updater=4, restore_rescue=1,
                                 firmware_sha256="1" * 64, fallback=True, display="show",
                                 identify_seen=0, test_seen=0, test_remaining=0) | extra))

    def confirm(self, peer, attempt, first=False, version="0.4.0"):
        report = self.report if first else lambda **fields: self.peer_report(peer, **fields)
        if not first:
            self.assertIn("firmware_switch", report(download_id=attempt["id"], download_offset=len(self.image),
                                                     download_state="verified").json())
        peer.boot_id, peer.counter = peer.boot_id + "-new", 0
        proof = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                 "trial_sha256": self.image_id, "trial_revision": self.revision,
                 "trial_state": "proof", "firmware_sha256": self.image_id, "firmware": version}
        self.assertIn("firmware_confirm", report(**proof).json())
        self.assertIn("firmware_outcome_ack", report(**(proof | {"trial_state": "confirmed", "trial_boot": peer.boot_id})).json())
        if first:
            self.assertEqual(self.client.post("/api/firmware/visual", headers=OPERATOR,
                json={"id": attempt["id"], "sha256": self.image_id, "approved": True}).status_code, 200)

    def control(self, id, action):
        body = {"id": id, "action": action}
        if action in ("skip", "retry"):
            targets = self.client.get("/api/firmware/download").json()["rollout"]["targets"]
            target = next((t for t in targets if t["state"] == "failed"), None)
            target = target or next((t for t in targets if t["state"] == "queued"), None)
            if target:
                body.update(position=target["position"], attempt=target["attempt"])
        return self.client.post("/api/firmware/rollout/control", headers=OPERATOR,
                                json=body)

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

    def test_ineligible_queued_stand_can_be_skipped_without_a_fake_attempt(self):
        id, (second, third) = self.setup_queue()
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.peer_report(third, fallback=False)
        self.confirm(second, attempt)
        self.assertEqual(self.control(id, "skip").status_code, 200)
        status = self.client.get("/api/firmware/download").json()["rollout"]
        self.assertEqual(status["targets"][1]["state"], "skipped")
        self.assertEqual(status["targets"][1]["attempts"], [])
        self.assertEqual(status["state"], "paused")
        self.assertEqual(self.control(id, "resume").status_code, 200)
        self.assertEqual(self.client.get("/api/firmware/download").json()["rollout"]["state"], "complete")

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

    def test_late_rollback_reconciles_unknown_without_starting_next(self):
        id, (second, third) = self.setup_queue()
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.peer_report(second, download_id=attempt["id"], download_offset=len(self.image), download_state="verified")
        self.now += 75 * SECOND
        self.assertEqual(self.client.get("/api/firmware/download").json()["rollout"]["targets"][0]["attempt_state"], "unknown")
        second.boot_id, second.counter = "rollback-boot", 0
        outcome = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                   "trial_sha256": self.image_id, "trial_revision": self.revision,
                   "trial_state": "rollback", "firmware_sha256": "1" * 64}
        self.assertIn("firmware_outcome_ack", self.peer_report(second, **outcome).json())
        status = self.client.get("/api/firmware/download").json()["rollout"]
        self.assertEqual(status["state"], "paused")
        self.assertEqual(status["targets"][0]["attempt_state"], "rolled_back")
        self.assertEqual(self.control(id, "skip").status_code, 200)
        self.assertNotIn("firmware_download", self.peer_report(third).json())
        self.assertEqual(self.control(id, "resume").status_code, 200)
        self.assertIn("firmware_download", self.peer_report(third).json())

    def test_late_final_confirmation_reconciles_after_restart_but_requires_resume(self):
        id, (second, third) = self.setup_queue()
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.peer_report(second, download_id=attempt["id"], download_offset=len(self.image), download_state="verified")
        second.boot_id, second.counter = "confirmed-boot", 0
        proof = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                 "trial_sha256": self.image_id, "trial_revision": self.revision,
                 "trial_state": "proof", "firmware_sha256": self.image_id, "firmware": "0.4.0"}
        self.assertIn("firmware_confirm", self.peer_report(second, **proof).json())
        self.now += 195 * SECOND
        self.assertEqual(self.client.get("/api/firmware/download").json()["rollout"]["targets"][0]["attempt_state"], "unknown")
        self.client = self.start()
        second.client = third.client = self.client
        self.assertIn("firmware_outcome_ack", self.peer_report(second, **(proof | {"trial_state": "confirmed", "trial_boot": second.boot_id})).json())
        status = self.client.get("/api/firmware/download").json()["rollout"]
        self.assertEqual(status["state"], "paused")
        self.assertEqual(status["targets"][0]["state"], "complete")
        self.assertNotIn("firmware_download", self.peer_report(third).json())
        self.assertEqual(self.control(id, "resume").status_code, 200)
        self.assertIn("firmware_download", self.peer_report(third).json())

    def test_restart_during_transfer_requires_explicit_retry_and_resume(self):
        id, (second, third) = self.setup_queue()
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.peer_report(second, download_id=attempt["id"], download_offset=4096, download_state="downloading")
        self.client = self.start()
        second.client = third.client = self.client
        status = self.client.get("/api/firmware/download").json()["rollout"]
        self.assertEqual(status["state"], "paused")
        self.assertEqual(status["targets"][0]["attempt_state"], "cancelled")
        self.assertNotIn("sha256", self.peer_report(second).json()["firmware_download"])
        self.assertEqual(self.control(id, "resume").status_code, 409)
        self.assertEqual(self.control(id, "retry").status_code, 200)
        self.assertNotIn("firmware_download", self.peer_report(third).json())
        self.assertEqual(self.control(id, "resume").status_code, 200)
        self.assertNotEqual(self.peer_report(second).json()["firmware_download"]["id"], attempt["id"])

    def test_restart_during_reboot_preserves_proof_and_requires_manual_resume(self):
        id, (second, third) = self.setup_queue()
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.assertIn("firmware_switch", self.peer_report(second, download_id=attempt["id"],
                      download_offset=len(self.image), download_state="verified").json())
        self.client = self.start()
        second.client = third.client = self.client
        self.confirm(second, attempt)
        status = self.client.get("/api/firmware/download").json()["rollout"]
        self.assertEqual(status["state"], "paused")
        self.assertEqual(status["targets"][0]["state"], "complete")
        self.assertNotIn("firmware_download", self.peer_report(third).json())
        self.assertEqual(self.control(id, "resume").status_code, 200)
        self.assertIn("firmware_download", self.peer_report(third).json())

    def test_isolation_withdraws_unknown_and_late_report_cannot_reactivate(self):
        id, (second, third) = self.setup_queue()
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.peer_report(second, download_id=attempt["id"], download_offset=len(self.image), download_state="verified")
        self.now += 75 * SECOND
        self.client.get("/api/firmware/download")
        self.assertEqual(self.control(id, "skip").status_code, 409)
        response = self.client.post("/api/firmware/rollout/control", headers=OPERATOR,
                                    json={"id": id, "action": "isolate", "attempt": attempt["id"],
                                          "verification": "powered_off", "note": "Unplugged at stand"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.control(id, "skip").status_code, 200)
        self.peer_report(third)
        self.assertEqual(self.control(id, "resume").status_code, 200)
        self.assertIn("firmware_download", self.peer_report(third).json())
        second.boot_id, second.counter = "late-rollback", 0
        outcome = {"trial_id": attempt["id"], "trial_previous_boot": attempt["boot"],
                   "trial_sha256": self.image_id, "trial_revision": self.revision,
                   "trial_state": "rollback", "firmware_sha256": "1" * 64}
        self.assertEqual(self.peer_report(second, **outcome).json()["firmware_outcome_ack"]["id"], attempt["id"])
        history = self.client.get("/api/firmware/download").json()["history"][0]
        target = history["targets"][0]
        self.assertEqual(target["state"], "skipped")
        self.assertEqual(target["attempts"][0]["state"], "withdrawn")
        self.assertEqual(target["attempts"][0]["verification"], "powered_off")
        self.assertEqual(target["attempts"][0]["note"], "Unplugged at stand")
        self.assertEqual(self.control(id, "stop").status_code, 200)
        stopped_history = self.client.get("/api/firmware/download").json()["history"][0]
        self.assertEqual(self.client.post(f"/api/firmware/{self.image_id}/delete", headers=OPERATOR,
                                          json={}).status_code, 200)
        self.assertEqual(self.client.get("/api/firmware/download").json()["history"][0], stopped_history)
        saved = self.client.get("/api/firmware/download").json()["history"][0]["targets"][0]
        self.assertEqual(saved, target)

    def test_retry_is_deliberate_and_rechecks_eligibility(self):
        id, (second, third) = self.setup_queue()
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.peer_report(second, download_id=attempt["id"], download_offset=4096,
                         download_state="failed", download_error="write failed")
        self.assertEqual(self.control(id, "retry").status_code, 200)
        self.assertNotIn("sha256", self.peer_report(second, fallback=False).json()["firmware_download"])
        self.assertEqual(self.control(id, "resume").status_code, 200)
        status = self.client.get("/api/firmware/download").json()["rollout"]
        self.assertEqual(status["state"], "paused")
        self.assertIn("fallback", status["reason"])
        self.peer_report(second)
        self.assertEqual(self.control(id, "resume").status_code, 200)
        offer = self.peer_report(second).json()["firmware_download"]
        self.assertNotEqual(offer["id"], attempt["id"])
        self.assertNotIn("firmware_download", self.peer_report(third).json())
        attempts = self.client.get("/api/firmware/download").json()["rollout"]["targets"][0]["attempts"]
        self.assertEqual([a["state"] for a in attempts], ["failed", "offered"])

    def test_stale_recovery_control_cannot_skip_a_different_stand(self):
        id, (second, third) = self.setup_queue()
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.peer_report(second, download_id=attempt["id"], download_offset=4096, download_state="failed")
        result = self.client.post("/api/firmware/rollout/control", headers=OPERATOR,
                                  json={"id": id, "action": "skip", "position": 2})
        self.assertEqual(result.status_code, 409)
        self.assertEqual(self.client.get("/api/firmware/download").json()["rollout"]["targets"][0]["state"], "failed")

    def test_stopped_unknown_remains_blocking_until_recorded_isolation(self):
        id, (second, third) = self.setup_queue()
        attempt = self.client.get("/api/firmware/download").json()["attempt"]
        self.peer_report(second, download_id=attempt["id"], download_offset=len(self.image), download_state="verified")
        self.now += 75 * SECOND
        self.client.get("/api/firmware/download")
        self.assertEqual(self.control(id, "stop").status_code, 200)
        self.assertEqual(self.client.post("/api/firmware/download", headers=OPERATOR,
                                         json={"mac": third.mac, "sha256": self.image_id}).status_code, 409)
        response = self.client.post("/api/firmware/rollout/control", headers=OPERATOR,
                                    json={"id": id, "action": "isolate", "attempt": attempt["id"],
                                          "verification": "isolated", "note": "Separated from power and network"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["rollout"]["state"], "stopped")
        self.assertEqual(self.control(id, "resume").status_code, 409)

    def test_selection_requires_visual_approval_and_is_frozen(self):
        peer = self.polled(2)
        newcomer = self.polled(3)
        self.put_draft([place(n, stand=n) for n in (1, 2, 3)])
        release = self.approve().json()
        self.now, self.revision = release["start_time"] + SECOND, release["revision"]
        fields = dict(playing=self.revision, stored_revision=self.revision, updater=4, restore_rescue=1,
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
