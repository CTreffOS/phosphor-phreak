import random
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


MS = 1000
# Manager time = local time + OFFSET for a stand whose crystal is exact.
OFFSET = START - 7 * SECOND


def exchange(stand, t1, up, down, offset=OFFSET, new_connection=False):
    """One poll sent at local `t1`: `up` and `down` µs on the way, 1 ms at the Manager.

    Returns t4, local.
    """
    t2 = t1 + offset + up
    t3 = t2 + MS
    t4 = t1 + up + MS + down
    stand.time_sample(t1, t2, t3, t4, new_connection)
    return t4


class ClockFilter(unittest.TestCase):
    def setUp(self):
        self.stand = Stand(MAC)

    def assertInStep(self, local, within=0):
        self.assertLessEqual(abs(self.stand.manager_time(local) - (local + OFFSET)), within)

    def test_the_sample_with_the_smallest_round_trip_of_the_last_8_wins(self):
        # 40 ms all on the way up reads 20 ms late; 10 ms evenly split is exact.
        exchange(self.stand, 1 * SECOND, up=40 * MS, down=0)
        t4 = exchange(self.stand, 6 * SECOND, up=5 * MS, down=5 * MS)
        self.assertInStep(t4)
        # 18 ms all one way is within 2x the minimum but not better than it.
        t4 = exchange(self.stand, 11 * SECOND, up=18 * MS, down=0)
        self.assertInStep(t4)

    def test_only_the_last_8_samples_count(self):
        exchange(self.stand, 1 * SECOND, up=5 * MS, down=5 * MS)
        for i in range(8):
            t4 = exchange(self.stand, (6 + 5 * i) * SECOND, up=16 * MS, down=0)
        # The exact sample has aged out; the best of the slower ones reads 8 ms late.
        self.assertEqual(self.stand.manager_time(t4) - (t4 + OFFSET), 8 * MS)

    def test_a_round_trip_over_200_ms_is_dropped(self):
        exchange(self.stand, 1 * SECOND, up=5 * MS, down=5 * MS)
        # After 8 of them, a slow sample would be the best left; none enters the window.
        for i in range(8):
            t4 = exchange(self.stand, (6 + 5 * i) * SECOND, up=150 * MS, down=60 * MS)
        self.assertInStep(t4)

    def test_a_negative_round_trip_is_dropped(self):
        t4 = exchange(self.stand, 1 * SECOND, up=5 * MS, down=5 * MS)
        # The Manager claims to have taken longer than the whole exchange.
        self.stand.time_sample(t4, t4 + OFFSET + SECOND, t4 + OFFSET + 3 * SECOND, t4 + MS)
        self.assertInStep(t4)

    def test_the_first_sample_over_a_new_connection_is_dropped(self):
        exchange(self.stand, 1 * SECOND, up=0, down=0, offset=OFFSET + SECOND,
                 new_connection=True)
        t4 = exchange(self.stand, 6 * SECOND, up=5 * MS, down=5 * MS)
        self.assertInStep(t4)


class Crystal:
    """A stand whose timer runs `ppm` fast and read `boot` at true time 0.

    True time is Manager time minus START; the Manager's clock is exact.
    """

    def __init__(self, ppm, boot=3 * SECOND, mac=MAC):
        self.stand = Stand(mac)
        self.ppm = ppm
        self.boot = boot

    def local(self, true):
        return self.boot + round(true * (1 + self.ppm / 1e6))

    def poll(self, true, up=5 * MS, down=5 * MS, new_connection=False):
        """A poll sent at true time `true`, taking `up` and `down` µs on the way."""
        t2 = START + true + up
        t4 = self.local(true + up + MS + down)
        self.stand.time_sample(self.local(true), t2, t2 + MS, t4, new_connection)

    def error(self, true):
        """How far the stand's Manager time is off at true time `true`, µs."""
        return self.stand.manager_time(self.local(true)) - (START + true)


MINUTE = 60 * SECOND


