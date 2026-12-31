import random
import unittest
from fractions import Fraction

from recordsite import RecordError, finish


class Plan(unittest.TestCase):
    STEP = 1 / 36

    def shown(self, late, count=400):
        """Pictures shown at 60 Hz, each `late(n)` seconds after it is due."""
        return [max(0, -(-(n * self.STEP + late(n)) * 60 // 1) / 60)
                for n in range(count)]

    def test_steady_pictures_each_get_a_slot(self):
        got = finish.plan(self.shown(lambda n: 0), 0, 400, self.STEP)
        self.assertEqual(got, list(range(400)))

    def test_wandering_lateness_loses_almost_nothing(self):
        rng = random.Random(3)
        drift = [0.0]
        for _ in range(400):
            drift.append(min(max(drift[-1] + rng.uniform(-.004, .004), 0), .04))
        got = finish.plan(self.shown(lambda n: drift[n]), 0, 400, self.STEP)
        self.assertGreater(len(set(got)), 394)
        self.assertLess(max(abs(g - n) for n, g in enumerate(got)), 3)

    def test_a_late_start_is_made_up(self):
        got = finish.plan(self.shown(lambda n: 0.06 if n < 6 else 0.005), 0, 400,
                          self.STEP)
        self.assertEqual(got[60:], list(range(60, 400)))

    def test_pictures_held_for_two_slots_stay_even(self):
        got = finish.plan([n * 2 * self.STEP for n in range(100)], 0, 200, self.STEP)
        self.assertEqual(got, [n // 2 for n in range(200)])

    def test_still_scene_then_motion_does_not_slip(self):
        changes = [0.0] + [2 + n * self.STEP for n in range(50)]
        got = finish.plan(changes, 0, 72 + 50, self.STEP)
        self.assertEqual(got[:71], [0] * 71)
        self.assertEqual(got[75:], list(range(4, 51)))


class Cut(unittest.TestCase):
    def test_spans_lie_between_markers(self):
        covered = [False, True, True, False, False, True, False, True, True]
        self.assertEqual(finish.spans_of(list(range(9)), covered), [(3, 5), (6, 7)])

    def test_no_marker_is_refused(self):
        with self.assertRaises(RecordError):
            finish.spans_of([0, 1], [False, False])

    def test_retimed_stamps_rise(self):
        times = [i / 36 for i in range(200)]
        stamps, slots = finish.retime(times, [(20, 80), (90, 190)],
                                      [times[20], times[90]], Fraction(24), 1.5)
        self.assertEqual(slots, 160)
        self.assertTrue(all(b > a for a, b in zip(stamps, stamps[1:])))

    def test_starts_trust_the_page_only_when_near(self):
        self.assertEqual(finish.starts_of([1.3, 9.0], [1.25, 5.0]), [1.25, 9.0])

    def test_film_rate(self):
        self.assertEqual(finish.film_rate(23.98), Fraction(24000, 1001))
        self.assertEqual(finish.film_rate(24.0), Fraction(24))


class Srt(unittest.TestCase):
    def test_times_and_unfinished_cues(self):
        got = finish.srt([{"start": 3661.5, "end": 3662, "text": "Hi"},
                          {"start": 4000, "end": None, "text": "never closed"}])
        self.assertEqual(got, "1\n01:01:01,500 --> 01:01:02,000\nHi\n\n")


if __name__ == "__main__":
    unittest.main()
