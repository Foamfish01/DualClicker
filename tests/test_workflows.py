"""Real Qt workflows, synthetic presses and output, private temporary storage."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QEvent, QPoint, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import glass
from auto_clicker import ClickerApp, application
from hud_options import HudOptions
from settings import engine_data, load_session, read_json

F6 = dict(kind='key', key='f6', label='F6')
F7 = dict(kind='key', key='f7', label='F7')


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.created_app = QApplication.instance() is None
        cls.app = QApplication.instance() or application()

    @classmethod
    def tearDownClass(cls):
        if cls.created_app:
            cls.app.shutdown()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.prefs = self.home / 'preferences.v2.json'
        self.win = ClickerApp(self.home, test=True)
        self.engine = self.win.engine
        self.sent = []
        self.engine.click = self.sent.append
        self.win.show()
        self.app.processEvents()

    def tearDown(self):
        if self.win.dialog:
            self.win.dialog.reject()
        self.win.quit_app()
        self.win.hide()
        self.win.hud.deleteLater()
        self.win.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def wait_until(self, ready):
        deadline = monotonic() + 2
        while not ready() and monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(ready())

    def test_tasks_commit_alternate_and_stop_at_quota(self):
        w, engine = self.win, self.engine
        engine.bind(0, F6)
        engine.bind(1, F7)
        w.open_settings(channel=1)
        dlg = w.dialog
        tasks = dlg.tasks
        self.assertTrue(engine.blocked)
        self.assertEqual(tasks.channel.currentIndex(), 1)
        tasks.fields[1]['max_clicks'].setValue(8)
        tasks.link.setCurrentIndex(tasks.link.findData('alternate'))
        self.assertFalse(tasks.channel.isEnabled())
        self.assertEqual(tasks.channel.currentIndex(), 0)
        tasks.fields[0]['max_clicks'].setValue(3)
        tasks.fields[0]['max_ms'].setValue(4.125)
        tasks.shared.setValue(5)
        self.assertEqual(engine.link_mode, 'independent')
        self.assertTrue(dlg.commit())
        self.assertIsNone(w.dialog)
        self.assertFalse(engine.blocked)
        saved = load_session(self.home)
        self.assertEqual(saved['link_mode'], 'alternate')
        self.assertEqual(saved['shared_limit'], 5)
        self.assertEqual(saved['channels'][0]['task']['max_ms'], 4125)
        self.assertEqual(saved['channels'][1]['task']['max_clicks'], 8)
        w.toggle.click()
        engine.input(F7, True)
        self.assertIsNone(engine.channels[1].run)
        engine.input(F7, False)
        engine.input(F6, True)
        self.wait_until(lambda: all(c.run is None for c in engine.channels))
        self.assertEqual(self.sent, ['left', 'right', 'left'])
        engine.input(F6, False)

    def test_bad_task_keeps_edits_open_and_does_not_mutate_engine(self):
        w = self.win
        before = engine_data(self.engine)
        w.settings_button.click()
        dlg = w.dialog
        dlg.tasks.fields[0]['max_clicks'].setValue(7)
        dlg.tasks.fields[1]['rounds'].setValue(2)
        self.assertFalse(dlg.commit())
        self.assertIs(w.dialog, dlg)
        self.assertTrue(dlg.error.text())
        self.assertTrue(self.engine.blocked)
        self.assertEqual(engine_data(self.engine), before)
        dlg.reject()
        self.assertFalse(self.engine.blocked)
        self.assertEqual(engine_data(self.engine), before)

    def test_cancel_reverts_live_theme_quality_and_hud(self):
        w = self.win
        w.set_appearance(theme='light', quality='balanced')
        before = self.prefs.read_bytes()
        hud = w.hud.preferences()
        w.open_settings(page=1)
        dlg = w.dialog
        dlg.theme.setCurrentIndex(dlg.theme.findData('dark'))
        dlg.quality.setCurrentIndex(dlg.quality.findData('flat'))
        self.assertTrue(glass.DARK)
        self.assertEqual(glass.QUALITY, 'flat')
        dlg.back.click()
        dlg.entries[2].click()
        density = dlg.findChild(HudOptions).density
        density.setCurrentIndex((density.currentIndex()+1) % density.count())
        self.assertNotEqual(hud, w.hud.preferences())
        self.assertEqual(self.prefs.read_bytes(), before)
        dlg.reject()
        self.assertFalse(glass.DARK)
        self.assertEqual(glass.QUALITY, 'balanced')
        self.assertEqual(w.hud.preferences(), hud)
        self.assertEqual(self.prefs.read_bytes(), before)

    def test_quick_theme_changes_save_immediately(self):
        w = self.win
        w.quick.show_at(QPoint(180, 100))
        menu = w.quick.menu
        picker = next(a for a in menu.actions() if a.text() == '主题')
        for theme in ('dark', 'light', 'system'):
            with self.subTest(theme=theme):
                w.quick.more.click()
                menu.setActiveAction(picker)
                QTest.keyClick(menu, Qt.Key_Right)
                self.assertTrue(picker.menu().isVisible())
                picker.menu().setActiveAction(w.quick.modes[theme])
                QTest.keyClick(picker.menu(), Qt.Key_Return)
                self.assertFalse(menu.isVisible() or self.engine.blocked)
                self.assertTrue(w.quick.isVisible())
                if theme != 'system':
                    self.assertEqual(glass.DARK, theme == 'dark')
                self.assertTrue(w.quick.modes[theme].isChecked())
                self.assertEqual(sum(x.isChecked() for x in w.quick.modes.values()), 1)
                self.assertEqual(read_json(self.prefs, {})['theme'], theme)
                self.assertIsNone(w.dialog)

    def test_tray_keeps_status_contextual_and_more_keyboard_accessible(self):
        w = self.win
        panel = w.quick
        panel.show_at(QPoint(180, 100))
        self.assertFalse(panel.badge.isVisible())
        self.assertTrue(all(not lane.last[2] for lane in panel.lanes))
        self.engine.bind(0, F6)
        self.engine.configure_tasks([dict(delay_ms=60_000), {}])
        w.refresh()
        self.assertFalse(panel.badge.isVisible())
        self.assertEqual(panel.lanes[0].last[1], 'F6')
        panel.toggle.click()
        self.assertFalse(panel.badge.isVisible())
        self.engine.input(F6, True)
        w.refresh()
        self.assertTrue(panel.badge.isVisible())
        self.assertEqual(panel.badge.state[0], '倒计时')
        self.assertTrue(panel.lanes[0].last[2].endswith(' s 后开始'))
        self.engine.input(F6, False)
        w.refresh()
        self.assertFalse(panel.badge.isVisible())
        QTest.keyClick(panel.more, Qt.Key_Space)
        self.assertTrue(panel.menu.isVisible())
        self.assertTrue(self.engine.blocked)
        self.assertEqual([a.text() for a in panel.menu.actions() if not a.isSeparator()],
                         ['迷你窗', '找回悬浮窗', '主题', '设置', '退出'])
        QTest.keyClick(panel.menu, Qt.Key_Escape)
        self.assertFalse(panel.menu.isVisible())
        self.assertFalse(self.engine.blocked)
        self.assertTrue(panel.isVisible())
        QTest.keyClick(panel, Qt.Key_Escape)
        self.assertFalse(panel.isVisible())

    def test_mini_commits_and_saves_normal_window_geometry(self):
        w = self.win
        size = w.size()
        w.settings_button.click()
        w.dialog.tasks.fields[0]['max_clicks'].setValue(11)
        w.dialog.mini.click()
        self.assertIsNone(w.dialog)
        self.assertTrue(w.mini)
        self.assertFalse(w.body.isVisible())
        self.assertTrue(w.expand_button.isVisible())
        self.assertLess(w.height(), size.height())
        w.save_session()
        data = load_session(self.home)
        self.assertEqual(data['channels'][0]['task']['max_clicks'], 11)
        self.assertEqual((data['window']['w'], data['window']['h']),
                         (size.width(), size.height()))
        w.expand_button.click()
        self.assertFalse(w.mini)
        self.assertTrue(w.body.isVisible())
        self.assertEqual(w.size(), size)

    def test_backup_requires_confirmation_and_restores_disarmed(self):
        w = self.win
        self.engine.bind(0, F6)
        w.panels[0].set_rates(5, 15)
        w.save_session()
        w.panels[0].set_rates(31, 42)
        w.save_session()
        w.toggle.click()
        w.open_settings(page=3)
        QTimer.singleShot(0, lambda: self.app.activeModalWidget().reject())
        w.dialog.recover()
        self.assertIsNotNone(w.dialog)
        self.assertEqual(self.engine.channels[0].rates, (31, 42))
        self.assertEqual(load_session(self.home)['channels'][0]['cps_low'], 31)
        QTimer.singleShot(0, lambda: self.app.activeModalWidget().accept())
        w.dialog.recover()
        self.assertIsNone(w.dialog)
        self.assertFalse(self.engine.enabled)
        self.assertEqual(self.engine.channels[0].rates, (5, 15))
        self.assertEqual(load_session(self.home)['channels'][0]['cps_low'], 5)

    def test_conflict_is_only_swapped_after_explicit_acceptance(self):
        w, engine = self.win, self.engine
        engine.bind(0, F6)
        engine.bind(1, F7)
        for accept in (False, True):
            w.panels[0].bind.click()
            engine.input(F7, True)
            engine.input(F7, False)
            w.refresh()
            self.assertTrue(w.dialog.exchange.isVisible())
            self.assertEqual([c.trigger for c in engine.channels], [F6, F7])
            if accept:
                w.dialog.exchange.click()
            else:
                w.dialog.reject()
            self.assertIsNone(w.dialog)
            self.assertFalse(engine.blocked)
        self.assertEqual([c.trigger for c in engine.channels], [F7, F6])
        self.assertEqual([panel.bind.text() for panel in w.panels], ['F7', 'F6'])
        self.assertEqual(self.sent, [])

    def test_history_stops_current_run_and_never_replays_it(self):
        w, engine = self.win, self.engine
        engine.bind(0, F6)
        w.checkpoint()
        previous = engine_data(engine)
        w.panels[0].set_rates(6.5, 7.5)
        w.checkpoint()
        edited = engine_data(engine)
        self.assertNotEqual(previous, edited)
        w.setFocus()
        w.toggle.click()
        engine.input(F6, True)
        self.wait_until(lambda: bool(self.sent))
        w.undo()
        self.assertFalse(engine.enabled)
        self.assertEqual(engine_data(engine), previous)
        self.assertIsNone(engine.channels[0].run)
        w.redo()
        self.assertEqual(engine_data(engine), edited)
        self.assertFalse(engine.enabled)
        w.toggle.click()
        engine.input(F6, True)
        self.assertIsNone(engine.channels[0].run)
        engine.input(F6, False)
        engine.input(F6, True)
        self.assertIsNotNone(engine.channels[0].run)
        engine.input(F6, False)

    @patch('targets.allowed', return_value=True)
    @patch('targets.foreground_path')
    def test_target_change_stops_both_lanes_until_fresh_press(self, foreground, allowed):
        w, engine = self.win, self.engine
        target = r'C:\Synthetic\Sample.exe'
        engine.bind(0, F6)
        engine.bind(1, F7)
        w.open_settings(page=3)
        w.dialog.restrict.setChecked(True)
        self.assertFalse(w.dialog.commit())
        w.dialog.set_path(target)
        self.assertTrue(w.dialog.commit())
        self.assertEqual(w.target, target)
        engine.output_allowed = w.can_output
        w.toggle.click()
        for trigger in (F6, F7):
            engine.input(trigger, True)
        self.wait_until(lambda: {'left', 'right'} <= set(self.sent))
        allowed.assert_called_with(target)
        foreground.return_value = r'C:\Other\Sample.exe'
        w.check_target()
        self.assertTrue(all(c.run is None for c in engine.channels))
        foreground.return_value = target
        w.check_target()
        for trigger in (F6, F7):
            engine.input(trigger, True)
        self.assertTrue(all(c.run is None for c in engine.channels))
        engine.input(F6, False)
        allowed.return_value = False
        start = len(self.sent)
        engine.input(F6, True)
        self.wait_until(lambda: engine.channels[0].run is None)
        self.assertEqual(len(self.sent), start)
        self.assertEqual(engine.channels[0].stop_reason, '窗口保护')

    def test_safety_stop_disarms_and_closes_active_capture(self):
        w, engine = self.win, self.engine
        engine.bind(0, F6)
        w.toggle.click()
        engine.input(F6, True)
        self.assertIsNotNone(engine.channels[0].run)
        w.safety_stop('已锁屏')
        self.assertFalse(engine.enabled)
        self.assertIsNone(engine.channels[0].run)
        self.assertFalse(engine.held)
        w.panels[1].bind.click()
        self.assertEqual(engine.capture, 1)
        w.safety_stop('设备移除')
        self.assertIsNone(engine.capture)
        self.assertIsNone(w.dialog)
        self.assertFalse(engine.enabled)
        self.assertIsNone(engine.channels[1].trigger)

    def test_drag_reflow_retains_edits_and_never_stops_a_held_lane(self):
        w = self.win
        self.engine.bind(0, F6)
        self.engine.bind(1, F7)
        w.panels[1].set_rates(5.25, 8.75)
        w.toggle.click()
        self.engine.input(F6, True)
        before = self.engine.channels[0].run
        self.assertIsNotNone(before)
        for _ in range(3):
            w.resize(472, 590)
            self.app.processEvents()
            self.assertTrue(w.lane_tabs.isVisible())
            w.lane_tabs.group.button(1).click()
            self.assertTrue(w.panels[1].isVisible())
            self.assertFalse(w.panels[0].isVisible())
            w.resize(458, 278)
            self.app.processEvents()
            self.assertTrue(w.compact_body.isVisible())
            self.assertTrue(w.stop.isVisible())
            w.resize(410, 168)
            self.app.processEvents()
            self.assertTrue(w.mini_summary.isVisible())
            self.assertFalse(w.body.isVisible())
            self.assertTrue(w.stop.isEnabled())
            w.resize(780, 512)
            self.app.processEvents()
            self.assertFalse(w.lane_tabs.isVisible())
            self.assertTrue(all(p.isVisible() for p in w.panels))
            self.assertEqual(w.panels[1].ch.rates, (5.25, 8.75))
            self.assertIs(before, self.engine.channels[0].run)
        w.stop.click()
        self.assertIsNone(self.engine.channels[0].run)

    def test_first_button_guides_binding_and_arming_does_not_click(self):
        w = self.win
        self.assertEqual(w.toggle.text(), '绑定触发键')
        w.toggle.click()
        self.assertIsNotNone(w.dialog)
        self.engine.input(F6, True)
        self.engine.input(F6, False)
        w.refresh()
        self.assertEqual(w.toggle.text(), '热键已关闭')
        self.assertEqual(w.toggle.toolTip(), '开启热键')
        w.toggle.click()
        self.assertEqual(w.toggle.text(), '热键已开启')
        self.assertEqual(w.toggle.toolTip(), '关闭热键')
        self.assertEqual(w.status.state[0], '待命')
        self.assertEqual(self.sent, [])
        self.engine.input(F6, True)
        w.refresh()
        self.assertEqual(w.status.state[0], '点击中')
        self.engine.input(F6, False)
        w.refresh()
        self.assertEqual(w.status.state[0], '待命')
        w.toggle.click()
        self.assertEqual(w.status.state[0], '已关闭')

    def test_stop_and_escape_cancel_both_lanes_but_keep_hotkeys_armed(self):
        w, e = self.win, self.engine
        e.bind(0, F6)
        e.bind(1, F7)
        w.toggle.click()
        w.quick.show_at(QPoint(160, 100))
        for phase, task, stop in (
                ('倒计时', dict(delay_ms=60_000), w.stop.click),
                ('休息中', dict(burst=1, rounds=2, rest_ms=60_000), w.quick.stop.click),
                ('点击中', {}, lambda: e.input(dict(kind='key', key='esc'), True))):
            with self.subTest(phase=phase):
                e.configure_tasks([dict(task, trigger_mode='toggle')] * 2)
                for key in (F6, F7):
                    e.input(key, True)
                    e.input(key, False)
                if phase == '休息中':
                    self.wait_until(lambda: all(ch.resting for ch in e.channels))
                w.refresh()
                self.assertEqual(w.status.state[0], phase)
                for window in (w, w.quick):
                    self.assertTrue(window.stop.isVisible())
                    self.assertTrue(window.stop.isEnabled())
                stop()
                w.refresh()
                self.assertTrue(e.enabled)
                self.assertEqual(w.status.state[0], '待命')
                self.assertTrue(all(ch.run is None for ch in e.channels))
                for window in (w, w.quick):
                    self.assertEqual(window.toggle.text(), '热键已开启')
                    self.assertFalse(window.stop.isVisible())

    def test_settings_navigation_and_cancellable_delayed_toggle(self):
        w = self.win
        self.engine.bind(0, F6)
        w.settings_button.click()
        dlg = w.dialog
        self.assertTrue(dlg.entries[0].isVisible())
        self.assertFalse(dlg.tasks.isVisible())
        dlg.entries[0].click()
        fields = dlg.tasks.fields[0]
        fields['trigger_mode'].setCurrentIndex(1)
        fields['delay_ms'].setValue(3.)
        dlg.back.click()
        dlg.entries[1].click()
        dlg.back.click()
        dlg.apply_button.click()
        self.assertIsNone(w.dialog)
        w.toggle.click()
        self.engine.input(F6, True)
        self.engine.input(F6, False)
        w.refresh()
        self.assertEqual(w.status.state[0], '倒计时')
        self.assertTrue(w.stop.isEnabled())
        self.engine.input(F6, True)
        self.engine.input(F6, False)
        w.refresh()
        self.assertEqual(w.status.state[0], '待命')
        self.assertEqual(self.sent, [])

    def test_fixed_position_is_session_only_and_has_polling_fallback(self):
        import point
        w = self.win
        self.engine.bind(0, F6)
        w.open_settings(page=0)
        fixed = point.FixedPoint((42, 53), (110, 55, 117, 0, 0, 500, 500))
        w.dialog.tasks.set_point(fixed)
        self.assertTrue(w.dialog.commit())
        self.assertIs(w.point, fixed)
        self.assertNotIn('point', read_json(self.prefs, {}))
        self.assertNotIn('point', load_session(self.home))
        w.toggle.click()
        self.engine.input(F6, True)
        with patch('targets._win') as win:
            win.foreground.return_value = 555
            w.check_target()
        self.assertIsNone(self.engine.channels[0].run)
