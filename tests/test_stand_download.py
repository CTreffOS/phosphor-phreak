"""Download decisions do not stop the native stand's playback."""

import ctypes as c
import unittest

from stand_harness import Stand
from test_stand_playback import Crystal, SECOND, START, solid


class Download(unittest.TestCase):
    def test_rejected_ranges_do_not_advance_the_download_or_reset_its_timeout(self):
        stand = Stand("a0b1c2d3e4f5")
        offer = stand.lib.stand_download_offer
        offer.argtypes = [c.c_void_p, c.c_char_p, c.c_char_p, c.c_uint32, c.c_uint32, c.c_int64]
        offer.restype = c.c_bool
        chunk = stand.lib.stand_download_chunk
        chunk.argtypes = [c.c_void_p, c.c_uint32, c.c_uint32, c.c_uint32, c.c_int64]
        chunk.restype = c.c_bool
        self.assertTrue(offer(stand.state, b"boot", b"boot", 7, 8192, 0))
        self.assertTrue(chunk(stand.state, 7, 0, 4096, 100))
        for attempt, offset, size in ((6, 4096, 4096), (7, 0, 4096), (7, 4096, 0),
                                      (7, 4096, 4097), (7, 4096, 2**32 - 1)):
            self.assertFalse(chunk(stand.state, attempt, offset, size, 300_000_099))
        self.assertFalse(chunk(stand.state, 7, 4096, 4096, 300_000_100))

    def test_only_the_requested_visible_release_can_accept_a_download(self):
        crystal = Crystal(ppm=0)
        stand = crystal.stand
        crystal.poll(SECOND)
        local = crystal.local(2 * SECOND)
        self.assertTrue(stand.release(solid("ff000040", 1), START, local))
        can = stand.lib.stand_can_download
        can.argtypes = [c.c_void_p, c.c_int64, c.c_uint64]
        can.restype = c.c_bool
        self.assertTrue(can(stand.state, local + SECOND, 1))
        self.assertFalse(can(stand.state, local + SECOND, 2))
        stand.identify(local + SECOND)
        self.assertFalse(can(stand.state, local + SECOND, 1))
        self.assertTrue(can(stand.state, local + 16 * SECOND, 1))
        stand.hotspot()
        self.assertFalse(can(stand.state, local + 16 * SECOND, 1))

    def test_interrupted_download_can_resume_before_five_minutes(self):
        stand = Stand("a0b1c2d3e4f5")
        offer = stand.lib.stand_download_offer
        offer.argtypes = [c.c_void_p, c.c_char_p, c.c_char_p, c.c_uint32,
                          c.c_uint32, c.c_int64]
        offer.restype = c.c_bool
        chunk = stand.lib.stand_download_chunk
        chunk.argtypes = [c.c_void_p, c.c_uint32, c.c_uint32, c.c_uint32, c.c_int64]
        chunk.restype = c.c_bool
        self.assertTrue(offer(stand.state, b"boot-1", b"boot-1", 1, 8192, 0))
        self.assertTrue(chunk(stand.state, 1, 0, 4096, 1))
        self.assertTrue(chunk(stand.state, 1, 4096, 4096, 299_999_999))

    def test_timeout_withdrawal_and_reboot_require_a_fresh_offer(self):
        stand = Stand("a0b1c2d3e4f5")
        offer = stand.lib.stand_download_offer
        offer.argtypes = [c.c_void_p, c.c_char_p, c.c_char_p, c.c_uint32,
                          c.c_uint32, c.c_int64]
        offer.restype = c.c_bool
        chunk = stand.lib.stand_download_chunk
        chunk.argtypes = [c.c_void_p, c.c_uint32, c.c_uint32, c.c_uint32, c.c_int64]
        chunk.restype = c.c_bool
        cancel = stand.lib.stand_download_cancel
        cancel.argtypes = [c.c_void_p, c.c_uint32]
        self.assertTrue(offer(stand.state, b"boot-1", b"boot-1", 1, 8192, 0))
        self.assertFalse(chunk(stand.state, 1, 0, 4096, 300_000_000))
        self.assertFalse(offer(stand.state, b"boot-1", b"boot-1", 1, 8192, 300_000_001))
        self.assertTrue(offer(stand.state, b"boot-1", b"boot-1", 2, 8192, 300_000_001))
        cancel(stand.state, 2)
        self.assertFalse(chunk(stand.state, 2, 0, 4096, 300_000_002))
        self.assertFalse(offer(stand.state, b"boot-2", b"boot-1", 3, 8192, 0))

    def test_withdrawal_before_offer_blocks_a_delayed_offer(self):
        stand = Stand("a0b1c2d3e4f5")
        offer = stand.lib.stand_download_offer
        offer.argtypes = [c.c_void_p, c.c_char_p, c.c_char_p, c.c_uint32,
                          c.c_uint32, c.c_int64]
        offer.restype = c.c_bool
        cancel = stand.lib.stand_download_cancel
        cancel.argtypes = [c.c_void_p, c.c_uint32]
        cancel(stand.state, 4)
        self.assertFalse(offer(stand.state, b"boot-1", b"boot-1", 4, 8192, 100))

    def test_idle_download_expires_without_another_chunk(self):
        stand = Stand("a0b1c2d3e4f5")
        offer = stand.lib.stand_download_offer
        offer.argtypes = [c.c_void_p, c.c_char_p, c.c_char_p, c.c_uint32, c.c_uint32, c.c_int64]
        offer.restype = c.c_bool
        expire = stand.lib.stand_download_expire
        expire.argtypes = [c.c_void_p, c.c_int64]
        expire.restype = c.c_bool
        self.assertTrue(offer(stand.state, b"boot", b"boot", 1, 8192, 100))
        self.assertFalse(expire(stand.state, 300_000_099))
        self.assertTrue(expire(stand.state, 300_000_100))
        self.assertFalse(expire(stand.state, 300_000_101))
        self.assertFalse(offer(stand.state, b"boot", b"boot", 1, 8192, 300_000_101))
