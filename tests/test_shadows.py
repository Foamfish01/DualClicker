"""Exercise shadow painting and window lifetime without capturing the desktop."""
import ctypes as ct
from ctypes import wintypes as wt
import os
import unittest
from unittest.mock import Mock, patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QCoreApplication, QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid

import glass
from shadows import WindowShadow, _Windows, paint_shadow, shadow_margins


def render(kind, scale=1., background=Qt.transparent):
    image = QImage(round(400*scale), round(280*scale), QImage.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(scale)
    image.fill(background)
    p = QPainter(image)
    try:
        paint_shadow(p, QRectF(80, 80, 240, 120), 23, kind)
    finally:
        p.end()
    return image


class ShadowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.created_app = QApplication.instance() is None
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        if cls.created_app:
            cls.app.shutdown()

    def attach(self, kind='main'):
        owner = QWidget(None, Qt.Window | Qt.FramelessWindowHint)
        owner.setAttribute(Qt.WA_TranslucentBackground)
        owner.setGeometry(125, 90, 310, 120)
        shadow = WindowShadow(owner, kind)
        owner.show()
        self.app.processEvents()
        self.addCleanup(self.dispose, owner)
        return owner, shadow

    @staticmethod
    def dispose(owner):
        if isValid(owner):
            owner.hide()
            owner.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_hollow_center_soft_tail_and_direction_at_multiple_scales(self):
        for kind in ('main', 'dialog', 'tray', 'hud'):
            for dpr in (1., 1.25, 1.5, 2.):
                with self.subTest(kind=kind, dpr=dpr):
                    image = render(kind, dpr)

                    def alpha(x, y):
                        return image.pixelColor(round(x*dpr), round(y*dpr)).alpha()

                    for x, y in [(200, 81), (200, 198), (82, 140), (317, 140), (200, 140)]:
                        self.assertEqual(alpha(x, y), 0)
                    self.assertGreater(alpha(200, 201), alpha(200, 78))
                    self.assertGreater(alpha(200, 201), alpha(200, 207))
                    self.assertGreater(alpha(200, 207), alpha(200, 220))
                    self.assertGreater(alpha(200, 210), 0)
                    self.assertEqual(alpha(200, 279), 0)
                    self.assertGreater(alpha(80, 198), 0)

    def test_painting_preserves_content_and_changes_with_theme(self):
        background = QColor('#d7a840')
        self.assertEqual(render('dialog', background=background).pixelColor(220, 168), background)
        with patch.object(glass, 'DARK', False):
            light = render('dialog').pixelColor(200, 204)
        with patch.object(glass, 'DARK', True):
            dark = render('dialog').pixelColor(200, 204)
        self.assertGreater(dark.alpha(), light.alpha())
        self.assertLess(dark.lightness(), light.lightness())

    def test_resize_and_move_follow_without_changing_owner_size_or_interaction(self):
        owner, shadow = self.attach()
        self.assertTrue(shadow.isVisible())
        self.assertEqual(owner.size().toTuple(), (310, 120))
        self.assertEqual(shadow.geometry(), owner.geometry().marginsAdded(shadow_margins()))
        self.assertTrue(shadow.windowFlags() & Qt.WindowTransparentForInput)
        self.assertTrue(shadow.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.assertFalse(shadow.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertTrue(shadow.testAttribute(Qt.WA_ShowWithoutActivating))
        self.assertTrue(shadow.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertFalse(shadow.testAttribute(Qt.WA_QuitOnClose))
        owner.setGeometry(184, 138, 453, 196)
        self.app.processEvents()
        self.assertEqual(shadow.geometry(), owner.geometry().marginsAdded(shadow_margins()))

    def test_no_stray_surface_after_hide_minimize_maximize_or_delete(self):
        owner, shadow = self.attach('dialog')
        for action in (owner.hide, owner.showMinimized, owner.showMaximized, owner.close):
            action()
            self.app.processEvents()
            self.assertFalse(shadow.isVisible())
            owner.showNormal()
            self.app.processEvents()
            self.assertTrue(shadow.isVisible())
        self.dispose(owner)
        self.assertTrue(not isValid(shadow) or not shadow.isVisible())

    def test_disposing_the_tool_window_first_disconnects_callbacks(self):
        owner, shadow = self.attach('tray')
        shadow.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(isValid(shadow))
        owner.move(150, 144)
        self.dispose(owner)

    def test_hud_entrance_and_idle_opacity_track_the_painted_body(self):
        with patch.object(glass, 'SOLID', False):
            owner, shadow = self.attach('hud')

            def alpha():
                image = shadow.grab().toImage()
                y = shadow_margins('hud').top()+owner.height()+1
                return image.pixelColor(image.width()//2, round(y*image.devicePixelRatio())).alpha()

            full = alpha()
            self.assertGreater(full, 30)
            owner._revealed, owner._dimmed = .5, 1.
            owner.repaint()
            self.app.processEvents()
            self.assertAlmostEqual(alpha(), full*.425, delta=2)

    def test_native_layer_tracks_actual_topmost_bit_and_client_pixels(self):
        api = _Windows.__new__(_Windows)
        api.position = Mock(return_value=True)

        def locate(hwnd, pointer):
            point = ct.cast(pointer, ct.POINTER(wt.POINT)).contents
            point.x, point.y = -1024, 85
            return True

        def client(hwnd, pointer):
            rect = ct.cast(pointer, ct.POINTER(wt.RECT)).contents
            rect.right, rect.bottom = 501, 283
            return True

        api.screen, api.client = locate, client
        margin = shadow_margins('main')
        for pinned, target in [(True, -1), (False, -2)]:
            api.position.reset_mock()
            api.style = Mock(side_effect=[8, 0] if pinned else [0, 8])
            self.assertTrue(api.follow(200, 100, margin, 1.5))
            first, second = api.position.call_args_list
            self.assertEqual(first.args[:2], (200, target))
            self.assertEqual(second.args[:2], (200, 100))
            self.assertTrue(second.args[-1] & 0x10)  # SWP_NOACTIVATE
            self.assertEqual(second.args[2:6], (
                -1024-round(margin.left()*1.5), 85-round(margin.top()*1.5),
                501+round(margin.left()*1.5)+round(margin.right()*1.5),
                283+round(margin.top()*1.5)+round(margin.bottom()*1.5)))
