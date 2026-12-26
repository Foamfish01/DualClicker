"""Exercise the frame with synthetic HWNDs and pointer-backed Win32 messages."""
import ctypes as ct
from ctypes import wintypes as wt
import os
import unittest
from unittest.mock import Mock, patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget
from shiboken6 import VoidPtr

import window_frame as wf


class Probe(QWidget):
    # Offscreen has no system window opacity. Keep the transition observable.
    opacity = .9

    def windowOpacity(self):
        return self.opacity

    def setWindowOpacity(self, value):
        self.opacity = value

    def devicePixelRatioF(self):
        return 1.5


class FrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.created_app = QApplication.instance() is None
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        if cls.created_app:
            cls.app.shutdown()

    def setUp(self):
        self.win = Probe(None, Qt.Window | Qt.FramelessWindowHint)
        self.win.setAttribute(Qt.WA_TranslucentBackground)
        self.win.resize(400, 220)
        QLabel('Test', self.win).setGeometry(16, 15, 108, 36)
        QPushButton('Test', self.win).setGeometry(280, 15, 85, 36)
        self.win.show()
        self.app.processEvents()

    def tearDown(self):
        self.win.hide()
        self.win.deleteLater()
        self.app.processEvents()

    def attach(self, *, dwm=True, motion=True, maximized=False):
        api = self.api = wf._Windows.__new__(wf._Windows)
        api.install = Mock(return_value=True)
        api.transitions = Mock(return_value=dwm)
        api.motion = Mock(return_value=motion)
        api.zoomed = Mock(return_value=maximized)
        api.send = Mock()
        with patch('window_frame._backend', return_value=api):
            self.frame = wf.WindowFrame(self.win)
        self.frame.refresh()
        self.assertTrue(self.frame._hwnd)
        return self.frame

    def send(self, code, value=0, extra=0, *, own=True):
        msg = wt.MSG()
        msg.hWnd = self.frame._hwnd + (0 if own else 1)
        msg.message, msg.wParam, msg.lParam = code, value, extra
        # A real PySide6 nativeEvent provides an unsized (falsey) VoidPtr.
        ptr = VoidPtr(ct.addressof(msg))
        return self.frame.native_event(QByteArray(b'windows_generic_MSG'), ptr)

    def test_qt_only_restore_preserves_maximized_state(self):
        frame = wf.WindowFrame(self.win)
        self.assertIsNone(frame.native_event(b'windows_generic_MSG', 0))
        self.win.showMaximized()
        frame.minimize()
        self.assertTrue(self.win.isMinimized())
        frame.restore()
        self.assertFalse(self.win.isMinimized())
        self.assertTrue(self.win.isMaximized())
        self.win.hide()
        frame.restore()
        self.assertTrue(self.win.isVisible())

    def test_style_preserves_existing_flags_and_reapplies_after_pin_change(self):
        api = wf._Windows.__new__(wf._Windows)
        previous = 0x96000000
        api.style = Mock(return_value=previous)
        api.set_style = Mock(return_value=previous)
        api.position = Mock(return_value=True)
        self.assertTrue(api.install(7))
        api.set_style.assert_called_once_with(7, -16, 0x16CF0000)
        self.assertEqual(api.position.call_args.args[-1] & 0x37, 0x37)
        api.style.return_value = 0x16CF0000
        self.assertTrue(api.install(7))
        api.position.assert_called_once()
        api.style.return_value = previous
        self.assertTrue(api.install(7))
        self.assertEqual(api.set_style.call_count, 2)
        api.position.return_value = False
        self.assertFalse(api.install(7))
        self.assertEqual(api.set_style.call_args.args[-1], previous)

    def test_signed_coordinates_fractional_dpi_edges_and_title_buttons(self):
        self.attach()

        def to_client(hwnd, pointer):
            point = ct.cast(pointer, ct.POINTER(wt.POINT)).contents
            point.x += 1920
            point.y += 730
            return True

        self.api.to_client = to_client

        def hit(x, y):
            packed = (((round(y*1.5)-730) & 0xffff) << 16) | ((round(x*1.5)-1920) & 0xffff)
            return self.send(0x84, extra=packed)

        for y, row in [(2, [13, 12, 14]), (100, [10, 1, 11]), (218, [16, 15, 17])]:
            for x, code in zip([2, 200, 398], row):
                self.assertEqual(hit(x, y), (True, code))
        self.assertEqual(hit(34, 26), (True, 2))
        self.assertEqual(hit(310, 26), (True, 1))
        self.api.zoomed.return_value = True
        self.assertEqual(hit(2, 2), (True, 2))
        self.assertEqual(hit(2, 130), (True, 1))
        self.assertIsNone(self.send(0x84, own=False))

    def test_maximized_client_matches_work_area_on_secondary_monitor(self):
        self.attach(maximized=True)
        self.api.monitor = Mock(return_value=4)

        def info(handle, pointer):
            data = ct.cast(pointer, ct.POINTER(wf._MonitorInfo)).contents
            data.work = wt.RECT(-1880, -200, 0, 880)
            return True

        self.api.info = info
        rect = wt.RECT(-1893, -213, 13, 893)
        self.assertEqual(self.send(0x83, 1, ct.addressof(rect)), (True, 0))
        self.assertEqual((rect.left, rect.top, rect.right, rect.bottom), (-1880, -200, 0, 880))
        iconic = wt.RECT(-32000, -32000, -31800, -31900)
        self.send(0x83, 0, ct.addressof(iconic))
        self.assertEqual(iconic.left, -32000)

    def test_system_commands_use_the_owner_and_skip_fades_when_dwm_accepts(self):
        frame = self.attach()
        self.assertIsNone(self.send(0x112, 0xF022))
        frame.minimize()
        self.api.send.assert_called_once_with(frame._hwnd, 0x112, 0xF020, 0)
        self.assertTrue(self.win.isMinimized())
        frame.restore()
        self.api.send.assert_called_with(frame._hwnd, 0x112, 0xF120, 0)
        self.assertFalse(self.win.isMinimized())
        self.assertEqual(self.win.opacity, .9)
        self.assertEqual(frame._direction, '')

    def test_fallback_can_be_reversed_and_restores_original_opacity(self):
        frame = self.attach(dwm=False)
        before = self.win.geometry()
        self.assertEqual(self.send(0x112, 0xF022), (True, 0))
        frame._fade.setCurrentTime(65)
        self.assertLess(self.win.opacity, .9)
        frame.restore()
        self.api.send.assert_not_called()
        self.assertEqual(self.win.opacity, .9)
        frame.minimize()
        frame._fade.setCurrentTime(frame._fade.duration())
        self.assertTrue(self.win.isMinimized())
        frame.restore()
        self.assertEqual(frame._direction, 'in')
        frame._fade.setCurrentTime(frame._fade.duration())
        self.assertEqual(self.win.opacity, .9)
        self.assertEqual(self.win.geometry(), before)

    def test_system_or_application_motion_opt_out_disables_both_paths(self):
        frame = self.attach(dwm=False, motion=False)
        self.api.transitions.assert_called_with(frame._hwnd, False)
        frame.minimize()
        self.assertTrue(self.win.isMinimized())
        frame.restore()
        self.assertEqual(frame._direction, '')
        api = wf._Windows.__new__(wf._Windows)
        api.system = Mock(return_value=True)  # iMinAnimate stays zero.
        with patch('glass.motion_enabled', return_value=True):
            self.assertFalse(api.motion())
        api.system.reset_mock()
        with patch('glass.motion_enabled', return_value=False):
            self.assertFalse(api.motion())
            api.system.assert_not_called()
