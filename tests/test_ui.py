"""Exercise the real Qt widgets with isolated storage and a dummy click sink."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtGui import QFontDatabase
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
        self.win.deleteLater()
        self.app.processEvents()

    def test_glass_refraction_keeps_the_panel_rim_translucent(self):
        w = self.win
        w.resize(788, 510)
        for theme in ('light', 'dark'):
            w.set_appearance(theme=theme, quality='fine')
            self.app.processEvents()
            w.settle_resize()
            frame = w.grab().toImage()
            ratio = frame.devicePixelRatio()
            panel = w.panels[0]
            # Both samples are in empty glass just above the channel title.
            pt = panel.mapTo(w, QPoint(panel.width()//2, 2))
            def alpha(depth):
                return frame.pixelColor(round(pt.x()*ratio), round((pt.y()+depth)*ratio)).alpha()
            self.assertLess(abs(alpha(5)-alpha(13)), 5)
            self.assertLess(alpha(5), 250)
            self.assertGreater(alpha(5), 200)
        w.set_appearance(solid=True)
        self.assertEqual(w.grab().toImage().pixelColor(round(pt.x()*ratio),
                         round((pt.y()+5)*ratio)).alpha(), 255)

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
