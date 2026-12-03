import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "editor"))
from fleet import Fleet
from room_map import RoomMap


class RoomInteractions(unittest.TestCase):
    def test_drag_to_another_stand_matches_hit_test_after_resize(self):
        a, b = {"x": 0.12, "y": 0.8}, {"x": 0.9, "y": 0.2}
        for size in ((850, 270), (1900, 730)):
            view = RoomMap(*size)
            x, y = view.point(a)
            u, v = view.point(b)
            self.assertEqual(view.pick([a, b], x, y), 0)
            nx, ny = view.moved((a["x"], a["y"]), u - x, v - y)
            self.assertAlmostEqual(nx, b["x"])
            self.assertAlmostEqual(ny, b["y"])
            self.assertEqual(view.moved((nx, ny), 100000, -100000), (1, 0))


class FirmwarePolicy(unittest.TestCase):
    def test_untested_image_cannot_dispatch_batch(self):
        fleet = Fleet(bytes(32), port=0)
        self.addCleanup(fleet.close)
        blob = bytearray(208)
        blob[0] = 0xE9
        blob[12] = 5
        blob[32:36] = bytes.fromhex("3254cdab")
        blob[80:95] = b"phosphor_phreak"
        with self.assertRaisesRegex(ValueError, "Test this exact image"):
            fleet.install_firmware(bytes(blob), places=[], progress=lambda _: None)
