"""No real input, no application storage, and no host data in exported reports."""
import os
from pathlib import Path
import tempfile
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import glass
from click_engine import Engine
from diagnostics import Diagnostics, _p95, _save_text


class DiagnosticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.created_app = QApplication.instance() is None
        cls.app = QApplication.instance() or QApplication(['diagnostic-test'])

    @classmethod
    def tearDownClass(cls):
        if cls.created_app:
            cls.app.shutdown()

    def setUp(self):
        self.outputs = []
        engine = Engine(self.outputs.append)
        self.addCleanup(engine.shutdown)
        engine.channels[0].count = 7429
        engine.channels[0].run_count = 7
        engine.channels[1].count = 18
        engine.channels[0].trigger = dict(kind='key', key='f6', label='PRIVATE_TRIGGER')
        self.owner = SimpleNamespace(engine=engine, home=Path('PRIVATE_PATH'), test=True,
                                     save_result='PRIVATE_STATUS', current_profile='PRIVATE_PROFILE')
        self.view = Diagnostics(self.owner)
        self.addCleanup(self.view.close)
        self.view.resize(456, 320)
        self.view.show()
        self.app.processEvents()

    def test_local_comparison_has_samples_and_leaves_live_engine_alone(self):
        self.assertEqual(_p95(list(range(1, 101))), 95)
        self.view.start(seconds=.35)
        timeout = monotonic() + 4.
        while self.view._trial is not None and monotonic() < timeout:
            QTest.qWait(20)
        self.assertIsNotNone(self.view._result)
        self.assertGreater(len(self.view._elapsed), 0)
        self.assertFalse(self.view._timer.isActive())
        self.assertTrue(self.view.export.isEnabled())
        self.assertEqual(self.outputs, [])
        self.assertFalse(self.owner.engine.enabled)
        self.assertEqual(self.owner.engine.channels[0].count, 7429)
        self.assertIn('P95', self.view.report())
        self.assertNotIn('PRIVATE', self.view.report())

    def test_hiding_stops_the_test_and_stale_results_cannot_replace_new_ones(self):
        self.view.start()
        previous = self.view._trial
        self.view.hide()
        self.assertTrue(previous.cancel.is_set())
        self.assertIsNone(self.view._trial)
        self.assertFalse(self.view._timer.isActive())
        self.view.show()
        self.view.start()
        previous.results.put(((1, 2), (3, 4)))
        self.view._poll()
        self.assertIsNone(self.view._result)
        self.view.stop()

    def test_counts_are_local_and_clearing_one_preserves_current_task(self):
        self.view.clear_count(0)
        self.assertEqual([c.count for c in self.owner.engine.channels], [0, 18])
        self.assertEqual(self.owner.engine.channels[0].run_count, 7)
        self.view.clear_count(None)
        self.assertFalse(self.view.clear.isEnabled())

    def test_export_is_editable_and_private_by_default(self):
        with patch.object(glass, 'DARK', True), patch.object(glass, 'REDUCED', True), \
                patch.object(glass, 'QUALITY', 'balanced'):
            self.view.refresh()
            report = self.view.report()
            self.assertIn('深色', report)
            self.assertIn('均衡', report)
            self.assertIn('低动态', report)
            self.assertNotIn('PRIVATE', report)
            self.assertNotIn('7429', report)
            self.assertFalse(self.view.grab().isNull())
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder).resolve() / 'report.txt'
            _save_text(target, '仅保留这一行')
            self.assertEqual(target.read_text(encoding='utf-8'), '仅保留这一行')
            with self.assertRaises(ValueError):
                _save_text(target.with_suffix('.json'), report)
