"""The native trial decisions used at reset and selector-write failure."""

import ctypes as c
import struct
import unittest
import zlib

from stand_harness import library
from test_stand_firmware import Trial
from test_stand_playback import Crystal, MAC, SECOND, START, solid


class TrialRecord(c.Structure):
    _fields_ = [("version", c.c_uint32), ("phase", c.c_uint32),
                ("trial", Trial), ("previous_hash", c.c_char * 65)]


SaveTrial = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.POINTER(TrialRecord))
USBAction = c.CFUNCTYPE(c.c_bool, c.c_void_p)
USBErase = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.c_char_p)
USBSaveReceipt = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.c_void_p, c.c_size_t)


class DownloadState(c.Structure):
    _fields_ = [("seen", c.c_uint32), ("size", c.c_uint32), ("offset", c.c_uint32),
                ("progress_at", c.c_int64), ("active", c.c_bool)]


class Message(c.Structure):
    _fields_ = [(name, c.c_double) for name in ("id", "revision", "size", "ttl")] + [
        (name, c.c_char_p) for name in ("sha256", "boot", "previous_boot", "url", "mac", "state")
    ] + [("withdrawal", c.c_bool)]


Now = c.CFUNCTYPE(c.c_int64)
Visible = c.CFUNCTYPE(c.c_bool, c.c_int64, c.c_uint64)
Check = c.CFUNCTYPE(c.c_bool)


class TrialOps(c.Structure):
    _fields_ = [("now", Now), ("visible", Visible), ("fallback", Check),
                ("select", USBAction), ("mark", Check), ("save", SaveTrial)]


class UpdateMessages(unittest.TestCase):
    def setUp(self):
        self.message = Message(7, 42, 8192, 5000, b"a" * 64, b"old", None,
                               b"/stand/v1/firmware/range", MAC.encode())
        self.mac = bytes.fromhex(MAC)
        self.offer = Trial()
        self.record = TrialRecord()
        self.decode = library().stand_switch_offer
        self.decode.argtypes = [c.POINTER(Message), c.c_char_p, c.c_int64, c.c_int64, c.POINTER(Trial)]
        self.decode.restype = c.c_int64
        self.assertEqual(self.decode(self.message, self.mac, 0, 1, self.offer), 5000)
        self.events = []
        self.local = 1
        self.ops = TrialOps(Now(lambda: self.local), Visible(lambda t, rev: rev == 42),
                            Check(lambda: True), USBAction(lambda slot: self.event("select")),
                            Check(lambda: self.event("mark")), SaveTrial(lambda _, r: self.event(r.contents.phase)))

    def event(self, event):
        self.events.append(event)
        return True

    def test_bad_offer_cannot_start_a_download(self):
        apply = library().stand_firmware_offer
        apply.argtypes = [c.POINTER(DownloadState), c.POINTER(Message), c.c_char_p, c.c_int64, c.c_bool, c.c_bool]
        for field, value in (("revision", 2**53), ("size", 8193), ("sha256", b"F" * 64),
                             ("url", b"/other"), ("boot", b"stale")):
            message = Message.from_buffer_copy(self.message)
            setattr(message, field, value)
            download = DownloadState()
            self.assertEqual(apply(download, message, b"old", 0, True, True), 2)
            self.assertEqual(apply(download, self.message, b"old", 1, True, True), 0)
        download = DownloadState()
        self.assertEqual(apply(download, self.message, b"old", 0, True, True), 1)
        self.assertTrue(download.active)
        self.message.withdrawal = True
        self.message.sha256 = None
        self.assertEqual(apply(download, self.message, b"old", 1, True, True), 0)
        self.assertFalse(download.active)

    def test_switch_rechecks_authorization_after_save_and_selection(self):
        switch = library().stand_switch_trial
        switch.argtypes = [c.POINTER(TrialRecord), c.POINTER(Trial), c.POINTER(Trial), c.c_char_p,
                           c.c_void_p, c.c_int64, c.c_int64, c.POINTER(TrialOps)]
        for times, result, events in (((1, 2, 3), 2, [1, "select"]), ((1, 5000), 1, [1]),
                                      ((1, 2, 5000), 1, [1, "select"]), ((5000,), 0, [])):
            self.events.clear()
            ticks = iter(times)
            self.ops.now = Now(lambda: next(ticks))
            self.assertEqual(switch(TrialRecord(), self.offer, self.offer, b"b" * 64,
                                    1, 5000, 0, self.ops), result)
            self.assertEqual(self.events, events)
        self.message.ttl = 2.5
        self.assertEqual(self.decode(self.message, self.mac, 0, 1, self.offer), 0)

    def test_confirmation_requires_the_matching_mac_before_marking(self):
        confirm = library().stand_confirm_trial
        confirm.argtypes = [c.POINTER(TrialRecord), c.POINTER(Message), c.c_char_p, c.c_bool,
                            c.c_bool, c.POINTER(TrialOps)]
        self.record.trial = self.offer
        self.record.trial.boot = b"new"
        self.record.phase = 2
        self.message.previous_boot, self.message.boot = b"old", b"new"
        self.message.mac = b"000000000000"
        self.assertEqual(confirm(self.record, self.message, self.mac, True, True, self.ops), 0)
        self.assertFalse(self.events)
        self.message.mac = MAC.encode()
        self.assertEqual(confirm(self.record, self.message, self.mac, True, True, self.ops), 1)
        self.assertEqual(self.events, [6, "mark", 4])
        ack = library().stand_outcome_ack
        ack.argtypes = [c.POINTER(TrialRecord), c.POINTER(Message), c.c_char_p]
        ack.restype = c.c_bool
        self.message.state = b"confirmed"
        self.assertTrue(ack(self.record, self.message, b"new"))
        self.assertFalse(ack(self.record, self.message, b"old"))


