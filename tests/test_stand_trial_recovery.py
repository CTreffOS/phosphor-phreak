"""The native trial decisions used at reset and selector-write failure."""

import ctypes as c
import unittest

from stand_harness import library
from test_stand_firmware import Trial


class TrialRecovery(unittest.TestCase):
    def setUp(self):
        self.lib = library()
        self.recover = self.lib.stand_trial_recover
        self.recover.argtypes = [c.c_uint32, c.c_bool, c.c_bool, c.c_bool,
                                 c.c_bool, c.c_bool, c.c_bool, c.c_bool]
        self.recover.restype = c.c_uint32

    def test_interrupted_trial_reports_only_verified_running_fallback(self):
        # PREPARED includes power loss before or after selecting the new slot;
        # PROOF and CONFIRMING include a reset during trial or confirmation.
        for phase in (1, 2, 3):
            with self.subTest(phase=phase):
                self.assertEqual(self.recover(phase, True, True, False, False, True, False, True), 5)
                self.assertEqual(self.recover(phase, False, True, False, False, True, False, True), phase)
                self.assertEqual(self.recover(phase, True, True, False, False, False, False, True), phase)
                self.assertEqual(self.recover(phase, True, True, False, False, True, False, False), phase)

    def test_selected_new_slot_becomes_proof_and_marked_slot_becomes_confirmed(self):
        self.assertEqual(self.recover(1, True, False, True, True, False, True, True), 2)
        self.assertEqual(self.recover(1, True, False, True, True, False, False, True), 1)
        self.assertEqual(self.recover(3, True, False, True, False, True, False, True), 4)
        self.assertEqual(self.recover(5, True, False, True, True, False, True, True), 1)
        self.assertEqual(self.recover(5, True, True, False, False, False, False, True), 1)
        self.assertEqual(self.recover(5, True, True, False, False, True, False, True), 5)

    def test_failed_selector_may_be_forgotten_only_if_old_slot_is_selected(self):
        after = self.lib.stand_trial_after_prepare
        after.argtypes = [c.c_bool, c.c_bool, c.c_bool, c.c_bool]
        after.restype = c.c_int
        # 0 retain, 1 erase the record, 2 restart.
        for saved, eligible, written in ((False, True, False), (True, False, False),
                                         (True, True, False)):
            self.assertEqual(after(saved, eligible, written, True), 1)
            self.assertEqual(after(saved, eligible, written, False), 0)
        self.assertEqual(after(True, True, True, False), 2)

    def test_returning_rollback_is_forgotten_only_after_matching_ack(self):
        match = self.lib.stand_trial_outcome_matches
        match.argtypes = [c.POINTER(Trial), c.POINTER(Trial), c.c_uint32, c.c_bool, c.c_char_p]
        match.restype = c.c_bool
        mac = (c.c_uint8 * 6).from_buffer_copy(bytes.fromhex("a0b1c2d3e4f5"))
        trial = Trial(7, 42, mac, b"old-boot", b"trial-boot", b"a" * 64)
        ack = Trial(7, 42, mac, b"old-boot", b"fallback-boot", b"a" * 64)
        self.assertTrue(match(c.byref(trial), c.byref(ack), 5, False, b"fallback-boot"))
        self.assertFalse(match(c.byref(trial), c.byref(ack), 5, True, b"fallback-boot"))
        self.assertFalse(match(c.byref(trial), c.byref(ack), 5, False, b"another-boot"))
        ack.id += 1
        self.assertFalse(match(c.byref(trial), c.byref(ack), 5, False, b"fallback-boot"))
