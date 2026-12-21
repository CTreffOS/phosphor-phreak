"""Power-cut model of IDF 5.5.6's two otadata sectors, driven by the stand core.

Models esp_rewrite_ota_data/rewrite_ota_seq and the bootloader's NEW/PENDING
handling and ota_0 fallback. Images and NVS writes are assumed intact. It is
not a replacement for a real ESP32-C3 power-cut test.
"""

import ctypes as c
import struct
import unittest
import zlib

from stand_harness import library
from test_stand_firmware import Trial
from test_stand_trial_recovery import TrialRecord

NEW, PENDING, VALID, INVALID, ABORTED = range(5)
ERASED = b"\xff" * 32


def entry(seq, state):
    raw = struct.pack("<I", seq)
    return struct.pack("<I20sII", seq, b"\xff" * 20, state, zlib.crc32(raw, 0xffffffff))


def decode(raw):
    seq, _, state, crc = struct.unpack("<I20sII", raw)
    if seq == 0xffffffff or crc != zlib.crc32(raw[:4], 0xffffffff):
        return None
    return seq, state


class Selectors:
    def __init__(self, previous):
        self.previous = previous
        self.target = 1 - previous
        seq = previous + 1
        self.sectors = [entry(seq, VALID), entry(seq + 1, NEW)]

    def active(self):
        candidates = [(value[0], index) for index, raw in enumerate(self.sectors)
                      if (value := decode(raw)) and value[1] not in (INVALID, ABORTED)]
        return max(candidates, key=lambda item: (item[0], -item[1]))[1] if candidates else None

    def selected(self):
        active = self.active()
        return (decode(self.sectors[active])[0] - 1) % 2 if active is not None else 0

    def slot_state(self, slot):
        # esp_ota_get_state_partition examines both entries in sector order.
        for raw in self.sectors:
            value = decode(raw)
            if value and (value[0] - 1) % 2 == slot:
                return value[1]
        return None

    def write(self, index, value, prefix=32):
        # IDF erases the entire sector, then writes its 32-byte entry.
        self.sectors[index] = value[:prefix] + b"\xff" * (32 - prefix)

    def set_boot(self, slot, prefix=32):
        active = self.active()
        if active is None:
            index, seq = 0, slot + 1
        else:
            index = 1 - active
            old_seq = decode(self.sectors[active])[0]
            seq = (slot + 1) % 2
            while seq < old_seq:
                seq += 2
        self.write(index, entry(seq, NEW), prefix)

    def mark_valid(self, prefix=32):
        active = self.active()
        if active is None:
            return False
        seq, _ = decode(self.sectors[active])
        self.write(active, entry(seq, VALID), prefix)
        return prefix == 32

    def mark_invalid(self, prefix=32):
        active = self.active()
        if active is None:
            return False
        seq, _ = decode(self.sectors[active])
        self.write(active, entry(seq, INVALID), prefix)
        return prefix == 32

    def boot(self, cut_state=None, prefix=32):
        # On every reset IDF first marks all PENDING entries ABORTED.
        for index, raw in enumerate(self.sectors):
            value = decode(raw)
            if value and value[1] == PENDING:
                self.write(index, entry(value[0], ABORTED), prefix if cut_state == "abort" else 32)
                if cut_state == "abort":
                    return None
        active = self.active()
        if active is None:
            # With no factory partition, bootloader tries ota_0. It records
            # ota_0 VALID only when both entries have invalid CRC/empty seq.
            if not any(decode(raw) for raw in self.sectors):
                self.write(0, entry(1, VALID), prefix if cut_state == "seed" else 32)
                if cut_state == "seed":
                    return None
            return 0
        seq, state = decode(self.sectors[active])
        if state == NEW:
            self.write(active, entry(seq, PENDING), prefix if cut_state == "pending" else 32)
            if cut_state == "pending":
                return None
        return (seq - 1) % 2


