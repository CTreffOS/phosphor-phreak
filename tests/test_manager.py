import hmac
import json
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "editor")]
from starlette.testclient import TestClient

from manager.app import create_app

FLEET_KEY = bytes(range(32))


def stand_key(mac):
    # The protocol's per-stand key: HMAC-SHA256(fleet key, MAC as 12 lowercase hex digits).
    return hmac.digest(FLEET_KEY, mac.encode("ascii"), "sha256")


class Stand:
    """A genuine stand: signs each poll with its own key and counts up."""

    def __init__(self, client, mac, number=None, boot_id="boot-1"):
        self.client = client
        self.mac = mac
        self.number = number
        self.boot_id = boot_id
        self.counter = 0

    def body(self, **fields):
        self.counter += 1
        body = {
            "mac": self.mac,
            "stand_number": self.number,
            "boot_id": self.boot_id,
            "counter": self.counter,
        }
        body.update(fields)
        return json.dumps(body).encode()

    def send(self, raw, key=None):
        signature = hmac.digest(key or stand_key(self.mac), raw, "sha256").hex()
        return self.client.post(
            "/stand/v1/poll", content=raw, headers={"X-Stand-Signature": signature}
        )

    def poll(self, **fields):
        response = self.send(self.body(**fields))
        if response.status_code == 200:
            self.number = response.json()["stand_number"]
        return response


class ManagerTest(unittest.TestCase):
    clock = None  # Manager time in Unix µs; None for the real clock

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.database = self.folder / "manager.sqlite3"
        self.key_file = self.folder / "fleet_key"
        self.key_file.write_text(FLEET_KEY.hex() + "\n")
        self.client = self.start()

    def start(self):
        client = TestClient(create_app(self.database, self.key_file, self.clock))
        self.addCleanup(client.close)
        return client

    def stand(self, mac, **kwargs):
        return Stand(self.client, mac, **kwargs)

    def stored(self, mac):
        with sqlite3.connect(self.database) as db:
            db.row_factory = sqlite3.Row
            return db.execute("SELECT * FROM stands WHERE mac = ?", (mac,)).fetchone()


class SignedPolls(ManagerTest):
    def test_a_signed_poll_gets_manager_time_its_number_and_identify(self):
        before = time.time_ns() // 1000
        response = self.stand("a0b1c2d3e4f5").poll()
        after = time.time_ns() // 1000

        self.assertEqual(response.status_code, 200)
        answer = response.json()
        self.assertLessEqual(before, answer["t2"])
        self.assertLessEqual(answer["t2"], answer["t3"])
        self.assertLessEqual(answer["t3"], after)
        self.assertEqual(answer["stand_number"], 1)
        self.assertEqual(answer["identify"], 0)

    def test_a_poll_signed_with_another_key_is_refused(self):
        stand = self.stand("a0b1c2d3e4f5")
        response = stand.send(stand.body(), key=stand_key("ffffffffffff"))

        self.assertEqual(response.status_code, 403)
        self.assertIsNone(self.stored("a0b1c2d3e4f5"))

    def test_a_signature_in_uppercase_hex_is_accepted(self):
        stand = self.stand("a0b1c2d3e4f5")
        raw = stand.body()
        signature = hmac.digest(stand_key(stand.mac), raw, "sha256").hex().upper()
        response = self.client.post(
            "/stand/v1/poll", content=raw, headers={"X-Stand-Signature": signature}
        )

        self.assertEqual(response.status_code, 200)

    def test_a_replayed_poll_is_refused(self):
        stand = self.stand("a0b1c2d3e4f5")
        raw = stand.body()
        self.assertEqual(stand.send(raw).status_code, 200)

        self.assertEqual(stand.send(raw).status_code, 403)

    def test_a_counter_at_or_below_the_highest_seen_is_refused(self):
        stand = self.stand("a0b1c2d3e4f5")
        self.assertEqual(stand.poll(counter=5).status_code, 200)

        self.assertEqual(stand.poll(counter=4).status_code, 403)
        self.assertEqual(stand.poll(counter=6).status_code, 200)

    def test_a_new_boot_id_starts_a_new_counter(self):
        stand = self.stand("a0b1c2d3e4f5")
        stand.poll()
        stand.poll()

        stand.boot_id, stand.counter = "boot-2", 0
        self.assertEqual(stand.poll().status_code, 200)

    def test_an_earlier_boot_cannot_be_replayed_after_a_reboot(self):
        stand = self.stand("a0b1c2d3e4f5")
        old = stand.body()
        stand.send(old)
        stand.boot_id, stand.counter = "boot-2", 0
        stand.poll()

        self.assertEqual(stand.send(old).status_code, 403)

    def test_an_unsigned_poll_is_refused(self):
        stand = self.stand("a0b1c2d3e4f5")
        response = self.client.post("/stand/v1/poll", content=stand.body())

        self.assertEqual(response.status_code, 403)

    def test_a_malformed_poll_is_rejected(self):
        stand = self.stand("a0b1c2d3e4f5")
        for case, raw in enumerate((
            b"not json",
            b"[]",
            json.dumps({"mac": "A0:B1:C2:D3:E4:F5", "boot_id": "b", "counter": 1}).encode(),
            stand.body(counter="1"),
            stand.body(boot_id=None),
            b"[" * 100000 + b"]" * 100000,
        )):
            with self.subTest(case=case):
                self.assertEqual(stand.send(raw).status_code, 400)

    def test_the_database_is_in_wal_mode(self):
        with sqlite3.connect(self.database) as db:
            (mode,) = db.execute("PRAGMA journal_mode").fetchone()
        self.assertEqual(mode, "wal")


