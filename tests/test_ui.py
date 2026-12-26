"""Exercise the real Qt widgets with isolated storage and a dummy click sink."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QEvent, QPoint, QRectF, Qt
from PySide6.QtTest import QTest
from PySide6.QtGui import QFontDatabase, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import QDialog
import glass
from auto_clicker import ClickerApp, application, font
from settings import load_session


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        if os.name == 'nt':
            for f in ('msyh.ttc', 'msyhbd.ttc', 'segoeui.ttf', 'seguisb.ttf'):
                QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+f)
            cls.app.setFont(font(14))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.win = ClickerApp(self.home, test=True)
        self.win.show()
        self.app.processEvents()

    def tearDown(self):
        self.win.quit_app()
        self.win.hide()
        self.win.hud.deleteLater()
        self.win.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def assert_opaque_window(self, widget):
        self.app.processEvents()
        self.assertTrue(widget.isVisible())
        self.assertEqual(widget.windowOpacity(), 1.)
        frame = widget.grab().toImage().convertToFormat(QImage.Format_Alpha8)
        width, height = frame.width(), frame.height()
        stride, pixels = frame.bytesPerLine(), bytes(frame.constBits())
        # Generate an independent coverage mask. Check every fully covered
        # pixel up to the outer rim, excluding only the antialiased contour.
        dpr = frame.devicePixelRatio()
        mask = QImage(frame.size(), QImage.Format_Alpha8)
        mask.setDevicePixelRatio(dpr)
        mask.fill(0)
        path = QPainterPath()
        rect = QRectF(widget.rect())
        if isinstance(widget, QDialog):
            path.addRoundedRect(rect.adjusted(2, 2, -2, -3), 26, 26)
        else:
            path.addRoundedRect(rect.adjusted(1, 1, -1, -1), 23, 23)
        with QPainter(mask) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillPath(path, Qt.white)
        coverage = bytes(mask.constBits())
        self.assertGreater(coverage.count(255), width*height*.85)
        for y in range(height):
            span = coverage[y*stride:y*stride+width]
            edge = span.find(b'\xff')
            if edge == -1:
                continue
            row = pixels[y*stride+edge:y*stride+span.rfind(b'\xff')+1]
            if row.count(255) != len(row):
                i = next(i for i, a in enumerate(row) if a != 255)
                self.fail(f'Window leaks at ({i+edge}, {y}), alpha={row[i]}, DPR={dpr}')
        for y in (0, height-1):
            for x in (0, width-1):
                self.assertEqual(pixels[y*stride+x], 0, 'Rounded corners must stay clear')
        # The shadow is a separate surface, not part of the opaque window body.
        shadow = widget.shadow.grab().toImage().convertToFormat(QImage.Format_Alpha8)
        column = bytes(shadow.constBits())[shadow.width()//2::shadow.bytesPerLine()]
        self.assertEqual(column[len(column)//2], 0)
        self.assertTrue(0 < max(column) < 255)

    def test_opaque_window_bodies_and_transparent_corners(self):
        w = self.win
        w.resize(788, 510)
        for theme in ('light', 'dark'):
            for quality in ('fine', 'balanced', 'flat'):
                w.set_appearance(theme=theme, quality=quality, solid=False, reduced=True)
                w.settle_resize()
                with self.subTest(theme=theme, quality=quality, window='main'):
                    self.assert_opaque_window(w)
                for open_sheet in (w.open_settings, w.open_profiles, w.open_preview):
                    with self.subTest(theme=theme, quality=quality, window=open_sheet.__name__):
                        open_sheet()
                        try:
                            if hasattr(w.dialog, 'timeline'):
                                w.dialog.timeline.stop()
                            self.assert_opaque_window(w.dialog)
                        finally:
                            w.dialog.reject()
                            self.app.sendPostedEvents(None, QEvent.DeferredDelete)
                with self.subTest(theme=theme, quality=quality, window='tray'):
                    w.quick.show_at(QPoint(100, 100))
                    try:
                        self.assert_opaque_window(w.quick)
                    finally:
                        w.quick.hide()

    def test_hotkey_state_and_next_action_match_across_surfaces(self):
        w = self.win
        w.quick.show_at(QPoint(150, 80))
        self.app.processEvents()

        def check(title, action, badge):
            self.assertEqual(w.status.state, badge)
            self.assertEqual(w.quick.badge.state, badge)
            self.assertFalse(w.status.isVisible() or w.quick.badge.isVisible())
            for window in (w, w.quick):
                self.assertEqual(window.toggle.text(), title)
                self.assertEqual(window.toggle.toolTip(), action)
                self.assertEqual(window.toggle.accessibleName(), action)
                self.assertFalse(window.stop.isVisible())
                self.assertFalse(window.stop.isEnabled())

        check('绑定触发键', '绑定触发键', ('未绑定', glass.MUTED))
        key = dict(kind='key', key='f6', label='F6')
        w.engine.bind(0, key)
        w.refresh()
        check('热键已关闭', '开启热键', ('已关闭', glass.RED))
        w.quick.toggle.click()
        check('热键已开启', '关闭热键', ('待命', glass.GREEN))
        w.toggle.click()
        check('热键已关闭', '开启热键', ('已关闭', glass.RED))
        w.engine.bind(0, None)
        w.refresh()
        check('绑定触发键', '绑定触发键', ('未绑定', glass.MUTED))

    def test_stop_area_never_becomes_a_switch_hit_target(self):
        w = self.win
        key = dict(kind='key', key='f6', label='F6')
        w.engine.bind(0, key)
        w.engine.configure_tasks([dict(trigger_mode='toggle', delay_ms=60_000), {}])
        w.toggle.click()

        def check_position(window):
            self.app.processEvents()
            switch = window.toggle
            center = switch.mapTo(window, switch.rect().center())
            self.assertLessEqual(abs(center.x()-window.rect().center().x()), 1)
            self.assertTrue(130 <= switch.width() <= 340)
            self.assertEqual(switch.text(), '热键已开启')
            self.assertTrue(window.rect().contains(switch.mapTo(window, switch.rect().bottomRight())))
            return center

        for size in ((1040, 690), (788, 510), (396, 500), (396, 264), (396, 160), None):
            with self.subTest(size=size or 'tray'):
                window = w if size else w.quick
                if size:
                    w.resize(*size)
                else:
                    w.quick.show_at(QPoint(150, 80))
                before = check_position(window)
                self.assertFalse(window.stop.isVisible())
                w.engine.input(key, True)
                w.engine.input(key, False)
                w.refresh()
                self.assertEqual(check_position(window), before)
                stop = window.stop
                self.assertTrue(stop.isVisible() and stop.isEnabled())
                self.assertEqual(stop.text(), '停止本次')
                self.assertIn('保留热键', stop.toolTip())
                self.assertIn('Esc', stop.toolTip())
                self.assertTrue(window.rect().contains(stop.mapTo(window, stop.rect().bottomRight())))
                target = stop.mapTo(window, stop.rect().center())
                self.assertIs(window.childAt(target), stop)
                # The window guard can end a task as the pointer approaches.
                w.engine.stop_all('窗口保护')
                w.refresh()
                self.assertEqual(check_position(window), before)
                self.assertFalse(stop.isVisible())
                self.assertIsNot(window.childAt(target), window.toggle)
                self.assertTrue(w.engine.enabled)

    def test_footer_keeps_actions_separate_and_reveals_edit_only_for_visible_hud(self):
        w = self.win
        for width in (396, 513, 514, 639, 640, 662, 748):
            with self.subTest(width=width):
                w.resize(width, 482)
                self.app.processEvents()
                self.assertFalse(w.hud_edit.isVisible())
                start = w.switch.mapTo(w, w.switch.rect().center())
                w.switch.click()
                self.app.processEvents()
                self.assertTrue(w.hud_edit.isVisible())
                self.assertEqual(w.switch.mapTo(w, w.switch.rect().center()), start)
                controls = (w.profiles, w.preview, w.toggle, w.master, w.hud_edit, w.switch)
                end = -1
                for button in controls:
                    self.assertTrue(button.isVisible() and button.accessibleName())
                    pos = button.mapTo(w, QPoint())
                    self.assertGreater(pos.x(), end)
                    end = pos.x()+button.width()-1
                self.assertLess(end, w.width())
                self.assertLessEqual(abs(w.toggle.mapTo(w, w.toggle.rect().center()).x()
                                         -w.rect().center().x()), 1)
                w.switch.click()
        w.master.click()
        self.assertEqual(w.engine.capture, 2)
        w.dialog.reject()
        w.show_mini()
        self.assertTrue(w.toggle.isVisible())
        self.assertFalse(any(b.isVisible() for b in controls if b != w.toggle))

    def test_hud_toggle_resize_and_lock(self):
        w = self.win
        w.hud_edit.click()
        self.assertFalse(w.hud.windowFlags() & Qt.WindowTransparentForInput)
        self.assertTrue(w.hud.isVisible())
        hud = w.hud
        width = hud.width()
        p = QPoint(width-13, hud.height()-13)
        QTest.mousePress(hud, Qt.LeftButton, pos=p)
        QTest.mouseMove(hud, p+QPoint(40, 5))
        QTest.mouseRelease(hud, Qt.LeftButton, pos=p+QPoint(40,5))
        self.assertEqual(hud.width(), width+40)
        QTest.mouseDClick(hud, Qt.LeftButton, pos=hud.rect().center())
        self.assertTrue(hud.windowFlags() & Qt.WindowTransparentForInput)
        self.assertFalse(w.engine.blocked)
        w.switch.click()
        self.assertFalse(hud.isVisible())

    def test_numeric_edit_and_bound_trigger(self):
        w = self.win
        panel = w.panels[1]
        spin = panel.low.spin
        spin.setFocus()
        spin.selectAll()
        QTest.keyClicks(spin, '18.5')
        QTest.keyClick(spin, Qt.Key_Return)
        self.assertEqual(panel.ch.rates, (18.5, 30))
        self.assertFalse(w.engine.blocked)
        panel.high.spin.setValue(16)
        self.assertEqual(panel.ch.rates, (16, 16))
        panel.segments.group.button(2).click()
        self.assertEqual(panel.ch.button, 'middle')
        panel.bind.click()
        self.assertIsNotNone(w.dialog)
        t = dict(kind='mouse', button='x2', label='鼠标侧键2')
        w.engine.input(t, True)
        w.engine.input(t, False)
        w.refresh()
        self.assertIsNone(w.dialog)
        self.assertEqual(panel.bind.text(), '鼠标侧键2')
        self.assertFalse(w.engine.blocked)
        w.toggle.click()
        w.engine.input(t, True)
        QTest.qWait(90)
        self.assertTrue(w.stop.isEnabled())
        w.stop.click()
        self.assertIsNone(panel.ch.run)

    def test_profiles(self):
        w = self.win
        w.profiles.click()
        w.dialog.name.setText('测试配置')
        w.dialog.save.click()
        self.assertIsNone(w.dialog)
        w.panels[0].set_rates(3, 7)
        w.profiles.click()
        w.dialog.load.click()
        self.assertEqual(w.engine.channels[0].rates, (20, 30))
        w.profiles.click()
        w.dialog.delete.click()
        self.assertEqual(len(w.configs), 1)
        w.dialog.delete.click()
        self.assertEqual(len(w.configs), 0)
        w.dialog.reject()
        w.save_session()
        data = load_session(self.home)
        self.assertEqual(data['window']['units'], 'dip')
        self.assertEqual(data['channels'][1]['click_button'], 'right')

    def test_slider_including_fixed_rate(self):
        panel = self.win.panels[0]
        panel.set_rates(21, 24)
        slider = panel.slider
        x = int(slider.position(21))
        QTest.mousePress(slider, Qt.LeftButton, pos=QPoint(x, 13))
        QTest.mouseMove(slider, QPoint(1, 13))
        QTest.mouseRelease(slider, Qt.LeftButton, pos=QPoint(1, 13))
        self.assertEqual(panel.ch.rates, (1, 24))
        panel.set_rates(22, 22)
        QTest.mouseClick(slider, Qt.LeftButton, pos=QPoint(slider.width()-1, 12))
        self.assertEqual(panel.ch.rates, (22, 100))

    def test_switch_fixed_and_restore_range_after_reversal(self):
        panel = self.win.panels[0]
        panel.set_rates(8.25, 12.75)
        panel.set_mode('fixed')
        self.assertEqual(panel.ch.rates, (10.5, 10.5))
        self.assertEqual(panel.mode.text(), '固定速度')
        panel.set_mode('uniform')
        self.assertEqual(panel.ch.rates, (8.25, 12.75))
        self.assertEqual(panel.ch.mode, 'uniform')
        for i in (1, 2, 0, 2, 1):
            panel.segments.group.button(i).click()
            self.app.processEvents()
        self.assertEqual(panel.ch.button, 'right')
        QTest.qWait(320)
        self.assertEqual(panel.segments._edges, (1., 1.))
        self.assertTrue(panel.segments.group.button(1).isChecked())

    def test_fixed_editor_changes_both_bounds_and_slider_reopens_the_range(self):
        w = self.win
        w.resize(748, 432)
        panel = w.panels[0]
        panel.set_rates(8, 12)
        panel.set_mode('fixed')
        self.app.processEvents()
        self.assertFalse(panel.high.isVisible() or panel.divider.isVisible())
        self.assertEqual(panel.low.width(), panel.segments.width())
        self.assertIn('固定速度', panel.low.spin.accessibleName())
        spin = panel.low.spin
        spin.setFocus()
        spin.selectAll()
        QTest.keyClicks(spin, '6.25')
        QTest.keyClick(spin, Qt.Key_Return)
        self.assertFalse(w.engine.blocked)
        self.assertEqual(panel.ch.rates, (6.25, 6.25))
        spin.stepUp()
        self.assertEqual(panel.slider.values, (7.25, 7.25))
        self.assertEqual(panel.high.spin.value(), 7.25)
        slider = panel.slider
        p = QPoint(round(slider.position(7.25, True)), 14)
        dest = QPoint(round(slider.position(30, True)), 14)
        QTest.mousePress(slider, Qt.LeftButton, pos=p)
        QTest.mouseMove(slider, dest)
        QTest.mouseRelease(slider, Qt.LeftButton, pos=dest)
        self.app.processEvents()
        self.assertEqual(panel.ch.rates[0], 7.25)
        self.assertAlmostEqual(panel.ch.rates[1], 30, delta=.75)
        self.assertEqual(panel.high.spin.value(), panel.ch.rates[1])
        self.assertTrue(panel.high.isVisible() and panel.divider.isVisible())
        self.assertIn('最低速度', panel.low.spin.accessibleName())
        self.assertLessEqual(abs(panel.low.width()-panel.high.width()), 1)

    def test_committing_equal_upper_bound_does_not_transfer_focus_to_slider(self):
        w = self.win
        w.resize(748, 432)
        panel = w.panels[0]
        panel.set_rates(8, 12)
        spin = panel.high.spin
        spin.setFocus()
        spin.selectAll()
        self.assertTrue(w.engine.blocked)
        QTest.keyClicks(spin, '8')
        QTest.keyClick(spin, Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(panel.ch.rates, (8, 8))
        self.assertFalse(panel.high.isVisible() or panel.slider.hasFocus())
        self.assertFalse(w.engine.blocked)

    def test_alternate_display_switches_editor_without_overwriting_local_rates(self):
        w = self.win
        w.resize(748, 432)
        first, second = w.panels
        second.set_rates(24, 42)
        w.engine.configure_tasks([{}, {}], link_mode='alternate')
        for bounds in ((7, 7), (7, 12), (18, 18)):
            first.set_rates(*bounds)
            w.refresh()
            self.assertEqual(second.slider.values, bounds)
            self.assertEqual((second.low.spin.value(), second.high.spin.value()), bounds)
            self.assertEqual(second.high.isVisible(), bounds[0] != bounds[1])
            self.assertFalse(second.low.isEnabled() or second.high.isEnabled())
            self.assertEqual(second.mode.text(), '交替点击')
            self.assertEqual(second.ch.rates, (24, 42))
        w.engine.configure_tasks([{}, {}])
        w.refresh()
        self.assertTrue(second.high.isVisible() and second.high.isEnabled())
        self.assertEqual(second.slider.values, (24, 42))
        self.assertEqual((second.low.spin.value(), second.high.spin.value()), (24, 42))

    def test_preview_suspends_both_channels_until_a_fresh_press(self):
        w = self.win
        t = dict(kind='key', key='f6', label='F6')
        w.engine.bind(0, t)
        calls = []
        w.engine.click = calls.append
        w.toggle.click()
        w.preview.click()
        dlg = w.dialog
        self.assertTrue(w.engine.blocked)
        self.assertTrue(dlg.timeline.running)
        self.assertEqual(w.status.state[0], '已暂停')
        w.engine.input(t, True)
        dlg.action.click()
        self.assertFalse(dlg.timeline.running)
        dlg.action.click()
        self.assertTrue(dlg.timeline.running)
        w.engine.events.put(('stop', ''))
        w.refresh()
        self.assertIs(w.dialog, dlg)
        QTest.keyClick(dlg, Qt.Key_Escape)
        self.assertFalse(w.engine.blocked)
        self.assertFalse(dlg.timeline.running)
        w.engine.input(t, True)
        self.assertIsNone(w.engine.channels[0].run)
        self.assertEqual(calls, [])
        w.engine.input(t, False)
        w.engine.input(t, True)
        self.assertIsNotNone(w.engine.channels[0].run)

    def test_editing_hud_and_dialog_cannot_unblock_each_other(self):
        w = self.win
        self.assertFalse(w.tip.text())
        w.toggle_edit()
        w.open_profiles()
        w.dialog.reject()
        self.assertTrue(w.engine.blocked)
        w.recover_hud()
        self.assertFalse(w.hud.editing)
        self.assertFalse(w.engine.blocked)
        self.assertTrue(w.hud.windowFlags() & Qt.WindowTransparentForInput)
        self.assertTrue(w.screen().availableGeometry().contains(w.hud.geometry().center()))

    def test_compact_numbers_and_keyboard_pause(self):
        w = self.win
        w.resize(680, 476)
        w.engine.bind(0, dict(kind='key', key='f6', label='F6'))
        w.toggle_enabled()
        for panel in w.panels:
            panel.set_rates(98.99, 99.99)
            self.app.processEvents()
            for edit in (panel.low.spin, panel.high.spin):
                needed = edit.fontMetrics().horizontalAdvance('99.99') + 6
                self.assertGreaterEqual(edit.width(), needed)
            panel.slider.setFocus(Qt.TabFocusReason)
            w.refresh()
            self.assertTrue(w.engine.blocked)
            self.assertEqual(w.status.state[0], '已暂停')
            QTest.keyClick(panel.slider, Qt.Key_Escape)
            self.assertFalse(w.engine.blocked)
