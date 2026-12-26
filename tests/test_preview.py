"""Exercise the preview clock and offscreen rendering without waiting five seconds."""
import os
import unittest
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from click_engine import Channel
from preview import Preview, _schedule


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.created_app = QApplication.instance() is None
        cls.app = QApplication.instance() or QApplication(['preview-test'])

    @classmethod
    def tearDownClass(cls):
        if cls.created_app:
            cls.app.shutdown()

    def setUp(self):
        self.channels = [Channel('left', rates=(6, 6)), Channel('right', rates=(100, 100))]
        self.preview = Preview(self.channels)
        self.addCleanup(self.preview.close)
        self.clock = self.enterContext(patch('preview.perf_counter', return_value=100.))

    def test_five_seconds_and_replay_use_copied_settings(self):
        self.channels[0].rates = (50, 50)
        self.channels[1].button = 'middle'
        view = self.preview
        finished = QSignalSpy(view.finished)
        view.start()
        self.assertTrue(view.running)
        self.assertEqual(view._stats(0), ('1 次', '— CPS'))
        self.clock.return_value = 105.1
        view._advance()
        self.assertFalse(view.running)
        self.assertEqual(view._stats(0), ('30 次', '6.0 CPS'))
        self.assertEqual(view._stats(1), ('500 次', '100.0 CPS'))
        self.assertIn('右键', view.accessibleDescription())
        view.stop()
        self.assertEqual(finished.count(), 1)
        view.start()
        self.assertEqual(view._stats(1), ('1 次', '— CPS'))
        self.assertTrue(all(c.run is None and c.count == 0 for c in self.channels))

    def test_stop_freezes_both_tracks_even_between_ticks(self):
        view = self.preview
        finished = QSignalSpy(view.finished)
        view.start()
        self.clock.return_value = 101.125
        view.stop()
        self.clock.return_value = 108.
        view._advance()
        self.assertEqual(finished.count(), 1)
        self.assertEqual(view._stats(0), ('7 次', '6.0 CPS'))
        self.assertEqual(view._stats(1), ('113 次', '100.0 CPS'))

    def test_low_motion_and_hidden_widget_do_not_keep_animating(self):
        view = self.preview
        view.show()
        with patch('glass.motion_enabled', return_value=False):
            view.start()
        self.assertFalse(view._motion)
        for width in (320, 370, 390):
            view.resize(width, view.height())
            self.assertFalse(view.grab().isNull())
        view.hide()
        self.assertFalse(view.running)

    def test_random_tracks_follow_their_own_interval_limits(self):
        for mode in ('smooth', 'uniform'):
            times = _schedule((8, 12), mode)
            self.assertEqual(times[0], 0.)
            self.assertLess(times[-1], 5.)
            self.assertGreaterEqual(times[-1], 5 - 1/8)
            self.assertTrue(all(1/12 <= b-a <= 1/8 for a, b in zip(times, times[1:])))

    def test_replay_comparison_and_resampling_keep_original_settings(self):
        ch = self.channels[0]
        ch.mode, ch.rates = 'uniform', (8, 12)
        ch.task = {'smoothness': 'slow', 'ramp_ms': 500}
        view = Preview(self.channels)
        self.addCleanup(view.close)
        with patch('preview.SystemRandom') as random_source:
            random_source.return_value.getrandbits.side_effect = [12, 68]
            view.start()
            first = view._times
            view.start(False, 'smooth')
            self.assertNotEqual(view._times, first)
            view.start(False, 'fixed')
            self.assertEqual(len(view._times[0]), 50)
            self.assertAlmostEqual(view._times[0][1], .1)
            view.start(False, 'current')
            self.assertEqual(view._times, first)
            view.start()
            self.assertNotEqual(view._times, first)
        self.assertEqual((ch.rates, ch.mode, ch.task),
                         ((8, 12), 'uniform', {'smoothness': 'slow', 'ramp_ms': 500}))

    def test_alternate_subset_uses_own_first_and_last_timestamp(self):
        self.channels[0].task = {'max_clicks': 5}
        view = Preview(self.channels, 'alternate', 9)
        self.addCleanup(view.close)
        self.channels[0].task.clear()
        view.start()
        self.assertEqual(view._stats(1), ('0 次', '— CPS'))
        self.clock.return_value = 105.
        view._advance()
        self.assertEqual(view._stats(0), ('3 次', '3.0 CPS'))
        self.assertEqual(view._stats(1), ('2 次', '3.0 CPS'))

    def test_shared_quota_and_exclusive_preview(self):
        for mode, expected in [('independent', (1, 2)), ('exclusive', (0, 3))]:
            view = Preview(self.channels, mode, 3)
            self.addCleanup(view.close)
            view.start()
            self.assertEqual(tuple(map(len, view._times)), expected)