class StandStatus(ManagerTest):
    def test_each_poll_saves_the_stands_status(self):
        stand = self.stand("a0b1c2d3e4f5")
        before = time.time_ns() // 1000
        stand.poll(firmware="0.5.0", build="9f3add0", stored_revision=12, playing=11)

        row = self.stored("a0b1c2d3e4f5")
        self.assertGreaterEqual(row["last_seen"], before)
        self.assertEqual(row["firmware"], "0.5.0")
        self.assertEqual(row["build"], "9f3add0")
        self.assertEqual(row["boot_id"], "boot-1")
        self.assertEqual(row["stored_revision"], 12)
        self.assertEqual(row["playing_revision"], 11)

    def test_a_stand_playing_the_offline_animation_has_no_playing_revision(self):
        stand = self.stand("a0b1c2d3e4f5")
        stand.poll(stored_revision=12, playing=12)
        stand.poll(stored_revision=None, playing=None)

        row = self.stored("a0b1c2d3e4f5")
        self.assertIsNone(row["stored_revision"])
        self.assertIsNone(row["playing_revision"])

    def listed(self, mac):
        (stand,) = [s for s in self.client.get("/api/stands").json()["stands"] if s["mac"] == mac]
        return stand

    def test_the_latest_full_poll_is_kept(self):
        stand = self.stand("a0b1c2d3e4f5")
        stand.poll(rssi=-70, free_heap=90000)
        stand.poll(rssi=-61, clock={"offset": 1200, "ppm": 3.5, "rtt": 40000})

        latest = self.listed("a0b1c2d3e4f5")
        self.assertEqual(latest["rssi"], -61)
        self.assertEqual(latest["clock"], {"offset": 1200, "ppm": 3.5, "rtt": 40000})
        self.assertIsNone(latest["free_heap"])

    def test_a_revision_too_large_to_store_is_not_saved(self):
        response = self.stand("a0b1c2d3e4f5").poll(stored_revision=2**64, playing=2**63)

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.stored("a0b1c2d3e4f5")["stored_revision"])

    def test_unknown_fields_are_ignored(self):
        response = self.stand("a0b1c2d3e4f5").poll(firmware="0.5.0", stage_3={"x": 1})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.stored("a0b1c2d3e4f5")["firmware"], "0.5.0")

    def test_a_refused_poll_changes_no_status(self):
        stand = self.stand("a0b1c2d3e4f5")
        stand.poll(firmware="0.5.0", rssi=-61)
        stand.send(stand.body(firmware="6.6.6", rssi=-99), key=stand_key("ffffffffffff"))

        self.assertEqual(self.stored("a0b1c2d3e4f5")["firmware"], "0.5.0")
        self.assertEqual(self.listed("a0b1c2d3e4f5")["rssi"], -61)


class StandNumbers(ManagerTest):
    def test_an_unknown_stand_reporting_a_free_number_keeps_it(self):
        answer = self.stand("a0b1c2d3e4f5", number=7).poll().json()

        self.assertEqual(answer["stand_number"], 7)
        self.assertFalse(self.stored("a0b1c2d3e4f5")["renumbered"])

    def test_an_unknown_stand_reporting_a_taken_number_gets_the_lowest_free_one(self):
        self.stand("000000000001", number=1).poll()
        self.stand("000000000003", number=3).poll()

        answer = self.stand("a0b1c2d3e4f5", number=3).poll().json()

        self.assertEqual(answer["stand_number"], 2)
        self.assertTrue(self.stored("a0b1c2d3e4f5")["renumbered"])

    def test_an_unknown_stand_reporting_no_number_gets_the_lowest_free_one(self):
        self.stand("000000000001", number=1).poll()

        answer = self.stand("a0b1c2d3e4f5").poll().json()

        self.assertEqual(answer["stand_number"], 2)
        self.assertTrue(self.stored("a0b1c2d3e4f5")["renumbered"])

    def test_a_reported_number_too_large_to_display_is_not_adopted(self):
        answer = self.stand("a0b1c2d3e4f5", number=64).poll().json()

        self.assertEqual(answer["stand_number"], 1)
        self.assertTrue(self.stored("a0b1c2d3e4f5")["renumbered"])

    def test_the_highest_displayable_number_is_adopted(self):
        self.assertEqual(self.stand("a0b1c2d3e4f5", number=63).poll().json()["stand_number"], 63)

    def test_a_known_stand_gets_the_managers_number(self):
        stand = self.stand("a0b1c2d3e4f5", number=4)
        stand.poll()
        stand.number = 9

        self.assertEqual(stand.poll().json()["stand_number"], 4)

    def test_numbers_survive_a_manager_restart(self):
        self.stand("a0b1c2d3e4f5", number=4).poll()
        restarted = Stand(self.start(), "a0b1c2d3e4f5", number=None)

        self.assertEqual(restarted.poll().json()["stand_number"], 4)


if __name__ == "__main__":
    unittest.main()
