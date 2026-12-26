"""Deterministic tests of the shared clock. No Qt, hooks or real-time waits."""
from math import isclose
import random
import statistics
import unittest

from timing import Rhythm, TaskClock, normalize_task, preview_schedule, schedule, validate_tasks


class TimingTests(unittest.TestCase):
    def test_settings_are_validated_before_any_runtime_change(self):
        self.assertEqual(normalize_task({'max_ms': 0, 'max_clicks': None,
                                         'trigger_mode': 'hold', 'delay_ms': 0,
                                         'smoothness': 'normal'}), {})
        self.assertEqual(normalize_task(dict(trigger_mode='toggle', delay_ms=60_000)),
                         {'trigger_mode': 'toggle', 'delay_ms': 60_000})
        task = dict(burst=2, rest_ms=80, rounds=4, smoothness='slow')
        copied = validate_tasks([task, {}], 'alternate', 7)
        self.assertEqual(copied, [task, {}])
        self.assertIsNot(copied[0], task)
        for invalid in [[], '5', {'maxClicks': 1}, {'max_clicks': -1}, {'max_ms': True},
                        {'max_ms': 86_400_001}, {'smoothness': []}, {'smoothness': 'quick'},
                        {'burst': 3, 'rounds': 2}, {'rounds': 5}, {'rest_ms': 100},
                        {'burst': 1.25}, {'ramp_ms': 60_001}, {'trigger_mode': 'auto'},
                        {'trigger_mode': None}, {'trigger_mode': []}, {'delay_ms': -1},
                        {'delay_ms': True}, {'delay_ms': 2.5}, {'delay_ms': 60_001}]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_task(invalid)
        for bad in [([{}], 'independent', 0), ([{}, {}], 'dual', 0),
                    ([{}, {}], 'alternate', False), ([{}, {}], 'alternate', -1)]:
            with self.assertRaises(ValueError):
                validate_tasks(*bad)

    def test_smoothness_changes_variation_without_moving_the_mean(self):
        changes = []
        for degree in ('slow', 'normal', 'fast'):
            r = Rhythm(random.Random(308), degree)
            seq = [r.sample(8, 12) for _ in range(40_000)]
            self.assertAlmostEqual(statistics.harmonic_mean(seq), 10, delta=.10)
            changes.append(statistics.fmean(abs(a-b) for a, b in zip(seq, seq[1:])))
        self.assertLess(changes[0], changes[1])
        self.assertLess(changes[1], changes[2])

    def test_ramp_changes_only_early_intervals_and_keeps_instant_start(self):
        track = schedule((5, 15), 'smooth', {'ramp_ms': 1000}, rng=random.Random(1))
        self.assertEqual(track[0], 0)
        self.assertAlmostEqual(track[1], .2)
        self.assertTrue(all(1/15 <= b-a <= .20000001 for a, b in zip(track, track[1:])))
        self.assertEqual(schedule((6, 6), 'smooth', {'ramp_ms': 3000}),
                         schedule((6, 6), 'smooth'))

    def test_time_is_half_open_and_last_count_includes_first_output(self):
        fixed = (10, 10)
        self.assertEqual(len(schedule(fixed, 'smooth', {'max_ms': 2000, 'max_clicks': 30})), 20)
        self.assertEqual(schedule(fixed, 'smooth', {'max_clicks': 1}), (0.,))
        self.assertEqual(len(schedule(fixed, 'smooth', {'max_ms': 300})), 3)
        self.assertEqual(len(schedule((100, 100), 'smooth')), 500)
        self.assertEqual(len(schedule((1, 1), 'smooth')), 5)

    def test_start_delay_shifts_first_output_ramp_rest_and_cutoff(self):
        task = dict(trigger_mode='toggle', delay_ms=1200, max_ms=400,
                    burst=2, rounds=2, rest_ms=200)
        actual = schedule((10, 10), 'smooth', task)
        self.assertEqual([round(t, 3) for t in actual], [1.2, 1.3, 1.5])
        self.assertEqual(schedule((5, 10), 'smooth', {'delay_ms': 5000}), ())
        self.assertEqual(schedule((5, 10), 'smooth', {'delay_ms': 4999}), (4.999,))
        shifted = schedule((5, 15), 'smooth', dict(delay_ms=700, ramp_ms=250),
                           rng=random.Random(1))
        self.assertAlmostEqual(shifted[1], .9)
        clock = TaskClock(task, start=10.)
        self.assertTrue(clock.delaying)
        self.assertAlmostEqual(clock.deadline, 11.2)
        self.assertFalse(clock.advance((10, 10), 'smooth', 12., 12.))
        self.assertFalse(clock.delaying)
        self.assertEqual(clock.start, 12.)
        self.assertAlmostEqual(clock.cutoff, 12.4)
        self.assertAlmostEqual(clock.deadline, 12.1)

    def test_delay_reorders_shared_preview_and_alternate_uses_first_task_only(self):
        tracks = [((10, 10), 'smooth', dict(trigger_mode='toggle', delay_ms=400)),
                  ((10, 10), 'smooth', dict(delay_ms=100))]
        self.assertEqual(preview_schedule(tracks, 'independent', 2), ((), (.1, .2)))
        self.assertEqual(preview_schedule(tracks, 'exclusive', 1), ((), (.1,)))
        self.assertEqual(preview_schedule(tracks, 'alternate', 2), ((.4,), (.5,)))

    def test_rest_and_global_task_limits(self):
        task = {'burst': 2, 'rest_ms': 300, 'rounds': 3}
        take = schedule((10, 10), 'uniform', task)
        self.assertEqual([round(t, 3) for t in take], [0, .1, .4, .5, .8, .9])
        self.assertEqual(schedule((10, 10), 'smooth', dict(task, max_clicks=3)), take[:3])
        self.assertEqual(schedule((10, 10), 'smooth', dict(task, max_ms=400)), take[:2])
        short = schedule((100, 100), 'smooth', dict(task, rest_ms=1))
        self.assertTrue(all(isclose(b-a, .01) for a, b in zip(short, short[1:])))

    def test_no_catch_up_and_time_beats_count_at_the_boundary(self):
        clock = TaskClock({'max_ms': 500, 'max_clicks': 2})
        self.assertFalse(clock.advance((10, 10), 'smooth', 0, .31))
        self.assertAlmostEqual(clock.deadline, .41)
        self.assertEqual(clock.advance((10, 10), 'smooth', .41, .5), '时间到限')

    def test_ten_thousand_virtual_deadline_boundaries(self):
        rng = random.Random(114)
        for _ in range(10_000):
            ms = rng.randint(1, 86_400_000)
            start = rng.random() * 100_000
            clock = TaskClock({'max_ms': ms}, start, rng)
            edge = start + ms / 1000
            self.assertFalse(clock.reason(edge - .000001))
            self.assertEqual(clock.reason(edge), '时间到限')
            self.assertEqual(clock.reason(edge + .000001), '时间到限')

    def test_two_track_preview_modes_and_seed_replay(self):
        tracks = [((10, 10), 'smooth', {'max_clicks': 5}), ((6, 6), 'uniform', {})]
        left, right = preview_schedule(tracks, 'alternate')
        self.assertEqual([round(t, 2) for t in left], [0., .2, .4])
        self.assertEqual([round(t, 2) for t in right], [.1, .3])
        self.assertEqual(preview_schedule(tracks, 'exclusive', 1), ((), (0.,)))
        self.assertEqual(preview_schedule(tracks, 'independent', 1), ((0.,), ()))
        self.assertEqual(preview_schedule(tracks, 'alternate', 2), ((0.,), (.1,)))
        tracks = [((8, 12), 'smooth', {}), ((3, 10), 'uniform', {'max_ms': 2500})]
        self.assertEqual(preview_schedule(tracks, seed=92), preview_schedule(tracks, seed=92))
        self.assertNotEqual(preview_schedule(tracks, seed=92), preview_schedule(tracks, seed=93))
