"""What a stand shows besides a release: the offline animation, its status
pixel, the stand number and Identify."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_stand import MAC, MINUTE, MS, SECOND, START, Crystal  # also puts editor/ on the path

from stand_harness import Stand
from test_stand_playback import solid

# Each breath's hue at full saturation as R, G, B in half steps (0, 1/2, 1):
# red, orange, yellow, chartreuse, green, spring, cyan, azure, blue, violet,
# magenta, rose.
HUES = [(2, 0, 0), (2, 1, 0), (2, 2, 0), (1, 2, 0), (0, 2, 0), (0, 2, 1),
        (0, 2, 2), (0, 1, 2), (0, 0, 2), (1, 0, 2), (2, 0, 2), (2, 0, 1)]
FLOOR, PEAK = 8, 46


def breath(hue, level):
    """Hue `hue` at `level`, as G, R, B, W."""
    r, g, b = (level * c // 2 for c in HUES[hue % 12])
    return (g, r, b, 0)


class OfflineAnimation(unittest.TestCase):
    def setUp(self):
        self.stand = Stand(MAC)

    def strip(self, local):
        """Pixels 1 to 11, which the status pixel leaves alone."""
        frame = self.stand.frame(local)
        self.assertEqual(len(set(frame[:11])), 1, frame)
        return frame[0]

    def test_each_breath_rises_from_the_floor_to_the_peak_of_its_hue_and_falls_into_the_next(self):
        for n in range(13):
            start = n * 8 * SECOND
            self.assertEqual(self.strip(start), breath(n, FLOOR), n)
            self.assertEqual(self.strip(start + 4 * SECOND), breath(n, PEAK), n)

    def test_the_breath_fades_between_floor_and_peak(self):
        g, r, b, w = self.strip(2 * SECOND)  # halfway up the red breath
        self.assertEqual((g, b, w), (0, 0, 0))
        self.assertIn(r, range(26, 29))
        g, r, b, w = self.strip(6 * SECOND)  # halfway down into orange
        self.assertIn(r, range(26, 29))
        self.assertEqual((b, w), (0, 0))
        self.assertIn(g, (1, 2))

    def test_brightness_is_ignored(self):
        self.stand.level(100)
        self.assertEqual(self.strip(4 * SECOND), breath(0, PEAK))


# The status pixel's colours at about 35 %, as G, R, B, W.
LILAC = (50, 64, 66, 0)  # studio lilac #B78FBF
AMBER = (53, 78, 14, 0)  # the prototype's #E09A2A
STATUS_RED = (0, 89, 0, 0)


class StatusPixel(unittest.TestCase):
    """A provisioned stand, past its boot display, with no release."""

    def setUp(self):
        self.stand = Stand(MAC)
        self.stand.boot_identity(provisioned=3, has_key=True, stored=0, local=0)
        self.at = 60 * SECOND  # on a 3 s boundary: the blink is on for 1 s

    def status(self, local):
        frame = self.stand.frame(local)
        self.assertEqual(len(set(frame[:11])), 1, frame)
        return frame[11] if frame[11] != frame[0] else None

    def blinks(self, color):
        for offset in (0, 500 * MS, 999 * MS):
            self.assertEqual(self.status(self.at + offset), color, offset)
        for offset in (1000 * MS, 2 * SECOND, 2999 * MS):
            self.assertIsNone(self.status(self.at + offset), offset)

    def online(self):
        self.stand.network(Stand.NETWORK_40C3)
        self.stand.poll_answer(number=3, identify=0, local=self.at)

    def test_lilac_without_wi_fi(self):
        self.blinks(LILAC)

    def test_amber_with_wi_fi_until_the_manager_answers(self):
        self.stand.network(Stand.NETWORK_TEST)
        self.blinks(AMBER)

    def test_amber_when_the_manager_cannot_be_reached(self):
        self.online()
        self.stand.poll_failed(refused=False)
        self.blinks(AMBER)

    def test_red_when_the_manager_refuses_the_stand(self):
        self.online()
        self.stand.poll_failed(refused=True)
        self.blinks(STATUS_RED)

    def test_red_without_a_key_whatever_the_network(self):
        self.stand.boot_identity(provisioned=0, has_key=False, stored=0, local=0)
        self.blinks(STATUS_RED)
        self.stand.network(Stand.NETWORK_40C3)
        self.blinks(STATUS_RED)

    def test_none_when_the_manager_answers(self):
        self.online()
        self.blinks(None)

    def test_none_once_the_manager_answers_again(self):
        self.online()
        self.stand.poll_failed(refused=True)
        self.stand.poll_answer(number=3, identify=0, local=self.at)
        self.blinks(None)

    def test_lilac_again_when_wi_fi_goes(self):
        self.online()
        self.stand.network(Stand.NETWORK_NONE)
        self.blinks(LILAC)

    def test_lilac_over_refused_without_wi_fi(self):
        self.online()
        self.stand.poll_failed(refused=True)
        self.stand.network(Stand.NETWORK_NONE)
        self.blinks(LILAC)

    def test_a_refused_stand_stays_red_across_a_network_change(self):
        self.online()
        self.stand.poll_failed(refused=True)
        self.stand.network(Stand.NETWORK_NONE)
        self.stand.network(Stand.NETWORK_TEST)
        self.blinks(STATUS_RED)

    def test_none_during_the_number_display_or_identify(self):
        stand = Stand(MAC)  # no key: red in the offline animation
        stand.boot_identity(provisioned=3, has_key=False, stored=0, local=self.at)
        self.assertEqual(stand.frame(self.at + 500 * MS), number("11"))
        stand.identify(self.at + MINUTE)
        self.assertEqual(stand.frame(self.at + MINUTE + 400 * MS), BLINK)
        self.assertEqual(stand.frame(self.at + MINUTE + 1500 * MS), number("11", 1))

    def test_amber_after_wi_fi_returns_until_the_manager_answers(self):
        self.online()
        self.stand.network(Stand.NETWORK_NONE)
        self.stand.network(Stand.NETWORK_40C3)
        self.blinks(AMBER)

    def test_none_while_a_release_plays(self):
        crystal = Crystal(ppm=0)
        stand = crystal.stand
        stand.boot_identity(provisioned=3, has_key=True, stored=0, local=0)
        crystal.poll(SECOND)
        stand.release(solid_release(), START, crystal.local(2 * SECOND))
        stand.poll_failed(refused=True)
        local = crystal.local(60 * SECOND)
        for offset in range(0, 3 * SECOND, 250 * MS):
            frame = stand.frame(local + offset)
            self.assertEqual(len(set(frame)), 1, frame)


GREEN = (162, 105, 67, 0)  # 1: leaf #75B54B at 90 %
ZERO = (0, 0, 0, 20)  # 0: the white LED at 20/255
DARK = (0, 0, 0, 0)


def number(bits, lit=12):
    """The number display with the first `lit` pixels filled in: `bits` from the ones bit."""
    shown = [GREEN if b == "1" else ZERO for b in reversed(bits)][:lit]
    return shown + [DARK] * (12 - len(shown))


class BootNumber(unittest.TestCase):
    def setUp(self):
        self.stand = Stand(MAC)

    def test_the_number_fills_in_from_the_ones_bit_120_ms_per_bit_then_holds(self):
        self.stand.boot_identity(provisioned=0b101101, has_key=True, stored=0, local=2 * SECOND)
        boot = 2 * SECOND
        self.assertEqual(self.stand.frame(boot), number("101101", 1))
        self.assertEqual(self.stand.frame(boot + 119 * MS), number("101101", 1))
        self.assertEqual(self.stand.frame(boot + 120 * MS), number("101101", 2))
        self.assertEqual(self.stand.frame(boot + 600 * MS), number("101101", 6))
        self.assertEqual(self.stand.frame(boot + 5499 * MS), number("101101"))

    def test_then_the_offline_animation_shows(self):
        self.stand.boot_identity(provisioned=5, has_key=True, stored=0, local=0)
        later = 5500 * MS
        self.assertEqual(self.stand.frame(later), Stand(MAC).frame(later))

    def test_pixels_above_the_highest_1_stay_dark(self):
        self.stand.boot_identity(provisioned=1, has_key=True, stored=0, local=0)
        self.assertEqual(self.stand.frame(SECOND), [GREEN] + [DARK] * 11)

    def test_at_most_6_bits(self):
        self.stand.boot_identity(provisioned=0b1000101, has_key=True, stored=0, local=0)
        self.assertEqual(self.stand.frame(SECOND), number("000101") [:6] + [DARK] * 6)

    def test_the_number_the_manager_sent_before_wins(self):
        self.stand.boot_identity(provisioned=3, has_key=True, stored=6, local=0)
        self.assertEqual(self.stand.frame(SECOND), number("110"))
        self.assertEqual(self.stand.poll_fields(SECOND).stand_number, 6)

    def test_the_provisioned_number_without_one_from_the_manager(self):
        self.stand.boot_identity(provisioned=3, has_key=True, stored=0, local=0)
        self.assertEqual(self.stand.frame(SECOND), number("11"))
        self.assertEqual(self.stand.poll_fields(SECOND).stand_number, 3)

    def test_skipped_without_a_number(self):
        self.stand.boot_identity(provisioned=0, has_key=False, stored=0, local=0)
        self.assertEqual(self.stand.frame(SECOND), Stand(MAC).frame(SECOND))
        self.assertEqual(self.stand.poll_fields(SECOND).stand_number, 0)

    def test_shown_over_a_release(self):
        crystal = Crystal(ppm=0)
        crystal.stand.release(solid_release(), START, 0)
        crystal.stand.boot_identity(provisioned=2, has_key=True, stored=0, local=0)
        crystal.poll(SECOND)
        self.assertEqual(crystal.stand.frame(crystal.local(2 * SECOND)), number("10"))


BLINK = [(55, 55, 55, 55)] * 12


class Identify(unittest.TestCase):
    """A stand numbered 3 whose Manager answers, past its boot display."""

    def setUp(self):
        self.stand = Stand(MAC)
        self.stand.boot_identity(provisioned=3, has_key=True, stored=0, local=0)
        self.stand.network(Stand.NETWORK_40C3)
        self.stand.poll_answer(number=3, identify=7, local=10 * SECOND)
        self.at = 20 * SECOND

    def offline(self, local):
        stand = Stand(MAC)
        stand.boot_identity(provisioned=3, has_key=True, stored=0, local=0)
        stand.network(Stand.NETWORK_40C3)
        stand.poll_answer(number=3, identify=0, local=0)
        return stand.frame(local)

    def assertIdentifies(self, at):
        frame = self.stand.frame
        self.assertEqual(frame(at), BLINK)
        self.assertEqual(frame(at + 199 * MS), BLINK)
        self.assertEqual(frame(at + 200 * MS), [DARK] * 12)
        self.assertEqual(frame(at + 400 * MS), BLINK)
        self.assertEqual(frame(at + 1500 * MS), number("11", 1))
        self.assertEqual(frame(at + 6999 * MS), number("11"))
        self.assertEqual(frame(at + 7000 * MS), BLINK)
        self.assertEqual(frame(at + 8500 * MS), number("11", 1))
        self.assertEqual(frame(at + 13999 * MS), number("11"))
        self.assertEqual(frame(at + 14 * SECOND), self.offline(at + 14 * SECOND))

    def test_the_first_answer_after_boot_takes_over_the_counter_silently(self):
        self.assertEqual(self.stand.frame(10 * SECOND), self.offline(10 * SECOND))

    def test_a_rise_in_the_counter_blinks_shows_the_number_twice_then_returns(self):
        self.stand.poll_answer(number=3, identify=8, local=self.at)
        self.assertIdentifies(self.at)

    def test_the_same_counter_again_changes_nothing(self):
        self.stand.poll_answer(number=3, identify=7, local=self.at)
        self.assertEqual(self.stand.frame(self.at), self.offline(self.at))

    def test_a_rise_by_several_runs_once(self):
        self.stand.poll_answer(number=3, identify=10, local=self.at)
        self.assertIdentifies(self.at)
        self.stand.poll_answer(number=3, identify=10, local=self.at + MINUTE)
        self.assertEqual(self.stand.frame(self.at + MINUTE), self.offline(self.at + MINUTE))

    def test_each_rise_runs_again(self):
        self.stand.poll_answer(number=3, identify=8, local=self.at)
        self.stand.poll_answer(number=3, identify=9, local=self.at + MINUTE)
        self.assertIdentifies(self.at + MINUTE)

    def test_a_poll_failure_does_not_reset_the_counter(self):
        self.stand.poll_failed(refused=False)
        self.stand.network(Stand.NETWORK_NONE)
        self.stand.network(Stand.NETWORK_40C3)
        self.stand.poll_answer(number=3, identify=8, local=self.at)
        self.assertIdentifies(self.at)

    def test_then_the_release_plays_again(self):
        crystal = Crystal(ppm=0)
        stand = crystal.stand
        stand.boot_identity(provisioned=3, has_key=True, stored=0, local=0)
        crystal.poll(SECOND)
        stand.release(solid_release(), START, crystal.local(2 * SECOND))
        stand.poll_answer(number=3, identify=1, local=crystal.local(5 * SECOND))
        playing = stand.frame(crystal.local(30 * SECOND))
        self.assertNotEqual(playing, [DARK] * 12)
        stand.poll_answer(number=3, identify=2, local=crystal.local(40 * SECOND))
        self.assertEqual(stand.frame(crystal.local(40 * SECOND)), BLINK)
        self.assertEqual(stand.frame(crystal.local(54 * SECOND)), playing)


class NumberChange(unittest.TestCase):
    """A stand numbered 3 whose Manager answers, past its boot display."""

    def setUp(self):
        self.stand = Stand(MAC)
        self.stand.boot_identity(provisioned=3, has_key=True, stored=0, local=0)
        self.stand.network(Stand.NETWORK_40C3)
        self.assertFalse(self.stand.poll_answer(number=3, identify=0, local=10 * SECOND))
        self.at = 20 * SECOND

    def test_the_same_number_shows_nothing(self):
        self.assertFalse(self.stand.poll_answer(number=3, identify=0, local=self.at))
        self.assertNotEqual(self.stand.frame(self.at + SECOND), number("11"))

    def test_a_new_number_is_adopted_and_shown_once(self):
        self.assertTrue(self.stand.poll_answer(number=5, identify=0, local=self.at))
        self.assertEqual(self.stand.poll_fields(self.at).stand_number, 5)
        self.assertEqual(self.stand.frame(self.at), number("101", 1))
        self.assertEqual(self.stand.frame(self.at + 5499 * MS), number("101"))
        self.assertNotEqual(self.stand.frame(self.at + 5500 * MS), number("101"))

        later = self.at + 10 * SECOND
        self.assertFalse(self.stand.poll_answer(number=5, identify=0, local=later))
        self.assertNotEqual(self.stand.frame(later + SECOND), number("101"))

    def test_no_number_from_the_manager_keeps_the_one_the_stand_has(self):
        self.assertFalse(self.stand.poll_answer(number=0, identify=0, local=self.at))
        self.assertEqual(self.stand.poll_fields(self.at).stand_number, 3)
        self.assertNotEqual(self.stand.frame(self.at + SECOND), [DARK] * 12)

    def test_a_stand_without_a_number_shows_its_first_one(self):
        stand = Stand(MAC)
        stand.boot_identity(provisioned=0, has_key=True, stored=0, local=0)
        self.assertTrue(stand.poll_answer(number=2, identify=0, local=self.at))
        self.assertEqual(stand.frame(self.at + SECOND), number("10"))

    def test_during_identify_the_new_number_shows_in_it(self):
        self.stand.poll_answer(number=3, identify=1, local=self.at)
        self.assertTrue(self.stand.poll_answer(number=5, identify=1, local=self.at + SECOND))
        self.assertEqual(self.stand.frame(self.at + 1200 * MS), BLINK)
        self.assertEqual(self.stand.frame(self.at + 6 * SECOND), number("101"))


def solid_release():
    return solid("ff000040", 1)


if __name__ == "__main__":
    unittest.main()
