"""The BOOT hotspot: the gesture that opens it, the strip while it runs and
the channel it runs on."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_stand import MAC, MINUTE, MS, SECOND, START  # also puts editor/ on the path

from stand_harness import Button, Stand, hotspot_channel
from test_stand_display import DARK, number
from test_stand_playback import solid

TICK = 250 * MS  # how often the shell reads the button


def hold(button, start, held):
    """Press at `start`, read every tick, release after `held` µs: the
    readings on which the gesture fired."""
    fired = [t for t in range(start, start + held, TICK) if button.read(True, t)]
    if button.read(False, start + held):
        fired.append(start + held)
    return fired


class Gesture(unittest.TestCase):
    def test_holding_boot_4_s_then_releasing_opens_the_hotspot(self):
        self.assertEqual(hold(Button(), SECOND, 4 * SECOND), [5 * SECOND])

    def test_not_while_still_held(self):
        button = Button()
        self.assertEqual([t for t in range(0, 20 * SECOND, TICK) if button.read(True, t)], [])

    def test_a_shorter_press_does_nothing(self):
        self.assertEqual(hold(Button(), SECOND, 3750 * MS), [])

    def test_a_long_hold_still_counts(self):
        self.assertEqual(hold(Button(), 0, 30 * SECOND), [30 * SECOND])

    def test_each_hold_counts_from_its_own_press(self):
        button = Button()
        self.assertEqual(hold(button, 0, 3 * SECOND), [])
        self.assertEqual(hold(button, 4 * SECOND, 3 * SECOND), [])
        self.assertEqual(hold(button, 8 * SECOND, 4 * SECOND), [12 * SECOND])

    def test_releasing_without_a_press_does_nothing(self):
        button = Button()
        self.assertEqual([t for t in range(0, 10 * SECOND, TICK) if button.read(False, t)], [])


class Strip(unittest.TestCase):
    """While the hotspot runs, the show stops and the strip holds the stand
    number steady until the stand reboots, at most 10 minutes later."""

    def setUp(self):
        self.stand = Stand(MAC)

    def test_the_stand_number_holds_steady_from_the_start(self):
        self.stand.boot_identity(provisioned=0b101101, has_key=True, stored=0, local=0)
        self.stand.hotspot()
        for t in (0, 120 * MS, 6 * SECOND, 10 * MINUTE):
            self.assertEqual(self.stand.frame(t), number("101101"), t)

    def test_instead_of_a_release(self):
        self.stand.release(solid("ff000040", 1), START, 0)
        self.stand.boot_identity(provisioned=2, has_key=True, stored=0, local=0)
        self.stand.hotspot()
        self.assertEqual(self.stand.frame(MINUTE), number("10"))

    def test_instead_of_the_offline_animation_and_its_status_pixel(self):
        self.stand.boot_identity(provisioned=1, has_key=False, stored=0, local=0)
        self.stand.hotspot()
        self.assertEqual(self.stand.frame(MINUTE), [number("1")[0]] + [DARK] * 11)

    def test_identify_does_not_interrupt_it(self):
        self.stand.boot_identity(provisioned=3, has_key=True, stored=0, local=0)
        self.stand.hotspot()
        self.stand.identify(MINUTE)
        self.assertEqual(self.stand.frame(MINUTE), number("11"))


class Channel(unittest.TestCase):
    """Channel 1, 5 or 9, whichever the fewest access points heard overlap:
    20 MHz channels overlap up to 3 channels apart."""

    def test_channel_1_when_nothing_is_heard(self):
        self.assertEqual(hotspot_channel([]), 1)

    def test_away_from_a_busy_channel_1(self):
        self.assertEqual(hotspot_channel([1, 1]), 5)

    def test_channel_9_when_1_and_5_are_busy(self):
        self.assertEqual(hotspot_channel([1, 5]), 9)

    def test_an_access_point_counts_against_every_channel_it_overlaps(self):
        # 3 overlaps 1 and 5, 7 overlaps 5 and 9, 12 overlaps 9 only.
        self.assertEqual(hotspot_channel([3, 7, 12]), 1)  # 1, 2 and 2
        # 2 overlaps 1 and 5: 2, 1 and 1, the lowest of the tie.
        self.assertEqual(hotspot_channel([1, 2, 12]), 5)

    def test_channels_13_and_14_leave_9_free(self):
        self.assertEqual(hotspot_channel([1, 5, 13, 14]), 9)

    def test_the_least_busy_when_all_are_busy(self):
        self.assertEqual(hotspot_channel([1, 1, 5, 5, 9]), 9)

    def test_only_1_5_or_9(self):
        for heard in ([1], [6], [11], [1, 5, 9], list(range(1, 14)) * 3):
            self.assertIn(hotspot_channel(heard), (1, 5, 9), heard)


if __name__ == "__main__":
    unittest.main()