class TrialRecovery(unittest.TestCase):
    def setUp(self):
        self.lib = library()
        self.recover = self.lib.stand_trial_recover
        self.recover.argtypes = [c.c_uint32, c.c_bool, c.c_bool, c.c_bool,
                                 c.c_bool, c.c_bool, c.c_bool, c.c_bool]
        self.recover.restype = c.c_uint32
        self.reconcile = self.lib.stand_trial_reconcile
        self.reconcile.argtypes = [c.POINTER(TrialRecord), c.c_bool, c.c_char_p, c.c_bool,
                                   c.c_bool, c.c_bool, c.c_char_p, SaveTrial, c.c_void_p]
        self.reconcile.restype = c.c_bool
        self.restore = self.lib.stand_trial_restore_step
        self.restore.argtypes = [c.POINTER(TrialRecord), c.c_char_p, c.c_bool, c.c_bool, c.c_bool,
                                 c.c_bool, c.c_bool, SaveTrial, c.c_void_p, c.c_bool]
        self.restore.restype = c.c_int
        self.bootstrap = self.lib.stand_usb_trial_bootstrap_v4
        self.bootstrap.argtypes = [c.c_char_p, c.c_size_t, c.c_bool, c.c_char_p, c.c_bool, c.c_bool,
                                   c.c_bool, c.c_bool, USBErase, USBSaveReceipt, USBAction, USBAction, c.c_void_p]
        self.bootstrap.restype = c.c_int

    def test_stored_trial_must_match_the_stand_and_have_bounded_fields(self):
        valid = self.lib.stand_trial_record_valid
        valid.argtypes = [c.POINTER(TrialRecord), c.c_char_p]
        valid.restype = c.c_bool
        mac = bytes.fromhex(MAC)
        trial = Trial(7, 42, (c.c_uint8 * 6).from_buffer_copy(mac), b"old", b"", b"a" * 64)
        record = TrialRecord(1, 1, trial, b"b" * 64)
        self.assertTrue(valid(record, mac))
        self.assertFalse(valid(record, bytes(6)))
        for field, value in (("version", 2), ("phase", 0), ("phase", 8),
                             ("previous_hash", b"b" * 65)):
            with self.subTest(field=field, value=value):
                bad = TrialRecord.from_buffer_copy(record)
                setattr(bad, field, value)
                self.assertFalse(valid(bad, mac))
        for field, value in (("id", 0), ("revision", 0), ("previous_boot", b""),
                             ("previous_boot", b"x" * 17), ("boot", b"x" * 17),
                             ("sha256", b"a" * 65)):
            with self.subTest(field=field, value=value):
                bad = TrialRecord.from_buffer_copy(record)
                setattr(bad.trial, field, value)
                self.assertFalse(valid(bad, mac))

    def test_failed_proof_write_keeps_the_prepared_record_until_retry(self):
        trial = Trial(7, 42, (c.c_uint8 * 6)(), b"old", b"", b"a" * 64)
        record = TrialRecord(1, 1, trial, b"b" * 64)
        original = bytes(record)
        writes = []

        @SaveTrial
        def save(_, candidate):
            writes.append(bytes(candidate.contents))
            return len(writes) == 2

        args = (c.byref(record), True, b"a" * 64, True, False, True, b"1" * 16, save, None)
        self.assertFalse(self.reconcile(*args))
        self.assertEqual(bytes(record), original)
        self.assertTrue(self.reconcile(*args))
        self.assertEqual((record.phase, record.trial.boot), (2, b"1" * 16))
        self.assertEqual(writes, [bytes(record), bytes(record)])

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
        writes = []
        @SaveTrial
        def save(_, candidate):
            writes.append(candidate.contents.phase)
            return len(writes) > 1
        reconcile = self.reconcile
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
        writes = []
        @SaveTrial
        def save(_, candidate):
            writes.append(candidate.contents.phase)
            return len(writes) > 1
        timeout = self.lib.stand_trial_timeout
        timeout.argtypes = [c.POINTER(TrialRecord), c.c_bool, c.c_int64, SaveTrial, c.c_void_p]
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
        fail = [True]
        @SaveTrial
        def save(_, candidate):
            return not fail[0]
        begin = self.lib.stand_trial_begin_confirmation
        begin.argtypes = [c.POINTER(TrialRecord), c.c_void_p, c.POINTER(Trial), c.c_bool,
                          c.c_bool, c.c_int64, SaveTrial, c.c_void_p]
        begin.restype = c.c_bool
        args = (c.byref(record), stand.state, c.byref(trial), True, True, local + SECOND, save, None)
        self.assertFalse(begin(*args))
        self.assertEqual(record.phase, 2)
        fail[0] = False
        self.assertTrue(begin(*args))
        self.assertEqual(record.phase, 6)
        finish = self.lib.stand_trial_finish_confirmation
        finish.argtypes = [c.POINTER(TrialRecord), c.c_bool, c.c_int64, SaveTrial, c.c_void_p]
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
        @SaveTrial
        def save(_, candidate):
            return True
        for boot, expected in ((b"trial-boot", 4), (b"reset-boot", 5)):
            record = TrialRecord(1, 6, trial, b"b" * 64)
            self.assertTrue(self.reconcile(c.byref(record), True, b"a" * 64, False, True,
                                           True, boot, save, None))
            self.assertEqual(record.phase, expected)

    def test_prepared_selector_retry_is_safe_and_can_make_progress(self):
        retry = self.restore
        trial = Trial(7, 42, (c.c_uint8 * 6)(), b"old", b"", b"a" * 64)
        record = TrialRecord(1, 1, trial, b"b" * 64)
        allowed = [False]
        @SaveTrial
        def save(_, candidate):
            return allowed[0]
        self.assertEqual(retry(c.byref(record), b"old", True, False, False, False, False, save, None, True), 0)
        self.assertEqual(record.phase, 1)
        allowed[0] = True
        self.assertEqual(retry(c.byref(record), b"old", True, False, False, False, False, save, None, True), 1)
        self.assertEqual(record.phase, 7)
        # A failed selector write or a missing selector keeps requesting restoration, never reboot.
        self.assertEqual(retry(c.byref(record), b"old", True, False, False, False, False, save, None, True), 1)
        self.assertEqual(retry(c.byref(record), b"old", True, False, False, True, False, save, None, True), 2)
        self.assertEqual(retry(c.byref(record), b"old", True, False, False, True, True, save, None, True), 3)
        self.assertEqual(retry(c.byref(record), b"old", False, False, False, False, False, save, None, True), 0)
        # A reset after selecting the previous slot must mark it valid again;
        # it reports rollback rather than starting the abandoned target.
        record.phase = 7
        self.assertEqual(retry(c.byref(record), b"new", True, False, False, True, False, save, None, True), 2)
        allowed[0] = False
        self.assertEqual(retry(c.byref(record), b"new", True, False, False, True, True, save, None, True), 0)
        self.assertEqual(record.phase, 7)
        allowed[0] = True
        self.assertEqual(retry(c.byref(record), b"new", True, False, False, True, True, save, None, True), 0)
        self.assertEqual(record.phase, 5)

    def test_trial_booted_without_a_fallback_selector_repairs_the_previous_slot(self):
        retry = self.restore
        @SaveTrial
        def save(_, candidate):
            return True
        trial = Trial(7, 42, (c.c_uint8 * 6)(), b"old", b"", b"a" * 64)
        record = TrialRecord(1, 7, trial, b"b" * 64)
        self.assertEqual(retry(c.byref(record), b"trial-boot", False, True, True, False, False, save, None, True), 4)
        self.assertEqual(retry(c.byref(record), b"trial-boot", False, True, False, False, False, save, None, True), 0)
        self.assertEqual(record.phase, 7)

    def test_prepared_previous_boot_with_missing_selector_restores_without_trial_reboot(self):
        retry = self.restore
        @SaveTrial
        def save(_, candidate):
            return True
        trial = Trial(7, 42, (c.c_uint8 * 6)(), b"old", b"", b"a" * 64)
        record = TrialRecord(1, 1, trial, b"b" * 64)
        self.assertEqual(retry(c.byref(record), b"new", True, False, False, False, False, save, None, True), 1)
        self.assertEqual(record.phase, 7)
        self.assertEqual(retry(c.byref(record), b"new", True, False, False, True, False, save, None, True), 2)
        self.assertEqual(retry(c.byref(record), b"new", True, False, False, True, True, save, None, True), 0)
        self.assertEqual(record.phase, 5)

    def test_restoration_does_not_clear_when_reselection_is_not_valid(self):
        retry = self.restore
        @SaveTrial
        def save(_, candidate):
            return True
        trial = Trial(7, 42, (c.c_uint8 * 6)(), b"old", b"", b"a" * 64)
        record = TrialRecord(1, 7, trial, b"b" * 64)
        # A previous mark succeeded, but a retry selected the slot again as NEW.
        self.assertEqual(retry(c.byref(record), b"old", True, False, False,
                               True, True, save, None, False), 2)
        self.assertEqual(record.phase, 7)
        self.assertEqual(retry(c.byref(record), b"old", True, False, False,
                               True, True, save, None, True), 3)

    def test_switch_authorization_charges_transit_and_expires_locally(self):
        valid = self.lib.stand_trial_authorization_valid
        valid.argtypes = [c.c_int64, c.c_int64, c.c_int64]
        valid.restype = c.c_bool
        self.assertTrue(valid(5 * SECOND, 100, 5 * SECOND + 99))
        self.assertFalse(valid(5 * SECOND, 100, 5 * SECOND + 100))
        self.assertFalse(valid(5 * SECOND + 1, 100, 101))
        self.assertFalse(valid(SECOND, 100, 99))
        self.assertFalse(valid(0, 100, 100))
        restart = self.lib.stand_trial_restart_authorized
        restart.argtypes = [c.c_bool, c.c_bool, c.c_int64, c.c_int64, c.c_int64]
        restart.restype = c.c_bool
        self.assertTrue(restart(True, True, 5 * SECOND, 100, 5 * SECOND + 99))
        self.assertFalse(restart(True, True, 5 * SECOND, 100, 5 * SECOND + 100))
        self.assertFalse(restart(False, True, 5 * SECOND, 100, 101))
        self.assertFalse(restart(True, False, 5 * SECOND, 100, 101))

    def test_prepare_persists_identity_before_selector_can_be_written(self):
        trial = Trial(7, 42, (c.c_uint8 * 6)(), b"old", b"", b"a" * 64)
        record = TrialRecord()
        persisted = []
        @SaveTrial
        def save(_, candidate):
            persisted.append((candidate.contents.phase, candidate.contents.trial.id))
            return True
        prepare = self.lib.stand_trial_prepare
        prepare.argtypes = [c.POINTER(TrialRecord), c.POINTER(Trial), c.c_char_p,
                            c.c_bool, SaveTrial, c.c_void_p]
        prepare.restype = c.c_int
        self.assertEqual(prepare(c.byref(record), c.byref(trial), b"b" * 64, False, save, None), 0)
        self.assertEqual(persisted, [])
        self.assertEqual(prepare(c.byref(record), c.byref(trial), b"b" * 64, True, save, None), 2)
        self.assertEqual(persisted, [(1, 7)])
        self.assertEqual(record.previous_hash, b"b" * 64)

    def test_usb_bootstrap_clears_only_trial_state_after_verified_usb_install(self):
        run = self.bootstrap
        data = {"fw_trial": "trial", "ota_seed": "seed", "identity": "key",
                "network": "wifi", "release": "show"}
        marker = b"PPR4" + b"a" * 64 + b"0" * 16
        consumed = []
        @USBErase
        def erase(_, key):
            data.pop(key.decode(), None)
            return True
        @USBSaveReceipt
        def save(_, value, length):
            data["usb_done"] = c.string_at(value, length)
            return True
        @USBAction
        def commit(_):
            return True
        @USBAction
        def consume(_):
            consumed.append(True)
            return True
        def invoke(verified=True, digest=b"a" * 64, empty=True, ota0=True):
            return run(marker, len(marker), verified, digest, empty, ota0, False, False, erase, save, commit, consume, None)
        for kwargs in ({"verified": False}, {"digest": b"b" * 64}, {"empty": False}, {"ota0": False}):
            self.assertEqual(invoke(**kwargs), 1)
            self.assertEqual(data["fw_trial"], "trial")
            self.assertEqual(consumed, [])
        selector = self.lib.stand_usb_initial_selector
        selector.argtypes = [c.c_char_p, c.c_size_t]
        selector.restype = c.c_bool
        erased = self.lib.stand_usb_erased
        erased.argtypes = [c.c_char_p, c.c_size_t]
        erased.restype = c.c_bool
        seq = struct.pack("<I", 1)
        first = struct.pack("<I20sII", 1, b"\xff" * 20, 2, zlib.crc32(seq, 0xffffffff)) + b"\xff" * 224
        initial = selector(first, len(first)) and erased(b"\xff" * (8192 - len(first)), 8192 - len(first))
        self.assertEqual(invoke(empty=initial), 2)
        self.assertEqual(data, {"identity": "key", "network": "wifi", "release": "show",
                                "usb_done": b"a" * 64 + b"0" * 16})
        self.assertEqual(consumed, [True])

    def test_usb_bootstrap_retries_failed_nvs_or_marker_writes(self):
        run = self.bootstrap
        events = []
        failures = {"erase": True, "consume": True}
        @USBErase
        def erase(_, key):
            events.append("erase:" + key.decode())
            return not failures["erase"]
        @USBSaveReceipt
        def save(_, value, length):
            events.append("receipt")
            return True
        @USBAction
        def commit(_):
            events.append("commit")
            return True
        @USBAction
        def consume(_):
            events.append("consume")
            return not failures["consume"]
        marker = b"PPR4" + b"a" * 64 + b"0" * 16
        args = (marker, len(marker), True, b"a" * 64, True, True)
        self.assertEqual(run(*args, False, False, erase, save, commit, consume, None), 1)
        self.assertEqual(events, ["erase:fw_trial"])
        failures["erase"] = False
        self.assertEqual(run(*args, False, False, erase, save, commit, consume, None), 1)
        failures["consume"] = False
        self.assertEqual(run(*args, True, True, erase, save, commit, consume, None), 2)
        self.assertEqual(events, ["erase:fw_trial", "erase:fw_trial", "erase:ota_seed", "receipt", "commit", "consume", "consume"])

    def test_usb_bootstrap_requires_all_erased_selector_bytes(self):
        erased = self.lib.stand_usb_erased
        erased.argtypes = [c.c_char_p, c.c_size_t]
        erased.restype = c.c_bool
        self.assertTrue(erased(b"\xff" * 256, 256))
        self.assertFalse(erased(b"\xff" * 128 + b"\x00" + b"\xff" * 127, 256))
        self.assertFalse(erased(b"", 0))

    def test_usb_accepts_only_bootloaders_initial_ota0_selector(self):
        check = self.lib.stand_usb_initial_selector
        check.argtypes = [c.c_char_p, c.c_size_t]
        check.restype = c.c_bool
        seq = struct.pack("<I", 1)
        crc = zlib.crc32(seq, 0xffffffff)
        bootloader = struct.pack("<I20sII", 1, b"\xff" * 20, 2, crc) + b"\xff" * 224
        self.assertTrue(check(b"\xff" * 256, 256))
        self.assertTrue(check(bootloader, 256))
        for offset in (0, 4, 24, 28, 32, 255):
            corrupted = bytearray(bootloader)
            corrupted[offset] ^= 1
            self.assertFalse(check(bytes(corrupted), len(corrupted)), offset)
        self.assertFalse(check(bootloader[:31], 31))

    def test_torn_usb_marker_never_clears_a_trial_twice(self):
        run = self.bootstrap
        digest, nonce = b"a" * 64, b"0123456789abcdef"
        for torn in (0x50, 0x40, 0x10, 0):
            data = {"fw_trial": "trial", "ota_seed": "seed", "identity": "key", "network": "wifi"}
            events, receipt = [], []
            @USBErase
            def erase(_, key):
                events.append("erase:" + key.decode())
                data.pop(key.decode(), None)
                return True
            @USBSaveReceipt
            def save(_, value, length):
                receipt.append(c.string_at(value, length))
                return True
            @USBAction
            def commit(_):
                return True
            @USBAction
            def consume(_):
                return False
            marker = b"PPR4" + digest + nonce
            args = (True, digest, True, True)
            self.assertEqual(run(marker, len(marker), *args, False, False, erase, save, commit, consume, None), 1)
            self.assertEqual(receipt, [digest + nonce])
            first_events = list(events)
            marker = bytes([torn]) + marker[1:]
            @USBAction
            def finish(_):
                return True
            result = run(marker, len(marker), *args, True, True, erase, save, commit, finish, None)
            self.assertEqual(result, 0 if torn == 0 else 2)
            self.assertEqual(events, first_events)
            self.assertEqual(data, {"identity": "key", "network": "wifi"})
            if torn:
                self.assertEqual(run(marker, len(marker), *args, True, False, erase, save, commit, finish, None), 1)
                self.assertEqual(events, first_events)
                if torn != 0x50:
                    self.assertEqual(run(marker, len(marker), *args, False, True, erase, save, commit, finish, None), 1)
                    self.assertEqual(events, first_events)
                wrong = marker[:4] + b"b" * 64 + marker[68:]
                self.assertEqual(run(wrong, len(wrong), *args, True, True, erase, save, commit, finish, None), 1)
                self.assertEqual(events, first_events)

    def test_usb_receipt_must_persist_before_marker_consumption(self):
        run = self.bootstrap
        marker = b"PPR4" + b"a" * 64 + b"0" * 16
        events = []
        @USBErase
        def erase(_, key):
            events.append(key.decode())
            return True
        for failing in ("save", "commit"):
            events.clear()
            @USBSaveReceipt
            def save(_, value, length):
                events.append("save")
                return failing != "save"
            @USBAction
            def commit(_):
                events.append("commit")
                return failing != "commit"
            @USBAction
            def consume(_):
                events.append("consume")
                return True
            result = run(marker, len(marker), True, b"a" * 64, True, True, False, False,
                         erase, save, commit, consume, None)
            self.assertEqual(result, 1)
            self.assertNotIn("consume", events)

    def test_usb_receipt_is_bound_to_both_image_and_installation(self):
        match = self.lib.stand_usb_receipt_matches
        match.argtypes = [c.c_char_p, c.c_size_t, c.c_char_p, c.c_size_t]
        match.restype = c.c_bool
        marker = b"PPR4" + b"a" * 64 + b"0" * 16
        self.assertTrue(match(marker, len(marker), b"a" * 64 + b"0" * 16, 80))
        self.assertFalse(match(marker, len(marker), b"b" * 64 + b"0" * 16, 80))
        self.assertFalse(match(marker, len(marker), b"a" * 64 + b"1" * 16, 80))
        self.assertFalse(match(marker, len(marker), b"a" * 64, 64))

    def test_legacy_torn_marker_resumes_consumption_without_clearing_again(self):
        run = self.bootstrap
        events = []
        @USBErase
        def erase(_, key):
            events.append("erase")
            return True
        @USBSaveReceipt
        def save(_, value, length):
            events.append("save")
            return True
        @USBAction
        def commit(_):
            events.append("commit")
            return True
        @USBAction
        def consume(_):
            events.append("consume")
            return True
        marker = b"PPR3" + b"a" * 64 + b"\xff" * 16
        self.assertEqual(run(marker, len(marker), True, b"a" * 64, True, True, False, False,
                             erase, save, commit, consume, None), 2)
        self.assertEqual(events, ["erase", "erase", "save", "commit", "consume"])
        for torn in (0x10, 0x40):
            events.clear()
            marker = bytes([torn]) + b"PR3" + b"a" * 64 + b"\xff" * 16
            self.assertEqual(run(marker, len(marker), True, b"a" * 64, True, True, False, False,
                                 erase, save, commit, consume, None), 2)
            self.assertEqual(events, ["consume"])
            self.assertEqual(run(marker, len(marker), True, b"b" * 64, True, True, False, False,
                                 erase, save, commit, consume, None), 1)
            self.assertEqual(events, ["consume"])
        events.clear()
        marker = b"\x00PR3" + b"a" * 64 + b"\xff" * 16
        self.assertEqual(run(marker, len(marker), True, b"a" * 64, True, True, False, False,
                             erase, save, commit, consume, None), 0)
        self.assertEqual(events, [])
