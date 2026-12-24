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
from settings import read_json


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
        data = read_json(self.home/'last_session.json', {})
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
