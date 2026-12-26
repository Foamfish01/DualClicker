"""Physical sampling, alpha invariants and cache lifetime of the internal lenses."""
import os
import unittest
from unittest.mock import patch

import numpy as np

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

import glass
import optics


class LensTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.own = QApplication.instance() is None
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        if cls.own:
            cls.app.shutdown()

    def texture(self, scale):
        source = QPixmap(round(240*scale), round(140*scale))
        source.setDevicePixelRatio(scale)
        source.fill(QColor('#112b84'))
        with QPainter(source) as p:
            # This strip is several pixels inside the left edge of the lens.
            p.fillRect(QRectF(35, 0, 7, 140), QColor('#fe7b00'))
        return source

    def test_bending_moves_an_interior_stripe_to_the_edge_and_responds_to_pressure(self):
        for scale in (1., 1.25, 1.5, 2.):
            with self.subTest(scale=scale):
                source = self.texture(scale)
                area = QRectF(30, 20, 156, 95)
                a = optics.refract(source, area, 22, 'panel', False, scale)
                b = optics.refract(source, area, 22, 'panel', False, scale, 1.)
                x, y = round(4*a.devicePixelRatio()), a.height()//2
                self.assertLess(source.toImage().pixelColor(round(34*scale), y).red(), 32)
                self.assertGreater(a.pixelColor(x, y).red(), 160)
                self.assertNotEqual(a, b)
                self.assertEqual(a.pixelColor(a.rect().center()).alpha(), 0)
                self.assertEqual(a.pixelColor(0, 0).alpha(), 0)

    def test_smooth_edges_have_valid_premultiplied_channels(self):
        for dark in (False, True):
            for scale in (1., 1.25, 1.5, 2.):
                source = self.texture(scale)
                source.fill(Qt.white)
                for name in ('panel', 'action', 'key', 'pill', 'thumb'):
                    img = optics.refract(source, QRectF(19.3, 3.5, 86, 34), 16, name, dark, scale)
                    pixels = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(-1, 4)
                    self.assertTrue((pixels[:, :3] <= pixels[:, 3:]).all(), (name, dark, scale))
                    self.assertTrue(np.any((pixels[:, 3] > 0) & (pixels[:, 3] < 255)))

    def test_scene_tracks_widget_origin_and_reuses_the_same_image(self):
        owner = QWidget()
        owner.bg = self.texture(1.5)
        holder = QWidget(owner)
        holder.move(20, 30)
        key = glass.Button('F6', style='bind')
        key.setParent(holder)
        key.resize(120, 40)
        key.move(5, 4)
        source, pos = glass.scene(key)
        self.assertEqual(source.cacheKey(), owner.bg.cacheKey())
        self.assertEqual(pos, QPointF(25, 34))
        surface = QPixmap(120, 40)
        with (patch.object(glass, 'QUALITY', 'fine'), patch.object(glass, 'SOLID', False),
              patch.object(glass, 'refract', wraps=optics.refract) as sample,
              QPainter(surface) as p):
            def render():
                glass.lens(p, key, QRectF(2, 2, 116, 36), 16)
            render()
            render()
            self.assertEqual(sample.call_count, 1)
            holder.move(33, 39)
            render()
            owner.bg.fill(Qt.white)
            render()
            self.assertEqual(sample.call_count, 3)
            with patch.object(glass, 'SOLID', True):
                render()
                self.assertEqual(sample.call_count, 3)
        owner.deleteLater()

    def test_wallpaper_stays_opaque_in_both_themes(self):
        for dark in (True, False):
            frame = optics.field(dark)
            self.assertFalse(frame.hasAlphaChannel())
            self.assertEqual(frame.cacheKey(), optics.field(dark).cacheKey())
        self.assertNotEqual(optics.field(True), optics.field(False))

    def test_no_sharp_luminance_ridges_in_window_background(self):
        for dark in (False, True):
            frame = optics.field(dark)
            pixels = np.ndarray((frame.height(), frame.width(), 4), dtype=np.uint8,
                                buffer=frame.constBits())
            # Lighting varies across the window, never across a single letter.
            for axis in (0, 1):
                step = np.diff(pixels[::8, ::8, :3].astype(np.int16), axis=axis)
                self.assertLessEqual(np.abs(step).max(), 2)

    def new_button(self):
        button = glass.Button(style='main', height=52)
        button.resize(340, 52)
        button.set_hotkey_state(False)
        button.show()
        self.app.processEvents()
        self.addCleanup(self.app.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(button.deleteLater)
        self.addCleanup(button.hide)
        return button

    @patch.object(glass, 'motion_enabled', return_value=True)
    def test_spring_is_independent_of_frame_rate_and_continuous_on_reversal(self, _):
        b = self.new_button()
        samples = []
        for hz in (60, 90, 144):
            b._settle(False)
            with patch.object(glass, 'perf_counter', return_value=0.) as clock:
                b._press(True)
                for i in range(1, round(.08*hz)):
                    b._advance(i/hz)
                clock.return_value = .08
                b._advance(.08)
                before = b.pressure, b._velocity
                self.assertGreater(before[0], .85)
                b._press(False)
                self.assertEqual(before, (b.pressure, b._velocity))
                for i in range(1, round(.16*hz)):
                    b._advance(.08+i/hz)
                b._advance(.24)
                samples.append(b.pressure)
                self.assertTrue(-.065 < b.pressure < 0.)
                b._advance(.7)
                self.assertFalse(b._clock.isActive())
                self.assertEqual(b.pressure, 0.)
        self.assertAlmostEqual(max(samples), min(samples), places=10)

    @patch.object(glass, 'motion_enabled', return_value=True)
    def test_subframe_click_activates_immediately_and_cancels_on_hide(self, _):
        b = self.new_button()
        clicks = []
        b.clicked.connect(lambda: clicks.append(True))
        with patch.object(glass, 'perf_counter', return_value=1.):
            b.click()
            self.assertEqual(clicks, [True])
            b._advance(1.04)
            self.assertGreater(b.pressure, .15)
        QTest.mousePress(b, Qt.LeftButton)
        self.assertTrue(b.isDown())
        b.hide()
        b.show()
        QTest.mouseRelease(b, Qt.LeftButton)
        self.assertEqual(clicks, [True])
        self.assertFalse(b.isDown() or b._clock.isActive() or b.pressure)

    @patch.object(glass, 'motion_enabled', return_value=False)
    def test_reduced_motion_has_immediate_press_and_no_tail(self, _):
        b = self.new_button()
        QTest.keyPress(b, Qt.Key_Space)
        self.assertEqual(b.pressure, 1.)
        QTest.keyRelease(b, Qt.Key_Space)
        self.assertFalse(b._clock.isActive() or b.pressure or b._spark)

    def test_hotkey_tint_remains_distinct_without_motion_or_transparency(self):
        b = self.new_button()
        for dark in (True, False):
            for solid in (True, False):
                with patch.object(glass, 'DARK', dark), patch.object(glass, 'SOLID', solid):
                    for enabled in (False, True):
                        b.set_hotkey_state(enabled)
                        image = b.grab().toImage()
                        c = image.pixelColor(image.width()//4, image.height()//2)
                        self.assertGreater((c.green()-c.red())*(1 if enabled else -1), 20)
