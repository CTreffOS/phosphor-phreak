"""Which release a stand plays, from when, and what it shows before it has time."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_stand import MAC, MINUTE, MS, SECOND, START, Crystal, cue, release  # also puts editor/ on the path

from show import Renderer, image
from stand_harness import Stand

RED = (0, 0xFF, 0, 0x40)  # G, R, B, W
BLUE = (0, 0, 0xFF, 0)
DARK = (0, 0, 0, 0)


def solid(color, revision, mac=MAC):
    """A 6 s show of one solid colour (RGBW hex), with a place for `mac` if given."""
    places = [{"id": 1, "x": 0.5, "y": 0, "active": True, "device": mac}] if mac else []
    return image(places, [cue("Solid", 6, color)], revision)


def scaled(pixel, fraction):
    return tuple(int(c * fraction) for c in pixel)


def at_position(pp01, ms):
    """The engine's colour for the test place at `ms` into the show, as G, R, B, W."""
    engine = Renderer()
    engine.sample(pp01, len(pp01), 128, 0, ms, engine.pixel)
    r, g, b, w = engine.pixel
    return (g, r, b, w)


def offline(local):
    """What a stand with no release shows at `local`."""
    return Stand(MAC).frame(local)


class Playback(unittest.TestCase):
    """A stand whose clock agrees with the Manager's, playing red from START."""

    def setUp(self):
        self.crystal = Crystal(ppm=0)
        self.stand = self.crystal.stand
        self.stand.level(100)
        # Synced at START + 1 s; red arrives at START + 2 s and fades in.
        self.crystal.poll(SECOND)
        self.assertTrue(self.stand.release(solid("ff000040", 1), START, self.local(START + 2 * SECOND)))

    def local(self, manager):
        """The stand's local time when the Manager's clock reads `manager`."""
        return self.crystal.local(manager - START)

    def pixel(self, manager):
        frame = self.stand.frame(self.local(manager))
        self.assertEqual(len(set(frame)), 1)
        return frame[0]

    def test_a_future_release_waits_for_its_start_time_then_switches_with_the_fade(self):
        start = START + 60 * SECOND
        self.stand.release(solid("0000ff00", 2), start, self.local(START + 10 * SECOND))

        self.assertEqual(self.pixel(start - 151 * MS), RED)
        self.assertEqual(self.pixel(start - 75 * MS), scaled(RED, 0.5))
        self.assertEqual(self.pixel(start), DARK)
        self.assertEqual(self.pixel(start + 150 * MS), scaled(BLUE, 0.5))
        self.assertEqual(self.pixel(start + 300 * MS), BLUE)

    def test_a_start_time_already_passed_fades_in_at_once_at_the_matching_position(self):
        show = release(2)  # 6 s long
        arrives = START + 100 * SECOND  # 4 s into a loop that started at START
        self.stand.stop()
        self.stand.release(show, START, self.local(arrives))

        self.assertEqual(self.pixel(arrives + 150 * MS), scaled(at_position(show, 4150), 0.5))
        self.assertEqual(self.pixel(arrives + 2 * SECOND), at_position(show, 0))

    def test_a_new_release_whose_start_has_passed_fades_out_the_old_one_first(self):
        arrives = START + 100 * SECOND
        self.stand.release(solid("0000ff00", 2), START, self.local(arrives))

        self.assertEqual(self.pixel(arrives + 75 * MS), scaled(RED, 0.5))
        self.assertEqual(self.pixel(arrives + 150 * MS), DARK)
        self.assertEqual(self.pixel(arrives + 450 * MS), BLUE)

    def test_the_named_revision_plays_even_if_lower(self):
        self.stand.release(solid("0000ff00", 7), START, self.local(START + 3 * SECOND))
        self.stand.release(solid("00ff0000", 4), START, self.local(START + 5 * SECOND))

        later = self.local(START + 10 * SECOND)
        self.assertEqual(self.stand.frame(later)[0], (0xFF, 0, 0, 0))
        self.assertEqual(self.stand.poll_fields(later).playing, 4)
        self.assertEqual(self.stand.poll_fields(later).stored, 4)

    def test_without_a_place_the_old_release_fades_out_to_the_offline_animation(self):
        start = START + 60 * SECOND
        self.stand.release(solid("0000ff00", 2, mac="a0b1c2d3e4f5"), start,
                           self.local(START + 10 * SECOND))

        self.assertEqual(self.pixel(start - 75 * MS), scaled(RED, 0.5))
        for later in (start, start + 400 * MS, start + 10 * SECOND):
            local = self.local(later)
            self.assertEqual(self.stand.frame(local), offline(local))
        fields = self.stand.poll_fields(self.local(start + SECOND))
        self.assertEqual((fields.playing, fields.stored), (0, 2))

    def test_the_newest_release_is_the_stored_one_before_it_starts(self):
        self.stand.release(solid("0000ff00", 2), START + MINUTE, self.local(START + 3 * SECOND))

        fields = self.stand.poll_fields(self.local(START + 4 * SECOND))
        self.assertEqual((fields.playing, fields.stored), (1, 2))

    def test_playback_continues_for_a_day_without_time_samples(self):
        show = release(2)
        self.stand.release(show, START, self.local(START + 3 * SECOND))

        day = START + 24 * 3600 * SECOND + 4500 * MS  # 4.5 s into a loop
        self.assertEqual(self.pixel(day), at_position(show, 4500))


class Boot(unittest.TestCase):
    """A stand starting up with the release it stored, before and after it has time."""

    def setUp(self):
        # Booted at true time 0, which is START by the Manager's clock.
        self.crystal = Crystal(ppm=0, boot=0)
        self.stand = self.crystal.stand
        self.stand.level(100)
        self.show = release(3)  # 6 s long, started at START
        self.assertTrue(self.stand.release(self.show, START, self.crystal.local(SECOND)))

    def test_it_stays_dark_while_waiting_for_time_then_fades_in_in_place(self):
        local = self.crystal.local(20 * SECOND)
        self.assertEqual(self.stand.frame(local), offline(local))

        # The answer arrives at true 22.001 s, 4.001 s into the loop; the fade-in takes 300 ms.
        self.crystal.poll(22 * SECOND, up=0, down=0)
        self.assertEqual(self.stand.frame(self.crystal.local(22_151 * MS))[0],
                         scaled(at_position(self.show, 4151), 0.5))
        self.assertEqual(self.stand.frame(self.crystal.local(23 * SECOND))[0],
                         at_position(self.show, 5000))

    def test_without_time_after_30_s_it_plays_from_the_beginning_on_its_own_clock(self):
        self.assertEqual(self.stand.frame(31 * SECOND)[0], at_position(self.show, 1000))
        self.assertEqual(self.stand.poll_fields(31 * SECOND).playing, 3)

    def test_once_time_arrives_it_steps_into_place_with_the_fade(self):
        self.crystal.poll(40 * SECOND, up=0, down=0)  # 4 s into the loop at START + 40 s

        self.assertEqual(self.stand.frame(self.crystal.local(40 * SECOND + 75 * MS))[0],
                         scaled(at_position(self.show, 10_075 % 6000), 0.5))
        self.assertEqual(self.stand.frame(self.crystal.local(40 * SECOND + 2 * SECOND))[0],
                         at_position(self.show, 0))


if __name__ == "__main__":
    unittest.main()
