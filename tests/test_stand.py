import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "editor"))
from show import Renderer, image
from stand_harness import Stand

MAC = "b81f3f2d9588"
START = 1_766_000_000_000_000  # Manager time of the release's start, Unix µs
SECOND = 1_000_000


def cue(effect, seconds, base, accent="00000000"):
    return {"effect": effect, "seconds": seconds, "direction": "Left to right",
            "width": 50, "base": base, "accent": accent}


def release(revision=1):
    place = {"id": 1, "x": 0.5, "y": 0, "active": True, "device": MAC}
    # 6 s in all: 2 s solid red with white, then a 4 s fade from blue to green.
    cues = [cue("Solid", 2, "ff000040"), cue("Fade", 4, "0000ff00", "00ff0080")]
    return image([place], cues, revision)


class StoredRelease(unittest.TestCase):
    def setUp(self):
        self.stand = Stand(MAC)
        self.stand.level(100)
        # Local clock 10 s since boot reads Manager time START + 100 s, with no
        # round trip: Manager time = local + START + 90 s.
        self.stand.time_sample(10 * SECOND, START + 100 * SECOND,
                               START + 100 * SECOND, 10 * SECOND)
        self.assertTrue(self.stand.release(release(), START, 5 * SECOND))

    def manager_to_local(self, manager):
        return manager - START - 90 * SECOND

    def test_plays_at_time_since_start_modulo_length(self):
        # 100 s after the start is 4 s into the 6 s show: 2 s into the fade.
        frame = self.stand.frame(self.manager_to_local(START + 100 * SECOND))
        engine = Renderer()
        blob = release()
        engine.sample(blob, len(blob), 128, 0, 4000, engine.pixel)
        r, g, b, w = engine.pixel
        self.assertEqual((g, r, b, w), (127, 0, 128, 63))  # halfway, blue to green
        self.assertEqual(frame, [(g, r, b, w)] * 12)

    def test_solid_cue_keeps_the_white_byte(self):
        # 121 s after the start is 1 s into the show: the solid red cue.
        frame = self.stand.frame(self.manager_to_local(START + 121 * SECOND))
        self.assertEqual(frame, [(0, 0xFF, 0, 0x40)] * 12)

    def test_stopping_the_release_keeps_the_clock(self):
        later = self.manager_to_local(START + 100 * SECOND)
        self.stand.stop()
        self.assertEqual(self.stand.frame(later), Stand(MAC).frame(later))
        self.assertEqual(self.stand.poll_fields().playing, 0)
        self.assertEqual(self.stand.poll_fields().clock_offset, START + 90 * SECOND)


if __name__ == "__main__":
    unittest.main()
