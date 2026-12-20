import base64
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_manager_releases import OPERATOR, OperatorTest, place
from test_stand_poll import MAC, SECOND, RED, Shell, solid
from test_manager import create_app, TestClient

PEER = "a0b1c2d3e4f6"
WHITE = "000000ff"
API = "/api/device-test"


class DeviceTest(OperatorTest):
    def setUp(self):
        super().setUp()
        self.target = Shell(self)
        self.target.poll()
        self.peer = Shell(self, PEER)
        self.peer.poll()
        self.now += 6 * SECOND
        self.places = [place(1, stand=2), place(2, active=False, x=1, y=0)]

    def issue(self, mac=MAC, color=WHITE):
        return self.client.post(API, headers=OPERATOR, json={
            "mac": mac, "place": 2, "places": self.places, "cues": [solid(color), solid(RED)]
        })

    def status(self):
        return self.client.get(API).json()["test"]

    def test_first_cue_is_visible_even_just_after_number_assignment(self):
        spare = Shell(self, "a0b1c2d3e4f7")
        spare.poll()
        self.issue(spare.mac)
        spare.poll()
        self.assertEqual(spare.core.frame(spare.local()), [(0, 0, 0, 63)] * 12)

    def test_normal_rgbw_level_changes_without_restarting_and_setup_wins(self):
        self.issue(color="c8645028")
        for level, expected in [(50, (50, 100, 40, 20)), (0, (0, 0, 0, 0))]:
            self.client.post("/api/stands/brightness", json={"brightness": level}, headers=OPERATOR)
            self.target.poll()
            self.assertEqual(self.target.core.frame(self.target.local()), [expected] * 12)
        self.target.core.hotspot()
        self.assertNotEqual(self.target.core.frame(self.target.local())[0], (0, 0, 0, 0))

    def test_lost_ack_survives_restart_until_latest_expiry(self):
        self.issue()
        issued = self.now
        self.now += 15 * SECOND - 1
        self.target.poll(latency=0)
        self.assertEqual(self.target.core.frame(self.target.local())[0], (0, 0, 0, 63))
        self.client = self.start()
        self.now += 1
        self.assertEqual(self.status()["state"], "unreachable")
        self.now = issued + 135 * SECOND - 1
        self.peer.poll(latency=0)
        self.assertEqual(self.issue(PEER).status_code, 409)
        self.assertNotEqual(self.target.core.frame(self.target.local())[0], (0, 0, 0, 63))
        self.now += 1
        self.assertEqual(self.issue(PEER).status_code, 200)

    def test_offer_expires_in_transit_and_after_reboot(self):
        self.issue()
        self.now += 14 * SECOND
        reply = self.target.poll(latency=SECOND // 2).json()
        self.assertIn("pp01", reply["device_test"])
        self.assertNotEqual(self.target.core.frame(self.target.local())[0], (0, 0, 0, 63))
        self.assertNotIn("pp01", self.target.poll(latency=0).json()["device_test"])
        self.issue()
        old = self.target.poll().json()
        reboot = Shell(self)
        reboot.boot = "0000111122223333"
        reboot.answer(old, reboot.local(), reboot.local())
        self.now += 6 * SECOND
        self.assertNotEqual(reboot.core.frame(reboot.local())[0], (0, 0, 0, 63))
        self.assertNotIn("pp01", reboot.poll().json().get("device_test", {}))
        reboot.poll()
        self.assertIsNone(self.status())

    def test_an_old_boot_report_after_restart_cannot_free_the_slot(self):
        old = Shell(self)
        old.boot = "0000111122223333"
        raw = old.body()
        self.issue()
        self.target.poll()
        self.client = self.start()
        self.stand(MAC).send(raw)
        self.peer.poll()
        self.assertEqual(self.issue(PEER).status_code, 409)

    def test_repeat_supersedes_even_delayed_duplicates_and_runs_120_seconds(self):
        self.issue()
        old = self.target.poll().json()
        self.now += 7 * SECOND
        self.issue(color="0000ff00")
        new = self.target.poll().json()
        start = self.target.local()
        core = self.target.core
        self.assertEqual(core.frame(start)[0], (0, 0, 63, 0))
        for reply in (old, new):
            self.target.answer(reply, start + SECOND, start + SECOND)
        core.identify(start + 2 * SECOND)
        self.assertEqual(core.frame(start + 2 * SECOND)[0], (55,) * 4)
        self.assertEqual(core.frame(start + 120 * SECOND - 1)[0], (0, 63, 0, 16))
        self.assertNotEqual(core.frame(start + 120 * SECOND)[0], (0, 0, 63, 0))

    def test_unsupported_busy_and_unreachable_stands_cannot_be_chosen(self):
        legacy = self.polled(3)
        busy = self.polled(4, test_seen=0, test_remaining=0, updating=True)
        targets = self.client.get(API).json()["targets"]
        self.assertEqual([s["mac"] for s in targets], [MAC, PEER])
        for stand in (legacy, busy):
            self.assertEqual(self.issue(stand.mac).status_code, 409)
        self.now += 31 * SECOND
        self.assertEqual(self.issue().status_code, 409)
        self.assertEqual(self.client.post(API, json={}).status_code, 403)
        self.assertEqual(self.client.post(API + "/end", json={}).status_code, 403)

    def test_pending_release_takes_over_during_outage(self):
        self.put_draft([place(1, stand=1)], [solid(RED)])
        release = self.approve().json()
        self.target.poll()
        self.issue()
        self.target.poll()
        start = self.target.local() + release["start_time"] - self.now
        self.assertEqual(self.target.core.frame(start - 1)[0], (0, 0, 0, 63))
        self.assertEqual(self.target.core.frame(start + SECOND)[0], (0, 63, 0, 16))
        self.now = release["start_time"] + SECOND
        self.target.poll()
        self.assertIsNone(self.status())

    def test_an_offer_in_flight_cannot_interrupt_a_new_release(self):
        self.put_draft([place(1, stand=1)], [solid(RED)])
        release = self.approve().json()
        self.target.poll()
        self.now = release["start_time"] - SECOND
        self.issue()
        self.target.poll(latency=600_000)
        self.now += SECOND
        self.assertEqual(self.target.core.frame(self.target.local())[0], (0, 63, 0, 16))
        self.assertNotIn("pp01", self.target.poll().json().get("device_test", {}))

    def test_end_on_next_poll_rejoins_peer_at_current_cue(self):
        self.put_draft([place(1, stand=1), place(2, stand=2)],
                       [solid(RED), solid("0000ff00")])
        release = self.approve().json()
        self.target.poll()
        self.peer.poll()
        self.now = release["start_time"] + SECOND
        self.target.poll()
        self.peer.poll()
        self.issue()
        self.target.poll()
        self.now += 6 * SECOND
        self.assertEqual(self.target.core.frame(self.target.local())[0], (0, 63, 0, 16))
        self.assertEqual(self.peer.core.frame(self.peer.local())[0], (0, 0, 63, 0))
        end = self.client.post(API + "/end", json={"id": self.status()["id"]}, headers=OPERATOR)
        self.assertEqual(end.status_code, 200)
        self.assertTrue(self.status()["ending"])
        self.target.poll()
        self.assertEqual(self.target.core.frame(self.target.local()), self.peer.core.frame(self.peer.local()))
        self.assertEqual(self.issue(PEER).status_code, 409)
        self.target.poll()
        self.assertIsNone(self.status())
        self.assertEqual(self.issue(PEER).status_code, 200)
        self.assertEqual(len(self.client.get("/api/releases").json()), 1)

    def test_wall_clock_jump_and_restart_do_not_free_a_playing_stand(self):
        wall_offset = [0]
        def start():
            client = TestClient(create_app(self.database, self.key_file,
                lambda: self.now + wall_offset[0], deadline_clock=lambda: self.now))
            self.addCleanup(client.close)
            return client
        self.client = start()
        self.target.poll(latency=0)
        self.peer.poll(latency=0)
        self.assertEqual(self.issue().status_code, 200)
        self.target.poll(latency=0)
        self.assertEqual(self.target.core.frame(self.target.local())[0], (0, 0, 0, 63))
        wall_offset[0] += 500 * SECOND
        self.peer.poll(latency=0)
        self.assertEqual(self.issue(PEER).status_code, 409)
        self.client = start()
        self.peer.poll(latency=0)
        self.assertEqual(self.issue(PEER).status_code, 409)
        self.now += 119 * SECOND
        self.peer.poll(latency=0)
        self.assertEqual(self.issue(PEER).status_code, 409)
        self.assertEqual(self.target.core.frame(self.target.local())[0], (0, 63, 0, 16))
        self.now += 16 * SECOND
        self.peer.poll(latency=0)
        self.assertEqual(self.issue(PEER).status_code, 200)

    def test_host_reboot_conservatively_reserves_an_unacknowledged_offer(self):
        epoch = ["host-one"]
        ticks = [100 * SECOND]
        read_text = Path.read_text
        def fake_read(path, *args, **kwargs):
            if str(path) == "/proc/sys/kernel/random/boot_id":
                return epoch[0]
            return read_text(path, *args, **kwargs)
        def start():
            client = TestClient(create_app(self.database, self.key_file))
            self.addCleanup(client.close)
            return client
        with patch("manager.app.now_us", lambda: self.now), \
             patch("manager.app.time.clock_gettime_ns", lambda _: ticks[0] * 1000), \
             patch.object(Path, "read_text", fake_read):
            self.client = start()
            self.target.poll(latency=0)
            self.peer.poll(latency=0)
            self.assertEqual(self.issue().status_code, 200)
            self.target.poll(latency=0)
            epoch[0], ticks[0] = "host-two", 0
            self.client = start()
            self.peer.poll(latency=0)
            self.assertEqual(self.issue(PEER).status_code, 409)
            self.now += 134 * SECOND
            ticks[0] += 134 * SECOND
            self.peer.poll(latency=0)
            self.assertEqual(self.issue(PEER).status_code, 409)
            self.now += SECOND
            ticks[0] += SECOND
            self.peer.poll(latency=0)
            self.assertEqual(self.issue(PEER).status_code, 200)

    def test_unsaved_snapshot_isolated_from_edits_and_releases(self):
        self.put_draft(self.places, [solid(RED)])
        self.assertEqual(self.issue().status_code, 200)
        self.assertEqual(self.status()["state"], "pending")
        self.put_draft(self.places, [solid("00ff0000")])
        self.assertNotIn("device_test", self.peer.poll().json())
        offer = self.target.poll().json()["device_test"]
        self.assertEqual(base64.b64decode(offer["pp01"])[12:22],
                         bytes([1, 2]) + bytes.fromhex(MAC) + bytes([255, 0]))
        start = self.target.local()
        self.assertEqual(self.target.core.frame(start), [(0, 0, 0, 63)] * 12)
        self.assertEqual(self.target.core.frame(start + 6 * SECOND)[0], (0, 63, 0, 16))
        self.assertEqual(self.target.core.frame(start + 12 * SECOND)[0], (0, 0, 0, 63))
        self.target.poll()
        self.assertEqual(self.status()["state"], "confirmed")
        self.assertEqual(self.draft()["places"], self.places)
        self.assertEqual(self.client.get("/api/releases").json(), [])
