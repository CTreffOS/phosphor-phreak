import ctypes as c
import unittest

from stand_harness import library
from test_stand_network import KEY, identity_record
from test_stand_trial_recovery import TrialRecord


class Profile(c.Structure):
    _fields_ = [("ssid", c.c_char * 33), ("password", c.c_char * 64), ("channel", c.c_uint8)]


class Fallback(c.Structure):
    _fields_ = [("seed", c.c_char * 65)] + [(name, c.c_bool) for name in (
        "missing", "complete", "verified", "trial", "pending", "valid", "unregistered", "selected"
    )]


Action = c.CFUNCTYPE(c.c_bool)
Read = c.CFUNCTYPE(c.c_bool, c.c_char_p, c.POINTER(Profile))
Save = c.CFUNCTYPE(c.c_bool, c.POINTER(Profile))
Write = c.CFUNCTYPE(c.c_bool, c.c_void_p)


class Boot(unittest.TestCase):
    def test_trial_is_consumed_once_then_the_confirmed_network_returns(self):
        boot = library().stand_boot_wifi
        boot.argtypes = [c.POINTER(Profile), Read, Action, c.POINTER(c.c_bool)]
        boot.restype = c.c_bool
        profiles = {b"wifi_ok": Profile(b"Home", b"password", 9),
                    b"wifi_trial": Profile(b"Travel", b"temporary")}

        @Read
        def read(name, out):
            if name not in profiles:
                return False
            out[0] = profiles[name]
            return True

        network, testing = Profile(), c.c_bool()
        consume = Action(lambda: profiles.pop(b"wifi_trial") is not None)
        self.assertFalse(boot(network, read, Action(lambda: False), testing))
        self.assertEqual(network.ssid, b"")
        self.assertTrue(boot(network, read, consume, testing))
        self.assertEqual((network.ssid, testing.value), (b"Travel", True))
        self.assertTrue(boot(network, read, consume, testing))
        self.assertEqual((network.ssid, network.channel, testing.value), (b"Home", 9, False))
        profiles[b"wifi_trial"] = Profile(b"Invalid", b"short")
        self.assertTrue(boot(network, read, consume, testing))
        self.assertEqual(network.ssid, b"Home")

    def test_usb_profile_must_be_saved_before_erasing_or_remembering_it(self):
        load = library().stand_import_wifi
        load.argtypes = [c.POINTER(Profile), c.c_char_p, c.c_size_t, c.c_void_p,
                         c.c_void_p, Save, Write, Write]
        load.restype = c.c_bool
        image = identity_record(1, KEY, (b"USB", b"password"))
        network = Profile(b"Home", b"password")
        events = []
        erase = Write(lambda _: events.append("erase") or False)
        saved = c.create_string_buffer(7)

        @Write
        def remember(tag):
            events.append("remember")
            c.memmove(saved, tag, 7)
            return True

        def boot(success):
            tag = c.create_string_buffer(saved.raw, 7)
            save = Save(lambda p: events.append(p.contents.ssid) or success)
            return load(network, image, len(image), tag, None, save, erase, remember)

        self.assertFalse(boot(False))
        self.assertEqual(network.ssid, b"Home")
        self.assertTrue(boot(True))
        self.assertEqual(network.ssid, b"USB")
        network.ssid = b"New"
        self.assertTrue(boot(True))
        self.assertEqual(network.ssid, b"New")
        self.assertEqual(events, [b"USB", b"USB", "erase", "remember"])

    def test_only_a_missing_trial_can_be_cleared_without_a_storage_fault(self):
        load = library().stand_boot_record
        load.argtypes = [c.POINTER(TrialRecord), c.c_char_p, c.c_bool, c.c_bool]
        load.restype = c.c_bool
        for missing, complete in [(True, False), (False, False), (False, True)]:
            record = TrialRecord(99, 3)
            self.assertEqual(load(record, bytes(6), missing, complete), missing)
            self.assertEqual(bytes(record), bytes(c.sizeof(record)))

    def test_fallback_registration_stops_at_each_failure_and_resumes_after_reset(self):
        recover = library().stand_boot_fallback
        recover.argtypes = [c.POINTER(Fallback), c.c_char_p] + [Action] * 4
        recover.restype = c.c_bool
        running = b"a" * 64
        steps = ["save", "select", "mark", "clear"]

        def run(slot, expected, fail=None):
            events = []
            actions = [Action(lambda name=name: events.append(name) or name != fail) for name in steps]
            result = recover(slot, running, *actions)
            self.assertEqual(events, expected)
            return result

        fresh = Fallback(missing=True, verified=True, unregistered=True, selected=True)
        for index, fail in enumerate(steps):
            self.assertFalse(run(fresh, steps[:index + 1], fail))
        self.assertTrue(run(fresh, steps))
        slot = Fallback(seed=running, complete=True, verified=True, pending=True)
        self.assertFalse(run(slot, ["mark"], "mark"))
        self.assertTrue(slot.pending)
        self.assertFalse(run(slot, ["mark", "clear"], "clear"))
        self.assertFalse(slot.pending)
        slot.valid = True
        self.assertTrue(run(slot, ["clear"]))
        slot.trial = True
        self.assertFalse(run(slot, []))
        slot.trial, slot.seed = False, b"b" * 64
        self.assertFalse(run(slot, []))

    def test_hotspot_requires_a_key_and_no_pending_firmware(self):
        allowed = library().stand_setup_allowed
        allowed.argtypes = [c.c_bool, c.c_bool]
        allowed.restype = c.c_bool
        for key in (False, True):
            for pending in (False, True):
                self.assertEqual(allowed(key, pending), key and not pending)
