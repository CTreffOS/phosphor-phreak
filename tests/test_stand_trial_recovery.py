"""The native trial decisions used at reset and selector-write failure."""

import ctypes as c
import unittest

from stand_harness import library
from test_stand_firmware import Trial
from test_stand_playback import Crystal, MAC, SECOND, START, solid


class TrialRecord(c.Structure):
    _fields_ = [("version", c.c_uint32), ("phase", c.c_uint32),
                ("trial", Trial), ("previous_hash", c.c_char * 65)]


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
        for phase in (1, 2, 3, 6):
            with self.subTest(phase=phase):
                self.assertEqual(self.recover(phase, True, True, False, False, True, False, True), 5)
                self.assertEqual(self.recover(phase, False, True, False, False, True, False, True), phase)
                self.assertEqual(self.recover(phase, True, True, False, False, False, False, True), phase)
                self.assertEqual(self.recover(phase, True, True, False, False, True, False, False), phase)

    def test_selected_new_slot_becomes_proof_and_marked_slot_becomes_confirmed(self):
        self.assertEqual(self.recover(1, True, False, True, True, False, True, True), 2)
        self.assertEqual(self.recover(1, True, False, True, True, False, False, True), 1)
        self.assertEqual(self.recover(3, True, False, True, False, True, False, True), 4)
        self.assertEqual(self.recover(5, True, False, True, True, False, True, True), 5)
        self.assertEqual(self.recover(5, True, True, False, False, False, False, True), 5)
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

    def test_confirmed_recovery_retries_failed_persistence_without_reboot(self):
        mac = (c.c_uint8 * 6).from_buffer_copy(bytes.fromhex("a0b1c2d3e4f5"))
        trial = Trial(7, 42, mac, b"old-boot", b"trial-boot", b"a" * 64)
        record = TrialRecord(1, 3, trial, b"b" * 64)
        save_type = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.POINTER(TrialRecord))
        writes = []
        @save_type
        def save(_, candidate):
            writes.append(candidate.contents.phase)
            return len(writes) > 1
        reconcile = self.lib.stand_trial_reconcile
        reconcile.argtypes = [c.POINTER(TrialRecord), c.c_bool, c.c_char_p, c.c_bool,
                              c.c_bool, c.c_bool, c.c_char_p, save_type, c.c_void_p]
        reconcile.restype = c.c_bool
        args = (c.byref(record), True, b"a" * 64, False, True, False, b"trial-boot", save, None)
        self.assertFalse(reconcile(*args))
        self.assertEqual(record.phase, 3)  # no unpersisted outcome may be reported
        self.assertTrue(reconcile(*args))
        self.assertEqual(record.phase, 4)
        self.assertEqual(writes, [4, 4])

    def test_interrupted_rollback_retries_only_with_verified_previous_slot(self):
        action = self.lib.stand_trial_rollback_needed
        action.argtypes = [c.POINTER(TrialRecord), c.c_bool, c.c_char_p, c.c_bool, c.c_bool]
        action.restype = c.c_bool
        trial = Trial(7, 42, (c.c_uint8 * 6)(), b"old", b"new", b"a" * 64)
        record = TrialRecord(1, 5, trial, b"b" * 64)
        self.assertTrue(action(c.byref(record), True, b"a" * 64, True, True))
        self.assertFalse(action(c.byref(record), True, b"a" * 64, False, True))
        self.assertFalse(action(c.byref(record), True, b"a" * 64, True, False))
        self.assertFalse(action(c.byref(record), True, b"b" * 64, True, True))
        report = self.lib.stand_trial_rollback_reportable
        report.argtypes = [c.POINTER(TrialRecord), c.c_bool, c.c_char_p, c.c_bool, c.c_bool, c.c_char_p]
        report.restype = c.c_bool
        self.assertFalse(report(c.byref(record), True, b"a" * 64, False, True, b"new"))
        self.assertFalse(report(c.byref(record), True, b"b" * 64, False, False, b"new"))
        self.assertTrue(report(c.byref(record), True, b"b" * 64, False, True, b"new"))

    def test_timeout_persists_rollback_but_never_delays_safety_on_storage_failure(self):
        trial = Trial(7, 42, (c.c_uint8 * 6)(), b"old", b"new", b"a" * 64)
        record = TrialRecord(1, 2, trial, b"b" * 64)
        save_type = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.POINTER(TrialRecord))
        writes = []
        @save_type
        def save(_, candidate):
            writes.append(candidate.contents.phase)
            return len(writes) > 1
        timeout = self.lib.stand_trial_timeout
        timeout.argtypes = [c.POINTER(TrialRecord), c.c_bool, c.c_int64, save_type, c.c_void_p]
        timeout.restype = c.c_bool
        self.assertFalse(timeout(c.byref(record), True, 119_999_999, save, None))
        self.assertTrue(timeout(c.byref(record), True, 120_000_000, save, None))
        self.assertEqual(record.phase, 2)
        self.assertTrue(timeout(c.byref(record), True, 120_000_001, save, None))
        self.assertEqual(record.phase, 5)
        self.assertEqual(writes, [5, 5])

    def test_confirmation_retries_failed_writes_without_premature_outcome(self):
        crystal = Crystal(ppm=0)
        crystal.poll(SECOND)
        stand = crystal.stand
        local = crystal.local(2 * SECOND)
        self.assertTrue(stand.release(solid("ff000040", 1), START, local))
        mac = (c.c_uint8 * 6).from_buffer_copy(bytes.fromhex(MAC))
        trial = Trial(7, 1, mac, b"old", b"new", b"a" * 64)
        record = TrialRecord(1, 2, trial, b"b" * 64)
        save_type = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.POINTER(TrialRecord))
        fail = [True]
        @save_type
        def save(_, candidate):
            return not fail[0]
        begin = self.lib.stand_trial_begin_confirmation
        begin.argtypes = [c.POINTER(TrialRecord), c.c_void_p, c.POINTER(Trial), c.c_bool,
                          c.c_bool, c.c_int64, save_type, c.c_void_p]
        begin.restype = c.c_bool
        args = (c.byref(record), stand.state, c.byref(trial), True, True, local + SECOND, save, None)
        self.assertFalse(begin(*args))
        self.assertEqual(record.phase, 2)
        fail[0] = False
        self.assertTrue(begin(*args))
        self.assertEqual(record.phase, 6)
        finish = self.lib.stand_trial_finish_confirmation
        finish.argtypes = [c.POINTER(TrialRecord), c.c_bool, c.c_int64, save_type, c.c_void_p]
        finish.restype = c.c_int
        fail[0] = True
        self.assertEqual(finish(c.byref(record), True, local + SECOND, save, None), 1)
        self.assertEqual(record.phase, 6)
        fail[0] = False
        self.assertEqual(finish(c.byref(record), True, local + SECOND, save, None), 1)
        self.assertEqual(record.phase, 4)
        record.phase = 6
        fail[0] = True
        self.assertEqual(finish(c.byref(record), True, 120 * SECOND, save, None), 2)
        self.assertEqual(record.phase, 6)  # rollback is required even if its record could not be saved

    def test_reset_after_marking_valid_without_saved_outcome_rolls_back(self):
        trial = Trial(7, 42, (c.c_uint8 * 6)(), b"old", b"trial-boot", b"a" * 64)
        save_type = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.POINTER(TrialRecord))
        @save_type
        def save(_, candidate):
            return True
        reconcile = self.lib.stand_trial_reconcile
        reconcile.argtypes = [c.POINTER(TrialRecord), c.c_bool, c.c_char_p, c.c_bool,
                              c.c_bool, c.c_bool, c.c_char_p, save_type, c.c_void_p]
        reconcile.restype = c.c_bool
        for boot, expected in ((b"trial-boot", 4), (b"reset-boot", 5)):
            record = TrialRecord(1, 6, trial, b"b" * 64)
            self.assertTrue(reconcile(c.byref(record), True, b"a" * 64, False, True,
                                      True, boot, save, None))
            self.assertEqual(record.phase, expected)

    def test_prepared_selector_retry_is_safe_and_can_make_progress(self):
        retry = self.lib.stand_trial_retry_prepared
        retry.argtypes = [c.POINTER(TrialRecord), c.c_char_p, c.c_bool, c.c_bool,
                          c.c_bool, c.c_bool, c.c_bool]
        retry.restype = c.c_int
        trial = Trial(7, 42, (c.c_uint8 * 6)(), b"old", b"", b"a" * 64)
        record = TrialRecord(1, 1, trial, b"b" * 64)
        self.assertEqual(retry(c.byref(record), b"old", False, True, True, False, False), 1)
        self.assertEqual(retry(c.byref(record), b"old", False, True, False, True, True), 0)
        self.assertEqual(retry(c.byref(record), b"old", True, True, False, True, True), 2)
        self.assertEqual(retry(c.byref(record), b"old", True, True, False, True, False), 0)
        self.assertEqual(retry(c.byref(record), b"old", True, True, False, False, True), 0)
        self.assertEqual(retry(c.byref(record), b"another-boot", True, True, True, False, True), 0)

    def test_prepare_persists_identity_before_selector_can_be_written(self):
        trial = Trial(7, 42, (c.c_uint8 * 6)(), b"old", b"", b"a" * 64)
        record = TrialRecord()
        save_type = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.POINTER(TrialRecord))
        persisted = []
        @save_type
        def save(_, candidate):
            persisted.append((candidate.contents.phase, candidate.contents.trial.id))
            return True
        prepare = self.lib.stand_trial_prepare
        prepare.argtypes = [c.POINTER(TrialRecord), c.POINTER(Trial), c.c_char_p,
                            c.c_bool, save_type, c.c_void_p]
        prepare.restype = c.c_int
        self.assertEqual(prepare(c.byref(record), c.byref(trial), b"b" * 64, False, save, None), 0)
        self.assertEqual(persisted, [])
        self.assertEqual(prepare(c.byref(record), c.byref(trial), b"b" * 64, True, save, None), 2)
        self.assertEqual(persisted, [(1, 7)])
        self.assertEqual(record.previous_hash, b"b" * 64)

    def test_usb_bootstrap_clears_only_trial_state_after_verified_usb_install(self):
        run = self.lib.stand_usb_trial_bootstrap
        callback = c.CFUNCTYPE(c.c_bool, c.c_void_p)
        erase_type = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.c_char_p)
        run.argtypes = [c.c_char_p, c.c_size_t, c.c_bool, c.c_char_p, c.c_bool, c.c_bool,
                        erase_type, callback, callback, c.c_void_p]
        run.restype = c.c_int
        data = {"fw_trial": "trial", "ota_seed": "seed", "identity": "key",
                "network": "wifi", "release": "show"}
        marker = b"PPR3" + b"a" * 64
        consumed = []
        @erase_type
        def erase(_, key):
            data.pop(key.decode(), None)
            return True
        @callback
        def commit(_):
            return True
        @callback
        def consume(_):
            consumed.append(True)
            return True
        def invoke(verified=True, digest=b"a" * 64, empty=True, ota0=True):
            return run(marker, len(marker), verified, digest, empty, ota0, erase, commit, consume, None)
        for kwargs in ({"verified": False}, {"digest": b"b" * 64}, {"empty": False}, {"ota0": False}):
            self.assertEqual(invoke(**kwargs), 1)
            self.assertEqual(data["fw_trial"], "trial")
            self.assertEqual(consumed, [])
        self.assertEqual(invoke(), 2)
        self.assertEqual(data, {"identity": "key", "network": "wifi", "release": "show"})
        self.assertEqual(consumed, [True])

    def test_usb_bootstrap_retries_failed_nvs_or_marker_writes(self):
        run = self.lib.stand_usb_trial_bootstrap
        callback = c.CFUNCTYPE(c.c_bool, c.c_void_p)
        erase_type = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.c_char_p)
        run.argtypes = [c.c_char_p, c.c_size_t, c.c_bool, c.c_char_p, c.c_bool, c.c_bool,
                        erase_type, callback, callback, c.c_void_p]
        run.restype = c.c_int
        events = []
        failures = {"erase": True, "consume": True}
        @erase_type
        def erase(_, key):
            events.append("erase:" + key.decode())
            return not failures["erase"]
        @callback
        def commit(_):
            events.append("commit")
            return True
        @callback
        def consume(_):
            events.append("consume")
            return not failures["consume"]
        args = (b"PPR3" + b"a" * 64, 68, True, b"a" * 64, True, True, erase, commit, consume, None)
        self.assertEqual(run(*args), 1)
        self.assertEqual(events, ["erase:fw_trial"])
        failures["erase"] = False
        self.assertEqual(run(*args), 1)
        failures["consume"] = False
        self.assertEqual(run(*args), 2)
        self.assertEqual(events, ["erase:fw_trial", "erase:fw_trial", "erase:ota_seed", "commit", "consume",
                                  "erase:fw_trial", "erase:ota_seed", "commit", "consume"])

    def test_usb_bootstrap_requires_all_erased_selector_bytes(self):
        erased = self.lib.stand_usb_erased
        erased.argtypes = [c.c_char_p, c.c_size_t]
        erased.restype = c.c_bool
        self.assertTrue(erased(b"\xff" * 256, 256))
        self.assertFalse(erased(b"\xff" * 128 + b"\x00" + b"\xff" * 127, 256))
        self.assertFalse(erased(b"", 0))