class FrequencyFit(unittest.TestCase):
    def polled_for(self, crystal, minutes):
        for true in range(0, minutes * MINUTE + 1, 5 * SECOND):
            crystal.poll(true)
        return minutes * MINUTE

    def test_the_crystal_error_is_fitted_and_reported(self):
        crystal = Crystal(ppm=40)
        self.polled_for(crystal, 10)
        self.assertAlmostEqual(crystal.stand.poll_fields().clock_ppb, 40_000, delta=500)

    def test_the_clock_stays_in_step_without_samples(self):
        crystal = Crystal(ppm=-65)
        last = self.polled_for(crystal, 10)
        # Uncorrected, 65 ppm is 234 ms an hour.
        self.assertLess(abs(crystal.error(last + 60 * MINUTE)), 5 * MS)

    def test_the_fit_is_capped_at_100_ppm(self):
        for ppm in (300, -300):
            with self.subTest(ppm=ppm):
                crystal = Crystal(ppm=ppm)
                self.polled_for(crystal, 10)
                self.assertEqual(crystal.stand.poll_fields().clock_ppb, 100_000 * ppm // 300)

    def test_a_slow_sample_does_not_skew_the_fit(self):
        crystal = Crystal(ppm=20)
        for true in range(0, 10 * MINUTE + 1, 5 * SECOND):
            crystal.poll(true)
            if true > 5 * MINUTE:
                # Waiting 25 ms on the way back: 3x the minimum, reading 12.5 ms early.
                crystal.poll(true + 2 * SECOND, down=30 * MS)
        self.assertAlmostEqual(crystal.stand.poll_fields().clock_ppb, 20_000, delta=500)


class Correction(unittest.TestCase):
    """A stand playing a solid show: every frame is the same, so only the fade shows."""

    def setUp(self):
        self.crystal = Crystal(ppm=0)
        self.stand = self.crystal.stand
        self.stand.level(100)
        solid = [cue("Solid", 6, "ff000040")]
        place = {"id": 1, "x": 0.5, "y": 0, "active": True, "device": MAC}
        self.assertTrue(self.stand.release(image([place], solid, 1), START, 0))
        self.full = [(0, 0xFF, 0, 0x40)] * 12

    def poll(self, true, **delays):
        self.crystal.poll(true, **delays)
        return self.crystal.local(true + 2 * delays.get("up", 5 * MS) + MS)

    def test_an_error_under_125_ms_is_slewed_at_1_6_percent(self):
        # 190 ms all on the way up reads 95 ms late; the next, exact poll finds it.
        self.poll(1 * SECOND, up=190 * MS, down=0)
        t4 = self.poll(6 * SECOND)
        before = self.stand.manager_time(t4)

        # No jump: the show runs 1.6 % slow until the 95 ms are gone, 5.94 s later.
        self.assertEqual(self.stand.manager_time(t4 + SECOND) - before, SECOND - 16 * MS)
        self.assertEqual(self.crystal.error(6 * SECOND + 11 * MS + 5937500), 0)
        self.assertEqual(self.crystal.error(6 * SECOND + 11 * MS + 7 * SECOND), 0)
        self.assertEqual(self.stand.frame(t4 + SECOND), self.full)

    def test_a_larger_error_steps_with_the_seek_fade(self):
        self.poll(1 * SECOND)
        # The Manager's clock was stepped 200 ms forward.
        crystal = self.crystal
        t2 = START + 6 * SECOND + 2 * MS + 200 * MS
        t4 = crystal.local(6 * SECOND + 5 * MS)
        self.stand.time_sample(crystal.local(6 * SECOND), t2, t2 + MS, t4)

        # The old clock fades out over 150 ms, then the new one fades in.
        self.assertEqual(self.stand.manager_time(t4 + 100 * MS) - (t4 + 100 * MS), offset_of(crystal))
        self.assertEqual(self.stand.frame(t4 + 75 * MS), [(0, 0x7F, 0, 0x20)] * 12)
        self.assertEqual(self.stand.frame(t4 + 150 * MS), [(0, 0, 0, 0)] * 12)
        self.assertEqual(
            self.stand.manager_time(t4 + 150 * MS) - (t4 + 150 * MS), offset_of(crystal) + 200 * MS
        )
        self.assertEqual(self.stand.frame(t4 + 450 * MS), self.full)

    def test_a_stand_playing_on_its_own_clock_steps_into_place_with_the_fade(self):
        t4 = self.poll(1 * SECOND)

        self.assertEqual(self.stand.frame(t4 + 75 * MS), [(0, 0x7F, 0, 0x20)] * 12)
        self.assertEqual(self.crystal.error(1 * SECOND + 11 * MS + 150 * MS), 0)

    def test_a_stand_that_plays_nothing_steps_at_once(self):
        self.stand.stop()
        self.poll(1 * SECOND)
        t2 = START + 6 * SECOND + 2 * MS + 200 * MS
        t4 = self.crystal.local(6 * SECOND + 5 * MS)
        self.stand.time_sample(self.crystal.local(6 * SECOND), t2, t2 + MS, t4)

        self.assertEqual(self.stand.manager_time(t4) - t4, offset_of(self.crystal) + 200 * MS)


class FrameGrid(unittest.TestCase):
    def test_the_next_frame_falls_on_a_25_ms_step_of_manager_time(self):
        crystal = Crystal(ppm=80, boot=3 * SECOND + 7_321)
        for true in range(0, 3 * MINUTE + 1, 5 * SECOND):
            crystal.poll(true)
        local = crystal.local(3 * MINUTE + 1 * SECOND + 3_456)

        at = crystal.stand.next_frame(local)

        self.assertGreater(at, local)
        self.assertLessEqual(at - local, 25 * MS + 10)
        manager = crystal.stand.manager_time(at)
        self.assertLessEqual(min(manager % (25 * MS), -manager % (25 * MS)), 1)


class Room(unittest.TestCase):
    """Several stands polling over a jittery network keep in step with each other."""

    def test_frames_agree_within_10_ms_through_jitter_and_an_outage(self):
        rng = random.Random(40)
        crystals = [
            Crystal(ppm=ppm, boot=boot, mac=f"b81f3f2d95{i:02x}")
            for i, (ppm, boot) in enumerate(
                [(-60, 2 * SECOND), (-10, 41 * SECOND), (35, 7_654_321), (90, 600 * SECOND)]
            )
        ]
        for crystal in crystals:
            crystal.stand.release(release(), START, 0)

        def delay():
            # Mostly 4-20 ms each way; one in ten waits up to 150 ms in a queue.
            return rng.randint(2, 10) * MS + (rng.randint(0, 150) * MS if rng.random() < 0.1 else 0)

        spread = []
        polling = [(0, 20 * MINUTE), (50 * MINUTE, 55 * MINUTE)]  # 30 min outage between
        for true in range(0, 55 * MINUTE, SECOND):
            for crystal in crystals:
                if any(a <= true < b for a, b in polling) and true % (5 * SECOND) == 0:
                    crystal.poll(true + rng.randint(0, 900) * MS, up=delay(), down=delay(),
                                 new_connection=true in (0, 50 * MINUTE))
            if true < MINUTE:
                continue  # stepping into place
            # When each stand shows its next frame, in true time.
            shown = [
                (c.stand.next_frame(c.local(true)) - c.boot) / (1 + c.ppm / 1e6) for c in crystals
            ]
            # Frames come every 25 ms: compare each with the first, to the nearest frame.
            apart = [(t - shown[0] + 12.5 * MS) % (25 * MS) - 12.5 * MS for t in shown]
            spread.append(max(apart) - min(apart))
        self.assertLess(max(spread), 10 * MS)


def offset_of(crystal):
    """Manager − local time for an exact crystal."""
    return START - crystal.boot


if __name__ == "__main__":
    unittest.main()
