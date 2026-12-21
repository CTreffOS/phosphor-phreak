import base64
import ctypes as c
import hashlib
import hmac
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_manager import stand_key
from test_manager_releases import OPERATOR, OperatorTest, place
from test_stand_firmware import Trial

from stand_harness import PollStatus, Reply, Stand

SECOND = 1_000_000
MAC = "a0b1c2d3e4f5"
# Manager time = local time + OFFSET for this stand.
OFFSET = 1_800_000_000 * SECOND - 40 * SECOND
RED = "ff000040"


class Flash:
    def __init__(self):
        self.records = {}
        self.numbers = []
        self.level = 25
        self.fail = None
        self.writes = []
        self.saved = True

    def write(self, key, data, size):
        self.writes.append(key)
        if self.fail == key:
            return False
        self.records[key] = c.string_at(data, size)
        return True

    def save_number(self, number):
        if self.fail == b"number":
            return False
        self.numbers.append(number)
        return True

    def save_level(self, level):
        if not self.commit():
            return False
        self.level = level
        return True

    def commit(self):
        return self.fail != b"commit"


class Shell:
    """What node.c does with one stand: build, sign and send polls, forward answers."""

    def __init__(self, test, mac=MAC, key=None, number=0):
        self.test = test
        self.mac = mac
        self.key = key or stand_key(mac)
        self.core = Stand(mac)
        self.core.boot_identity(number, True, 0, self.local())
        self.core.network(Stand.NETWORK_TEST)
        self.core.addresses(True, False, Stand.DNS_DHCP)
        self.counter = 0
        self.boot = "5f0c2a9e81d34b77"
        self.new_connection = True
        self.flash = Flash()
        self.core.restore(self.flash.records)

    def local(self):
        return self.test.now - OFFSET

    def offline_boot(self):
        core = Stand(self.mac)
        core.level(self.flash.level)
        core.boot_identity(0, True, self.flash.numbers[-1] if self.flash.numbers else 0, 0)
        core.restore(self.flash.records)
        return core

    def body(self, **status):
        self.counter += 1
        fields = dict(firmware="0.9.0", build="1a2b3c4d5e6f", boot_id=self.boot,
                      counter=self.counter, rssi=-61, bssid=bytes.fromhex("0a1b2c3d4e5f"),
                      channel=6, free_heap=123456) | status
        return self.core.poll_body(self.local(), PollStatus.of(**fields))

    def poll(self, latency=10_000, **status):
        """One poll taking `latency` µs each way; returns the HTTP response."""
        raw = self.body(**status)
        t1 = self.local()
        self.test.now += latency
        signature = hmac.digest(self.key, raw, "sha256").hex()
        response = self.test.client.post(
            "/stand/v1/poll", content=raw, headers={"X-Stand-Signature": signature}
        )
        self.test.now += latency
        t4 = self.local()
        if response.status_code == 200:
            self.answer(response.json(), t1, t4)
        else:
            self.core.poll_failed(response.status_code == 403)
        return response

    def answer(self, reply, t1, t4):
        number = reply.get("stand_number", -1)
        answer = Reply(t1=t1, t4=t4, t2=reply.get("t2", -1), t3=reply.get("t3", -1),
                       new_connection=self.new_connection, number=0 if number is None else number,
                       identify=reply.get("identify", -1), level=reply.get("level", -1),
                       boot=self.boot.encode())
        self.new_connection = False
        release = reply.get("release")
        if release:
            pp01 = base64.b64decode(release["pp01"])
            if hashlib.sha256(pp01).hexdigest() == release["sha256"]:
                answer.image, answer.size, answer.start = pp01, len(pp01), release["start_time"]
        if test := reply.get("device_test"):
            answer.test_boot, answer.test_id = test["boot_id"].encode(), test["id"]
            if "pp01" in test:
                pp01 = base64.b64decode(test["pp01"])
                answer.test, answer.test_size, answer.test_ttl = pp01, len(pp01), test.get("ttl", 0)
        return self.core.answer(answer, self.flash)


