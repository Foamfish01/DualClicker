"""Run with python -m unittest discover -s tests. No real input is sent."""
import random
import statistics
import threading
import time
import unittest

from click_engine import Engine, Rhythm, limits
from settings import engine_data, load_engine


X1 = dict(kind='mouse', button='x1', label='鼠标侧键1')
X2 = dict(kind='mouse', button='x2', label='鼠标侧键2')
ESC = dict(kind='key', key='esc', label='Esc')
KEY = dict(kind='key', char='a', label='A')
MASTER = dict(kind='key', key='left', label='←')


class RateTests(unittest.TestCase):
    def test_range(self):
        self.assertEqual(limits(1000, -3), (1., 100.))
        self.assertEqual(limits('nan', None), (20., 30.))
        self.assertEqual(limits(24.25, 20.25), (20.25, 24.25))
        sampler = Rhythm(random.Random(19))
        for lo, hi in [(1, 100), (1, 1), (100, 100), (22.2, 22.2)]:
            self.assertTrue(all(lo <= sampler.sample(lo, hi) <= hi for _ in range(1000)))

    def test_smoothness_and_rate(self):
        for low, high in [(1, 100), (20, 24), (21, 24)]:
            results = {}
            for mode in ['smooth', 'uniform']:
                sampler = Rhythm(random.Random(308))
                seq = [sampler.sample(low, high, mode) for _ in range(100000)]
                mean_rate = statistics.harmonic_mean(seq)
                delta = statistics.fmean(abs(a-b) for a,b in zip(seq, seq[1:]))
                results[mode] = mean_rate, delta
            self.assertAlmostEqual(results['smooth'][0], (low+high)/2, delta=(high-low)*.01)
            self.assertLess(results['smooth'][1], results['uniform'][1]*.6)


class InputTests(unittest.TestCase):
    def setUp(self):
        self.times = []
        self.clicked = threading.Event()
        def click(button):
            self.times.append((button, time.perf_counter()))
            self.clicked.set()
        self.engine = e = Engine(click)
        self.addCleanup(e.shutdown)
        e.bind(0, X1)
        e.bind(1, X2)
        e.bind(2, MASTER)
        e.toggle()
        self.left, self.right = e.channels

    def test_instant_start_release_and_repress(self):
        self.left.rates = (1, 1)
        e = self.engine
        for i in range(15):
            self.clicked.clear()
            e.input(X1, True)
            self.assertTrue(self.clicked.wait(.3))
            e.input(X1, False)
        e.shutdown()
        self.assertFalse(e._threads)
        self.assertEqual(len(self.times), 15)
        self.assertIsNone(self.left.cps)

    def test_repeat_escape_and_two_channels(self):
        e = self.engine
        e.input(X1, True)
        e.input(X2, True)
        time.sleep(.18)
        self.assertEqual({b for b, _ in self.times}, {'left','right'})
        self.assertGreater(self.left.cps, 0)
        e.input(ESC, True)
        e.input(ESC, False)
        e.input(X1, True)
        self.assertIsNone(self.left.run)
        self.assertIsNone(self.right.run)
        e.input(X1, False)
        e.input(X1, True)
        self.assertIsNotNone(self.left.run)
        e.stop_all()
        e.input(X1, True)
        self.assertIsNone(self.left.run)

    def test_capture_suspension_and_conflicts(self):
        e = self.engine
        self.assertTrue(e.bind(1, X1))
        self.assertTrue(e.bind(1, MASTER))
        self.assertTrue(e.bind(0, dict(kind='mouse',button='left')))
        e.begin_capture(1)
        e.input(ESC, True)
        self.assertEqual(self.right.trigger, X2)
        e.begin_capture(1)
        e.input(KEY, True)
        self.assertEqual(self.right.trigger, KEY)
        self.assertIsNone(self.right.run)
        e.input(KEY, False)
        e.suspend(True)
        e.input(KEY, True)
        self.assertIsNone(self.right.run)

    def test_master_edge_and_release_with_shift_change(self):
        e = self.engine
        e.input(MASTER, True)
        e.input(MASTER, True)
        self.assertFalse(e.enabled)
        e.input(MASTER, False)
        e.input(MASTER, True)
        self.assertTrue(e.enabled)
        e.bind(0, KEY)
        e.input(KEY, True, ('vk', 65))
        e.input(dict(KEY, char='A'), False, ('vk', 65))
        self.assertIsNone(self.left.run)

    def test_rebind_does_not_leave_a_stuck_channel(self):
        e = self.engine
        e.input(X1, True)
        e.bind(0, KEY)
        e.input(KEY, True)
        e.input(KEY, False)
        self.assertIsNone(self.left.run)
        e.input(X1, False)

    def test_no_burst_after_interruption(self):
        def slow(button):
            self.times.append(time.perf_counter())
            if len(self.times) == 1:
                time.sleep(.08)
        self.engine.click = slow
        self.left.rates = (50, 50)
        self.engine.input(X1, True)
        time.sleep(.23)
        self.engine.stop_all()
        self.assertGreater(len(self.times), 2)
        self.assertGreater(self.times[1]-self.times[0], .093)
        self.assertGreater(min(b-a for a,b in zip(self.times,self.times[1:])), .013)

    def test_config_round_trip(self):
        data = engine_data(self.engine)
        data['channels'][0].pop('mode')
        data['channels'][1]['mode'] = 'uniform'
        load_engine(self.engine, data)
        self.assertEqual(self.left.mode, 'smooth')
        self.assertEqual(self.right.mode, 'uniform')
        self.assertEqual(self.engine.master, MASTER)
        self.assertEqual(self.right.trigger['button'], 'x2')
