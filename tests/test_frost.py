"""Exercise the actual sheet stack with generated content only."""
import os
import unittest
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QEvent, QPoint, QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

import appearance
import frost
import glass
from sheets import Sheet


class Stripes(QWidget):
    def paintEvent(self, event):
        p = QPainter(self)
        for x in range(0, self.width(), 6):
            for start, color in ((x, Qt.black), (x+3, Qt.white)):
                p.fillRect(start, 0, 3, self.height(), color)
        p.end()


class FrostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.created_app = QApplication.instance() is None
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        if cls.created_app:
            cls.app.shutdown()

    def setUp(self):
        saved = dict(theme='dark' if glass.DARK else 'light', solid=glass.SOLID,
                     reduced=glass.REDUCED, quality=glass.QUALITY)
        self.addCleanup(appearance.apply, saved)
        appearance.apply(dict(theme='light', reduced=True, quality='fine'))
        self.owner = Stripes()
        self.owner.resize(400, 300)
        self.owner.show()
        self.app.processEvents()
        self.sheet = Sheet(self.owner, '测试', 280)

    def tearDown(self):
        self.sheet.hide()
        self.owner.hide()
        self.owner.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def test_blur_removes_stripes_and_releases_both_images(self):
        def contrast():
            frame = self.owner.grab().toImage()
            line = [frame.pixelColor(x, frame.height()//2).red()
                    for x in range(frame.width()//3, 2*frame.width()//3)]
            return max(line)-min(line)
        self.assertGreater(contrast(), 230)
        self.sheet.open()
        veil = self.owner._frost
        self.assertTrue(veil.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertEqual(veil.level, 1.)
        self.assertLess(contrast(), 10)
        self.assertFalse(veil.texture.isNull())
        self.sheet.reject()
        self.assertGreater(contrast(), 230)
        self.assertFalse(veil.isVisible())
        self.assertTrue(veil.image.isNull() and veil.texture.isNull())
        self.assertIsNone(self.sheet._film)

    def test_gaussian_spreads_a_sharp_edge_with_and_without_pillow(self):
        img = QImage(120, 20, QImage.Format_ARGB32)
        img.fill(Qt.black)
        p = QPainter(img)
        p.fillRect(60, 0, 60, 20, Qt.white)
        p.end()
        for backend in (frost.Image, None):
            with patch.object(frost, 'Image', backend):
                out = frost.diffuse(img, 5.)
            values = [out.pixelColor(i, 10).red() for i in (20, 58, 60, 62, 110)]
            self.assertEqual(values, sorted(values))
            self.assertEqual((values[0], values[-1]), (0, 255))
            self.assertGreater(values[1], 0)
            self.assertLess(values[3], 255)

    def test_nested_dismissal_keeps_outer_veil(self):
        self.sheet.open()
        nested = Sheet(self.sheet, '确认', 320)
        nested.open()
        self.assertIs(self.sheet._frost.subject, nested)
        self.assertIs(self.owner._frost.subject, self.sheet)
        nested.reject()
        self.assertTrue(self.owner._frost.isVisible())
        self.assertFalse(self.sheet._frost.isVisible())
        self.sheet.accept()
        self.assertFalse(self.owner._frost.isVisible())

    def test_animation_reversal_and_rapid_reopen(self):
        with patch.object(glass, 'motion_enabled', return_value=True):
            self.sheet.open()
            veil = self.owner._frost
            veil.fade.setCurrentTime(45)
            level = veil.level
            self.assertTrue(0 < level < 1)
            self.sheet.reject()
            self.assertAlmostEqual(veil.level, level)
            self.assertIsNotNone(veil.departing)
            self.owner.grab()
            veil.fade.setCurrentTime(30)
            self.sheet.open()
            veil.fade.setCurrentTime(veil.fade.duration())
            self.assertEqual(veil.level, 1.)
            self.assertIsNone(veil.departing)
            self.assertIs(veil.subject, self.sheet)
            self.sheet.reject()
            veil.fade.setCurrentTime(veil.fade.duration())
            self.assertFalse(veil.isVisible())
            self.assertIsNone(veil.departing)

    def test_collapsing_the_owner_during_exit_drops_the_old_frame(self):
        with patch.object(glass, 'motion_enabled', return_value=True):
            self.sheet.open()
            veil = self.owner._frost
            veil.fade.setCurrentTime(veil.fade.duration())
            self.sheet.reject()
            self.assertIsNotNone(veil.departing)
            self.owner.resize(242, 120)
            self.app.processEvents()
            self.assertIsNone(veil.departing)
            self.assertTrue(veil.image.isNull())
            self.assertFalse(veil.isVisible())

    def test_cache_resize_and_theme_change(self):
        self.sheet.open()
        veil = self.owner._frost
        self.sheet.grab()
        key = self.sheet._film.cacheKey()
        rev = veil.revision
        for _ in range(3):
            self.sheet.grab()
        self.assertEqual(self.sheet._film.cacheKey(), key)
        self.assertEqual(veil.revision, rev)
        self.owner.resize(200, 146)
        self.app.processEvents()
        self.assertEqual(veil.size(), self.owner.size())
        self.assertGreater(veil.revision, rev)
        sample = veil.sample(QPoint(-100, -90), QSize(420, 360)).toImage()
        for x in (0, 101, 419):
            for y in (0, 91, 359):
                self.assertEqual(sample.pixelColor(x, y).alpha(), 255)
        appearance.apply(dict(theme='dark', reduced=True, quality='balanced'))
        self.app.processEvents()
        self.sheet.grab()
        self.assertNotEqual(self.sheet._film.cacheKey(), key)
        self.assertFalse(veil.image.isNull())

    def test_solid_and_compatibility_skip_capture(self):
        for options in (dict(solid=True), dict(quality='flat')):
            appearance.apply(dict(theme='light', reduced=True, **options))
            with patch.object(frost, 'capture') as capture:
                self.sheet.open()
                self.app.processEvents()
                self.assertTrue(self.owner._frost.image.isNull())
                self.assertTrue(self.owner._frost.isVisible())
                frame = self.sheet.grab().toImage()
                self.assertEqual(frame.pixelColor(frame.rect().center()).alpha(), 255)
                self.sheet.reject()
                capture.assert_not_called()
