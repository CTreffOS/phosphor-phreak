import unittest

from manager.show import DEFAULT, image, loop_ms
from renderer import Renderer


def places(count):
    return [dict(id=i + 1, device=f"{i + 1:012x}", x=i / (count - 1), y=0, active=True)
            for i in range(count)]


class Playback(unittest.TestCase):
    def test_preview_uses_engine_rounding_and_duration_limit(self):
        cues = [dict(DEFAULT, seconds=s) for s in (1.25, 1.35, 3600)]
        self.assertEqual(loop_ms(image(places(2), cues, 1)), 3_602_600)
        for seconds in (0, 3600.1, 6553.7, float("inf"), "1"):
            with self.subTest(seconds=seconds), self.assertRaises(ValueError):
                image(places(2), [dict(DEFAULT, seconds=seconds)], 1)

    def test_pp01_matches_existing_firmware(self):
        place = dict(active=True, device="0123456789ab", x=1, y=0)
        cue = dict(DEFAULT, seconds=30, direction="Bottom to top", width=100)
        expected = bytes.fromhex(
            "50503031 0807060504030201 0101 0123456789ab ff00 "
            "02 2c01 03 ff 000000b8 9f3add00"
        )
        self.assertEqual(image([place], [cue], 0x0102030405060708), expected)
        self.assertEqual(loop_ms(expected), 30000)

    def test_reposition_changes_pulse_order_without_changing_cues(self):
        nodes = places(3)
        engine = Renderer()

        def at_center():
            blob = image(nodes, [DEFAULT], 1)
            return [engine.rgb(blob, n["x"], 0, 3000, 100) for n in nodes]

        a, b, c = at_center()
        self.assertEqual(a, c)
        self.assertGreater(b[2], b[1])
        nodes[1]["x"], nodes[2]["x"] = nodes[2]["x"], nodes[1]["x"]
        self.assertEqual(at_center(), [a, c, b])

    def test_timeline_repeats_and_preserves_rgbw(self):
        q = dict(DEFAULT, seconds=1, base="ff000000", effect="Solid")
        r = Renderer()
        b = image(
            [{"id": 1, "x": 0, "y": 0, "active": True}],
            [q, dict(q, base="000000ff")],
            1,
            True,
        )
        self.assertEqual(r.rgb(b, 0, 0, 500, 100), (1, 0, 0))
        self.assertEqual(r.rgb(b, 0, 0, 1000, 100), (1, 0.88, 0.65))
        self.assertEqual(r.rgb(b, 0, 0, 2500, 100), (1, 0, 0))

    def test_max_fleet_and_timeline_fit_flash_transport(self):
        with self.assertRaises(ValueError):
            image(places(256), [DEFAULT], 1)
        nodes = places(255)
        with self.assertRaises(ValueError):
            image(nodes, [DEFAULT] * 33, 1)
        self.assertEqual(len(image(nodes, [DEFAULT] * 32, 1)), 2470)
        nodes[2]["active"] = False
        self.assertEqual(image(nodes, [DEFAULT], 2)[12], 254)
        nodes[1]["device"] = nodes[0]["device"]
        with self.assertRaisesRegex(ValueError, "unique device"):
            image(nodes, [DEFAULT], 3)