class UpdateStatus(c.Structure):
    _fields_ = [
        ("firmware_sha256", c.c_char_p),
        ("download_state", c.c_char_p),
        ("download_error", c.c_char_p),
        ("download_id", c.c_uint32),
        ("download_offset", c.c_uint32),
        ("fallback", c.c_bool),
    ]


class PollEncoding(unittest.TestCase):
    def test_signed_bytes_and_room_for_the_terminator(self):
        stand = Stand(MAC)
        status = PollStatus.of('é\n"', "build", "boot", 3, -64, bytes(range(6)), 11, 42)
        expected = (
            b'{"mac":"a0b1c2d3e4f5","stand_number":null,"level":25,'
            b'"firmware":"\xc3\xa9\\u000a\\"","build":"build","boot_id":"boot",'
            b'"test_seen":0,"test_remaining":0,"identify_seen":0,"display":"offline",'
            b'"counter":3,"uptime":1,"stored_revision":null,"playing":null,"rssi":-64,'
            b'"bssid":"00:01:02:03:04:05","channel":11,"free_heap":42,"clock":null,'
            b'"t1":1234567,"network":null,"ipv4":false,"ipv6_global":false,"dns_source":null}'
        )
        for cap in range(len(expected) + 1):
            self.assertIsNone(stand.poll_body(1234567, status, cap))
        self.assertEqual(stand.poll_body(1234567, status, len(expected) + 1), expected)

    def test_unterminated_address_invalidates_the_poll(self):
        stand = Stand(MAC)
        stand.addresses(True, False, Stand.DNS_DHCP)
        status = PollStatus.of("1", "build", "boot", 1, 0, bytes(6), 0, 0, "x" * 16)
        self.assertIsNone(stand.poll_body(0, status))

    def test_update_and_trial_fields_extend_the_same_signed_body(self):
        append = Stand(MAC).lib.stand_poll_update
        append.argtypes = [c.c_char_p, c.c_size_t, c.c_size_t, c.POINTER(UpdateStatus),
                           c.POINTER(Trial), c.c_char_p]
        append.restype = c.c_size_t
        update = UpdateStatus(b"a" * 64, b"verified", b"", 7, 8192, True)
        trial = Trial(7, 2**40, (c.c_uint8 * 6)(), b"old", b"new", b"b" * 64)
        base = b'{"counter":1}'
        fields = (
            b',"updater":4,"restore_rescue":1,"firmware_sha256":"' + b"a" * 64 +
            b'","fallback":true,"download_id":7,"download_offset":8192,'
            b'"download_state":"verified","download_error":""'
        )
        proof = (
            b',"trial_id":7,"trial_previous_boot":"old","trial_boot":"new","trial_sha256":"' +
            b"b" * 64 + b'","trial_revision":1099511627776,"trial_state":"proof"'
        )
        for record, extra in ((None, b""), (trial, proof)):
            expected = base[:-1] + fields + extra + b"}"
            for room in (0, 1):
                cap = len(expected) + room
                buf = c.create_string_buffer(base, cap + 1)
                buf[cap] = b"!"
                n = append(buf, cap, len(base), update, record, b"proof")
                self.assertEqual(n, len(expected) if room else 0)
                self.assertEqual(buf[cap], b"!")
                if room:
                    self.assertEqual(buf.raw[:n + 1], expected + b"\0")
        trial.boot = b"x" * 17
        buf = c.create_string_buffer(base, 1024)
        self.assertEqual(append(buf, len(buf), len(base), update, trial, b"proof"), 0)