class SelectorPowerCuts(unittest.TestCase):
    def setUp(self):
        self.step = library().stand_trial_restore_step
        self.save_type = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.POINTER(TrialRecord))
        self.step.argtypes = [c.POINTER(TrialRecord), c.c_char_p, c.c_bool, c.c_bool, c.c_bool,
                              c.c_bool, c.c_bool, self.save_type, c.c_void_p, c.c_bool]
        self.step.restype = c.c_int
        self.save = self.save_type(lambda _, candidate: True)

    def recover(self, model):
        trial = Trial(7, 42, (c.c_uint8 * 6)(), b"old", b"", b"a" * 64)
        record = TrialRecord(1, 7, trial, b"b" * 64)
        running = model.boot()
        marked = False
        for _ in range(20):
            previous = running == model.previous
            target = running == model.target
            state = model.slot_state(running)
            selected = model.selected() == running and state in (NEW, PENDING, VALID)
            action = self.step(c.byref(record), b"new", previous, target, True,
                               selected, marked, self.save, None, state == VALID)
            if action == 4:  # verified target repairs and reboots into previous
                model.set_boot(model.previous)
                running = model.boot()
                marked = False
            elif action == 1:  # previous booted via default; recreate its selector
                model.set_boot(model.previous)
            elif action == 2:
                marked = model.mark_valid()
            elif action == 0 and record.phase == 5:
                self.assertEqual(running, model.previous)
                self.assertEqual(model.selected(), model.previous)
                self.assertEqual(model.slot_state(model.previous), VALID)
                return
            else:
                self.fail(f"recovery stopped: action={action}, phase={record.phase}, sectors={model.sectors}")
        self.fail("selector recovery did not converge")

    def test_power_loss_during_restoration_and_mark_valid(self):
        for previous in (0, 1):
            for prefix in range(33):
                with self.subTest(previous=previous, operation="restore", prefix=prefix):
                    model = Selectors(previous)
                    model.set_boot(previous, prefix)
                    self.recover(model)
                with self.subTest(previous=previous, operation="mark", prefix=prefix):
                    model = Selectors(previous)
                    model.set_boot(previous)
                    model.mark_valid(prefix)
                    self.recover(model)

    def test_power_loss_during_bootloader_and_target_rescue_writes(self):
        for previous in (0, 1):
            for prefix in range(33):
                with self.subTest(previous=previous, operation="boot-pending", prefix=prefix):
                    model = Selectors(previous)
                    model.set_boot(previous, 0)  # previous selector erased
                    model.boot("pending", prefix)
                    self.recover(model)
                with self.subTest(previous=previous, operation="boot-abort", prefix=prefix):
                    model = Selectors(previous)
                    model.set_boot(previous, 0)
                    model.boot()  # target is PENDING
                    model.boot("abort", prefix)
                    self.recover(model)
                with self.subTest(previous=previous, operation="target-rescue", prefix=prefix):
                    model = Selectors(previous)
                    model.set_boot(previous, 0)
                    model.boot()  # target is PENDING and selects previous
                    model.set_boot(previous, prefix)
                    self.recover(model)
                with self.subTest(previous=previous, operation="boot-default-seed", prefix=prefix):
                    model = Selectors(previous)
                    model.sectors = [ERASED, ERASED]
                    model.boot("seed", prefix)
                    self.recover(model)
                with self.subTest(previous=previous, operation="retry-after-uncertain-write", prefix=prefix):
                    model = Selectors(previous)
                    model.set_boot(previous, 0)
                    model.boot()  # target boots with no previous selector
                    model.set_boot(previous)  # written, but caller sees a failure
                    model.set_boot(previous, prefix)  # retry may duplicate the sequence
                    self.recover(model)

    def test_equal_sequence_prefers_first_selector_as_idf_does(self):
        model = Selectors(0)
        model.sectors = [entry(3, VALID), entry(3, NEW)]
        self.assertEqual(model.active(), 0)

    def test_power_loss_before_restoration_intent_keeps_the_previous_selector(self):
        # If persisting RESTORING has not completed, the restoration write has
        # not begun. A trial that boots without Manager confirmation rolls back.
        for previous in (0, 1):
            for prefix in range(33):
                with self.subTest(previous=previous, operation="initial-switch", prefix=prefix):
                    model = Selectors(previous)
                    model.sectors = [entry(previous + 1, VALID), ERASED]
                    model.set_boot(model.target, prefix)
                    running = model.boot()
                    if running == model.target:
                        for invalid_prefix in range(33):
                            copy = Selectors(previous)
                            copy.sectors = list(model.sectors)
                            copy.mark_invalid(invalid_prefix)
                            self.assertEqual(copy.boot(), previous)
                    else:
                        self.assertEqual(running, previous)
