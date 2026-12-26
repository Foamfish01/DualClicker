"""Physical sampling, alpha invariants and cache lifetime of the internal lenses."""
import os
import unittest
from unittest.mock import patch

import numpy as np

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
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