class PollBody(OperatorTest):
    def test_the_manager_accepts_a_body_built_by_the_core_and_keeps_its_status(self):
        shell = Shell(self)

        response = shell.poll()

        self.assertEqual(response.status_code, 200)
        (stand,) = self.client.get("/api/stands").json()["stands"]
        self.assertEqual(stand["mac"], MAC)
        self.assertEqual(stand["firmware"], "0.9.0")
        self.assertEqual(stand["build"], "1a2b3c4d5e6f")
        self.assertEqual(stand["boot_id"], "5f0c2a9e81d34b77")
        self.assertEqual(stand["network"], "test")
        self.assertIs(stand["ipv4"], True)
        self.assertIs(stand["ipv6_global"], False)
        self.assertEqual(stand["rssi"], -61)
        self.assertEqual(stand["free_heap"], 123456)
        self.assertIsNone(stand["ipv4_address"])
        self.assertIsNone(stand["ipv6_address"])

    def test_details_show_the_latest_addresses_from_the_stand(self):
        shell = Shell(self)
        shell.core.addresses(True, True, Stand.DNS_DHCP)

        response = shell.poll(ipv4_address="192.0.2.42",
                              ipv6_address="2001:0db8:0000:0000:0000:0000:0000:002a")
        self.assertEqual(response.status_code, 200)
        (stand,) = self.client.get("/api/stands").json()["stands"]
        self.assertEqual(stand["ipv4_address"], "192.0.2.42")
        self.assertEqual(stand["ipv6_address"], "2001:db8::2a")

        # A later report may lack an address or contain a malformed one.
        shell.core.addresses(True, False, Stand.DNS_DHCP)
        response = shell.poll(ipv4_address="invalid", ipv6_address="2001:db8::2a")
        self.assertEqual(response.status_code, 200)
        (stand,) = self.client.get("/api/stands").json()["stands"]
        self.assertIsNone(stand["ipv4_address"])
        self.assertIsNone(stand["ipv6_address"])

    def test_a_fresh_stand_reports_no_number_clock_or_release(self):
        body = json.loads(Shell(self).body())

        self.assertEqual(body["mac"], MAC)
        self.assertIsNone(body["stand_number"])
        self.assertIsNone(body["clock"])
        self.assertIsNone(body["stored_revision"])
        self.assertIsNone(body["playing"])
        self.assertEqual(body["t1"], self.now - OFFSET)
        self.assertEqual(body["uptime"], (self.now - OFFSET) // SECOND)
        self.assertEqual(body["bssid"], "0a:1b:2c:3d:4e:5f")
        self.assertEqual(body["channel"], 6)
        self.assertEqual(body["dns_source"], "dhcp")

    def test_a_stand_that_is_not_associated_reports_no_signal(self):
        shell = Shell(self)
        shell.core.network(Stand.NETWORK_NONE)

        body = json.loads(shell.body(channel=0))

        self.assertIsNone(body["rssi"])
        self.assertIsNone(body["bssid"])
        self.assertIsNone(body["channel"])
        self.assertIsNone(body["network"])
        self.assertIsNone(body["dns_source"])

    def test_after_an_answer_the_body_reports_the_number_and_clock(self):
        shell = Shell(self)
        shell.poll(latency=10_000)
        shell.poll(latency=12_000)  # the first poll's new connection says nothing about time

        body = json.loads(shell.body())

        self.assertEqual(body["stand_number"], 1)
        self.assertEqual(body["clock"]["offset"], OFFSET)
        self.assertEqual(body["clock"]["rtt"], 24_000)
        self.assertEqual(body["clock"]["ppm"], 0)

    def test_strings_from_the_shell_are_escaped(self):
        body = json.loads(Shell(self).body(firmware='0.9 "test"\\x\n'))

        self.assertEqual(body["firmware"], '0.9 "test"\\x\n')

    def test_a_body_that_does_not_fit_is_not_built(self):
        shell = Shell(self)
        size = len(shell.body())

        self.assertIsNone(shell.core.poll_body(shell.local(), PollStatus.of(
            "0.9.0", "1a2b3c4d5e6f", "5f0c2a9e81d34b77", 2, -61, bytes(6), 6, 123456),
            capacity=size))


def solid(rgbw):
    return {"effect": "Solid", "seconds": 6, "direction": "Left to right",
            "width": 50, "base": rgbw, "accent": "00000000"}


class FleetBrightness(OperatorTest):
    def fleet(self):
        return self.client.get("/api/stands").json()

    def save(self, level):
        return self.client.post("/api/stands/brightness", json={"brightness": level},
                                headers=OPERATOR)

    def adjust(self, level, mac=MAC):
        return self.client.post(f"/api/stands/{mac}/adjustment", json={"adjustment": level},
                                headers=OPERATOR)

    def test_only_operators_can_adjust_known_hardware(self):
        self.assertEqual(self.adjust(80).status_code, 404)
        self.polled(1, MAC)
        url = f"/api/stands/{MAC}/adjustment"
        self.assertEqual(self.client.post(url, json={"adjustment": 80}).status_code, 403)
        self.assertEqual(self.client.post(url, content="{}", headers=OPERATOR).status_code, 415)
        for invalid in (-1, 101, False, None, "20", 20.5):
            self.assertEqual(self.adjust(invalid).status_code, 400)
        self.assertEqual(self.fleet()["stands"][0]["adjustment"], 100)
        self.assertEqual(self.adjust(82).status_code, 200)
        self.client = self.start()
        stand = self.fleet()["stands"][0]
        self.assertEqual(stand["adjustment"], 82)
        self.assertEqual(stand["effective_brightness"], 21)  # round 20.5 to whole percent
        self.assertEqual(self.adjust(100).status_code, 200)

    def test_adjustment_follows_hardware_through_release_and_offline_boot(self):
        a, b = Shell(self), Shell(self, mac="a0b1c2d3e4f6")
        for shell in (a, b):
            shell.poll()
            shell.poll()

        def levels():
            return {s["mac"]: (s["effective_brightness"], s["brightness_status"])
                    for s in self.fleet()["stands"]}

        self.put_draft([place(1, stand=1), place(2, stand=2)], cues=[solid("000000c8")])
        first = self.approve().json()
        self.adjust(80)
        self.assertEqual(a.poll().json()["level"], 20)
        b.poll()
        self.assertEqual(levels(), {a.mac: (20, "pending"), b.mac: (25, "confirmed")})
        self.now = first["start_time"] + SECOND
        self.assertEqual(a.core.frame(a.local()), [(0, 0, 0, 40)] * 12)
        self.assertEqual(b.core.frame(b.local()), [(0, 0, 0, 50)] * 12)
        a.poll()
        self.assertEqual(levels()[a.mac], (20, "confirmed"))

        self.save(50)
        self.assertEqual(levels(), {a.mac: (40, "pending"), b.mac: (50, "pending")})
        self.client = self.start()
        self.put_draft([place(1, stand=2), place(2, stand=1)], cues=[solid("c8645028")])
        second = self.approve().json()
        a.poll()
        b.poll()
        self.now = second["start_time"] + SECOND
        self.assertEqual(a.core.frame(a.local()), [(40, 80, 32, 16)] * 12)
        reboot = a.offline_boot()
        switch = 30 * SECOND + second["start_time"] - first["start_time"]
        self.assertEqual(reboot.frame(switch - SECOND), [(0, 0, 0, 80)] * 12)
        self.assertEqual(reboot.frame(switch + SECOND), [(40, 80, 32, 16)] * 12)
        self.assertEqual(b.core.frame(b.local()), [(50, 100, 40, 20)] * 12)
        self.adjust(0)
        a.poll()
        b.poll()
        self.assertEqual(a.core.frame(a.local()), [(0, 0, 0, 0)] * 12)
        self.assertEqual(levels(), {a.mac: (0, "pending"), b.mac: (50, "confirmed")})
        a.poll()
        self.assertEqual(levels()[a.mac], (0, "confirmed"))

    def test_zero_keeps_non_show_displays_at_their_own_levels(self):
        self.save(0)
        shell = Shell(self)
        shell.poll()
        self.assertEqual(json.loads(shell.body())["level"], 0)
        reference = Stand(MAC)
        reference.boot_identity(1, True, 0, shell.local())
        for core in (reference, shell.core):
            core.network(Stand.NETWORK_NONE)

        def same_display(seconds):
            at = shell.local() + seconds * SECOND
            expected = reference.frame(at)
            self.assertNotEqual(expected, [(0, 0, 0, 0)] * 12)
            self.assertEqual(shell.core.frame(at), expected)

        same_display(1)  # number
        same_display(20)  # offline animation and blinking status pixel
        for core in (reference, shell.core):
            core.identify(shell.local() + 21 * SECOND)
        same_display(21)
        for core in (reference, shell.core):
            core.hotspot()
        same_display(22)

    def test_missed_polls_and_offline_reboot_keep_level_and_show_position(self):
        a, b = Shell(self), Shell(self, mac="a0b1c2d3e4f6")
        for shell in (a, b):
            shell.poll()
            shell.poll()
        self.put_draft([place(1, stand=1), place(2, stand=2)],
                       cues=[solid("c8645028"), solid("000000c8")])
        approved = self.approve().json()
        history = self.client.get("/api/releases").json()
        a.poll()
        b.poll()
        self.now = approved["start_time"] + SECOND
        self.assertEqual(a.core.frame(a.local()), [(25, 50, 20, 10)] * 12)
        self.save(50)
        b.core.poll_failed(False)
        self.assertNotIn("release", a.poll().json())
        self.assertEqual(a.core.frame(a.local()), [(50, 100, 40, 20)] * 12)
        self.assertEqual(b.core.frame(b.local()), [(25, 50, 20, 10)] * 12)
        self.now += 6 * SECOND
        self.save(0)
        a.poll()
        self.assertEqual(a.core.frame(a.local()), [(0, 0, 0, 0)] * 12)
        self.assertEqual(a.offline_boot().frame(37 * SECOND), [(0, 0, 0, 0)] * 12)
        self.assertEqual(b.core.frame(b.local()), [(0, 0, 0, 50)] * 12)
        self.save(100)
        a.poll()
        self.assertEqual(a.core.frame(a.local()), [(0, 0, 0, 200)] * 12)
        self.assertEqual(self.client.get("/api/releases").json(), history)
        # Reboot without another Manager answer, using the shell's saved values.
        reboot = a.offline_boot()
        self.assertEqual(reboot.frame(37 * SECOND), [(0, 0, 0, 200)] * 12)

    def test_only_a_signed_level_report_confirms_brightness(self):
        old = self.polled(1)
        self.put_draft([place(1, stand=1)])
        self.approve()
        self.save(0)
        self.assertIn("release", old.poll().json())
        self.assertEqual(self.fleet()["stands"][0]["brightness_status"], "unsupported")
        for invalid in (False, None, "0"):
            old.poll(level=invalid)
            self.assertNotEqual(self.fleet()["stands"][0]["brightness_status"], "confirmed")
        shell = Shell(self)
        self.assertEqual(shell.poll().json()["level"], 0)

        def current():
            return next(s for s in self.fleet()["stands"] if s["mac"] == MAC)

        stand = current()
        self.assertEqual(stand["effective_brightness"], 0)
        self.assertEqual(stand["brightness_status"], "pending")
        shell.poll()
        self.assertEqual(current()["brightness_status"], "confirmed")
        self.save(100)
        self.assertEqual(current()["brightness_status"], "pending")

    def test_operator_setting_survives_restart_independently_of_the_show(self):
        old = self.polled(7, MAC)
        self.put_draft([place(1, stand=7)])
        self.assertEqual(self.approve().status_code, 200)
        draft = self.draft()
        history = self.client.get("/api/releases").json()
        self.assertEqual(self.fleet()["brightness"], 25)
        url = "/api/stands/brightness"
        self.assertEqual(self.client.post(url, json={"brightness": 5}).status_code, 403)
        self.assertEqual(self.client.post(url, content="{}", headers=OPERATOR).status_code, 415)
        for invalid in (-1, 101, False, None, "20", 20.5):
            self.assertEqual(self.save(invalid).status_code, 400)
        self.assertEqual(self.fleet()["brightness"], 25)
        self.assertEqual(self.save(0).status_code, 200)
        self.client = self.start()
        self.assertEqual(self.fleet()["brightness"], 0)
        self.assertEqual(self.draft(), draft)
        self.assertEqual(self.client.get("/api/releases").json(), history)
        self.assertEqual(self.stand(old.mac).poll().json()["stand_number"], 7)


class Releases(OperatorTest):
    def setUp(self):
        super().setUp()
        self.shell = Shell(self)
        self.client.post("/api/stands/brightness", json={"brightness": 100}, headers=OPERATOR)
        self.shell.poll()
        self.shell.poll()  # a time sample over the kept-alive connection

    def approve_red(self):
        self.put_draft([place(1, stand=1)], cues=[solid(RED)])
        response = self.approve()
        self.assertEqual(response.status_code, 200)
        return response.json()

    def frame_at(self, manager):
        return self.shell.core.frame(manager - OFFSET)

    def test_invalid_required_fields_prevent_all_changes(self):
        reply = dict(t2=self.now, t3=self.now, stand_number=7, identify=1, level=50)
        local = self.shell.local()
        for key, value in (("t2", -1), ("t3", 2**53), ("stand_number", 65536),
                           ("stand_number", 1.5), ("identify", 2**32), ("identify", -1)):
            with self.subTest(key=key, value=value):
                self.assertFalse(self.shell.answer(reply | {key: value}, local, local))
        self.assertEqual(self.shell.flash.level, 100)
        self.assertEqual(self.shell.flash.numbers, [1])
        self.assertTrue(self.shell.answer(reply | {"level": 1.5}, local, local))
        self.assertEqual(self.shell.flash.level, 100)
        self.assertEqual(self.shell.flash.numbers, [1, 7])

    def test_failed_level_commit_and_number_write_retry_on_the_next_answer(self):
        flash = self.shell.flash
        reply = dict(t2=self.now, t3=self.now, stand_number=7, identify=0, level=50)
        local = self.shell.local()
        flash.fail = b"commit"
        self.shell.answer(reply, local, local)
        self.assertFalse(flash.saved)
        self.assertEqual(json.loads(self.shell.body())["level"], 100)
        flash.fail = b"number"
        self.shell.answer(reply | {"stand_number": 8}, local, local)
        self.assertFalse(flash.saved)
        self.assertEqual(json.loads(self.shell.body())["level"], 50)
        flash.fail = None
        self.shell.answer(reply | {"stand_number": None}, local, local)
        self.assertTrue(flash.saved)
        self.assertEqual(self.shell.offline_boot().poll_fields(0).stand_number, 8)

    def test_retry_without_a_release_then_deduplicate_by_image_and_start(self):
        self.approve_red()
        flash = self.shell.flash
        flash.fail = b"newest"
        reply = self.shell.poll().json()
        self.assertFalse(flash.saved)
        self.assertFalse(flash.records)
        flash.fail = None
        self.assertNotIn("release", self.shell.poll().json())
        release = reply["release"]
        image = base64.b64decode(release["pp01"])
        start = release["start_time"]
        original = start.to_bytes(8, "little") + image
        self.assertEqual(flash.records, {b"newest": original})
        local = self.shell.local()
        flash.writes.clear()
        for at in (start, -1, 2**53):
            release["start_time"] = at
            self.shell.answer(reply, local, local)
        self.assertFalse(flash.writes)
        release["start_time"] = start + SECOND
        flash.fail = b"previous"
        self.shell.answer(reply, local, local)
        self.assertEqual(flash.records, {b"newest": original})
        flash.fail = None
        self.shell.answer(reply, local, local)
        self.assertEqual(flash.records[b"previous"], original)
        self.assertEqual(flash.records[b"newest"], (start + SECOND).to_bytes(8, "little") + image)

    def test_corrupt_newest_falls_back_to_legacy_image(self):
        approved = self.approve_red()
        reply = self.shell.poll().json()
        self.shell.flash.records = {
            b"newest": b"\0" * 8 + b"bad",
            b"released": base64.b64decode(reply["release"]["pp01"]),
        }
        reboot = self.shell.offline_boot()
        self.assertEqual(reboot.poll_fields(0).stored, approved["revision"])
        self.assertEqual(reboot.frame(37 * SECOND), [(0, 255, 0, 64)] * 12)

    def test_an_approved_release_plays_on_the_stand_from_its_start_time(self):
        approved = self.approve_red()
        self.shell.poll()

        offline = self.frame_at(approved["start_time"] - SECOND)
        playing = self.frame_at(approved["start_time"] + SECOND)

        self.assertNotEqual(offline, [(0, 0xFF, 0, 0x40)] * 12)
        self.assertEqual(playing, [(0, 0xFF, 0, 0x40)] * 12)

    def test_the_next_poll_reports_the_release_and_gets_no_copy(self):
        approved = self.approve_red()
        self.shell.poll()
        self.now = approved["start_time"] + SECOND

        body = json.loads(self.shell.body())
        response = self.shell.poll()

        self.assertEqual(body["stored_revision"], approved["revision"])
        self.assertEqual(body["playing"], approved["revision"])
        self.assertNotIn("release", response.json())
        (stand,) = self.client.get("/api/stands").json()["stands"]
        self.assertEqual(stand["plays"], {"release": approved["revision"]})

    def test_a_stand_renumbered_by_the_manager_stores_its_new_number(self):
        other = Shell(self, mac="a0b1c2d3e4f6", number=1)  # 1 is taken

        other.poll()

        self.assertEqual(other.flash.numbers, [2])
        self.assertEqual(json.loads(other.body())["stand_number"], 2)


LOW, HIGH = 0, 2**32 - 1  # the extremes of the shell's random jitter


class PollTiming(OperatorTest):
    def waits(self, shell):
        return shell.core.poll_wait(LOW), shell.core.poll_wait(HIGH)

    def test_a_stand_polls_at_once_on_a_new_network(self):
        self.assertEqual(self.waits(Shell(self)), (0, 0))

    def test_after_an_answer_the_next_poll_is_due_in_5_s(self):
        shell = Shell(self)
        shell.poll()

        self.assertEqual(self.waits(shell), (5 * SECOND, 5 * SECOND))

    def test_while_unreachable_the_wait_doubles_from_5_s_to_60_s_with_jitter(self):
        shell = Shell(self)
        for limit in (5, 10, 20, 40, 60, 60, 60):
            shell.core.poll_failed(False)
            low, high = self.waits(shell)
            self.assertEqual(high, limit * SECOND)
            self.assertEqual(low, limit * SECOND * 3 // 4)

    def test_an_answer_ends_the_backoff(self):
        shell = Shell(self)
        for _ in range(4):
            shell.core.poll_failed(False)
        shell.poll()

        self.assertEqual(self.waits(shell), (5 * SECOND, 5 * SECOND))

    def test_a_refused_stand_shows_red_and_waits_60_s(self):
        shell = Shell(self, key=stand_key("ffffffffffff"))

        self.assertEqual(shell.poll().status_code, 403)

        low, high = self.waits(shell)
        self.assertEqual((low, high), (45 * SECOND, 60 * SECOND))
        status = shell.core.frame(shell.local() - shell.local() % 3_000_000 + 500_000)[11]
        self.assertEqual(status[1], 0xFF * 35 // 100)  # red, at 35 %

    def test_a_stand_without_a_key_polls_every_60_s(self):
        shell = Shell(self)
        shell.core.boot_identity(0, False, 0, shell.local())

        self.assertEqual(self.waits(shell), (45 * SECOND, 60 * SECOND))

    def test_a_new_network_ends_the_backoff(self):
        shell = Shell(self)
        for _ in range(4):
            shell.core.poll_failed(False)
        shell.core.network(Stand.NETWORK_40C3)

        self.assertEqual(self.waits(shell), (0, 0))


if __name__ == "__main__":
    unittest.main()
