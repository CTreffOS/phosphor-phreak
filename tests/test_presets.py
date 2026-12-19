import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "editor"))
from presets import PRESETS
from show import Renderer, preview_image


class TimelinePresets(unittest.TestCase):
    def test_loops_render_and_repeat(self):
        renderer = Renderer()
        for name, cues in PRESETS.items():
            with self.subTest(preset=name):
                blob = preview_image(cues)
                duration = round(sum(q["seconds"] for q in cues) * 1000)
                frames = [renderer.rgb(blob, 0.5, 0.5, ms, 100)
                          for ms in range(0, duration, 100)]
                self.assertGreater(len(set(frames)), 1)
                self.assertEqual(renderer.rgb(blob, 0.5, 0.5, duration, 100), frames[0])

    def test_channel_check_isolates_each_emitter(self):
        renderer = Renderer()
        blob = preview_image(PRESETS["RGBW check"])
        for channel in range(4):
            renderer.rgb(blob, 0.5, 0.5, channel * 2000, 100)
            self.assertEqual(list(renderer.pixel), [255 if i == channel else 0 for i in range(4)])
