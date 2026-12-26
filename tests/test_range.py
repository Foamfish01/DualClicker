"""Exercise both speed handles with local Qt events and no input hooks."""
import os
import unittest
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPixmap
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget

from speed_range import Range, _spring, _surface


class RangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.created_app = QApplication.instance() is None
        cls.app = QApplication.instance() or QApplication(['range-test'])

    @classmethod
    def tearDownClass(cls):
        if cls.created_app:
            cls.app.shutdown()

    def setUp(self):
        self.window = QWidget()
        self.addCleanup(self.window.close)
        layout = QVBoxLayout(self.window)
        self.before, self.after = QPushButton(), QPushButton()
        self.slider = Range('#347fff')
        self.slider.values = 8.25, 12.75
        for widget in (self.before, self.slider, self.after):
            layout.addWidget(widget)
        self.window.resize(340, 140)
        self.window.show()
        self.app.processEvents()

    def handle(self, high=False):
        x = self.slider.position(self.slider.values[int(high)], high)
        return QPoint(round(x), self.slider.height() // 2)

    def drag(self, start, end):
        QTest.mousePress(self.slider, Qt.LeftButton, pos=start)
        QTest.mouseMove(self.slider, end)
        QTest.mouseRelease(self.slider, Qt.LeftButton, pos=end)

    def move_with_precision(self, x, fine):
        pos = QPointF(x, 16)
        event = QMouseEvent(QEvent.MouseMove, pos, self.slider.mapToGlobal(pos),
                            Qt.NoButton, Qt.LeftButton, Qt.ShiftModifier if fine else Qt.NoModifier)
        self.app.sendEvent(self.slider, event)

    def test_handle_click_preserves_decimal_values_without_emitting(self):
        changes = QSignalSpy(self.slider.edited)
        for pair in ((8.25, 12.75), (6.25, 6.25), (99.99, 100)):
            self.slider.values = pair
            for high in (False, True):
                QTest.mouseClick(self.slider, Qt.LeftButton, pos=self.handle(high))
                self.assertEqual(self.slider.values, pair)
        self.assertEqual(changes.count(), 0)

    def test_fixed_handles_can_separate_and_rejoin_from_either_side(self):
        s = self.slider
        s.values = 6.25, 6.25
        self.assertEqual(self.handle(True).x() - self.handle().x(), 20)
        self.assertFalse(s.grab().isNull())
        left, right = QPoint(1, 16), QPoint(s.width() - 1, 16)
        self.drag(self.handle(), left)
        self.assertEqual(s.values, (1, 6.25))
        self.drag(self.handle(), right)
        self.assertEqual(s.values, (6.25, 6.25))
        self.drag(self.handle(True), right)
        self.assertEqual(s.values, (6.25, 100))
        self.drag(self.handle(True), left)
        self.assertEqual(s.values, (6.25, 6.25))

    def test_span_drag_clamps_without_losing_fractional_width(self):
        for x, expected in ((1, (1, 5.5)), (self.slider.width() - 1, (95.5, 100))):
            self.slider.values = 8.25, 12.75
            middle = (self.handle() + self.handle(True)) / 2
            self.drag(middle, QPoint(x, 16))
            self.assertEqual(self.slider.values, expected)

    def test_keyboard_navigation_and_pointer_handoff(self):
        s = self.slider
        self.before.setFocus()
        QTest.keyClick(self.before, Qt.Key_Tab)
        self.assertTrue(s.keyboard_focus)
        QTest.keyClick(s, Qt.Key_Right)
        self.assertEqual(s.values, (9.25, 12.75))
        QTest.keyClick(s, Qt.Key_Tab)
        QTest.keyClick(s, Qt.Key_Left, Qt.ShiftModifier)
        self.assertEqual(s.values, (9.25, 12.74))
        QTest.keyClick(s, Qt.Key_Right, Qt.ControlModifier)
        self.assertEqual(s.values, (10.25, 13.74))
        QTest.keyClick(s, Qt.Key_Tab)
        self.assertTrue(self.after.hasFocus())
        QTest.keyClick(self.after, Qt.Key_Backtab)
        QTest.keyClick(s, Qt.Key_End)
        self.assertEqual(s.values, (10.25, 100))
        QTest.mouseClick(s, Qt.LeftButton, pos=self.handle())
        self.assertFalse(s.keyboard_focus)
        QTest.keyClick(s, Qt.Key_Left)
        self.assertEqual(s.values, (10.25, 100))

    def test_cancel_drag_restores_original_pair_and_notifies_owner(self):
        s = self.slider
        for cancel in ('esc', 'deactivate', 'lost-grab'):
            with self.subTest(cancel=cancel):
                changes = QSignalSpy(s.edited)
                end = QPoint(1, 16)
                QTest.mousePress(s, Qt.LeftButton, pos=self.handle())
                QTest.mouseMove(s, end)
                self.assertEqual(s.values, (1, 12.75))
                if cancel == 'esc':
                    QTest.keyClick(self.window, Qt.Key_Escape)
                else:
                    event = QEvent.WindowDeactivate if cancel == 'deactivate' else QEvent.UngrabMouse
                    self.app.sendEvent(s, QEvent(event))
                QTest.mouseRelease(s, Qt.LeftButton, pos=end)
                self.assertIsNone(s.drag)
                self.assertEqual(s.values, (8.25, 12.75))
                self.assertEqual(changes.at(changes.count() - 1), [8.25, 12.75])

    @patch('glass.motion_enabled', return_value=False)
    def test_reduced_motion_keeps_dragging_without_animation(self, _motion):
        s = self.slider
        QTest.mousePress(s, Qt.LeftButton, pos=self.handle())
        QTest.mouseMove(s, QPoint(1, 16))
        self.assertEqual(s.values, (1, 12.75))
        self.assertFalse(s._timer.isActive())
        self.assertEqual((s._press, s._speed), (0, 0))
        QTest.mouseRelease(s, Qt.LeftButton, pos=QPoint(1, 16))
        self.assertFalse(s._timer.isActive())

    def test_animation_settles_while_held_and_after_release(self):
        s = self.slider
        with (patch('glass.motion_enabled', return_value=True),
              patch('speed_range.perf_counter', return_value=10.) as clock):
            QTest.mousePress(s, Qt.LeftButton, pos=self.handle())
            self.assertTrue(s._timer.isActive())
            clock.return_value += .5
            s._advance()
            self.assertFalse(s._timer.isActive())
            self.assertEqual(s._press, 1.)
            QTest.mouseRelease(s, Qt.LeftButton, pos=self.handle())
            self.assertTrue(s._timer.isActive())
            clock.return_value += .5
            s._advance()
            self.assertFalse(s._timer.isActive())
            self.assertEqual(s._press, 0.)

    def test_mid_drag_precision_switch_does_not_reset_fraction_or_cancel_point(self):
        s = self.slider
        for part in ('low', 'both', 'high'):
            with self.subTest(part=part):
                original = (5.25, 60.75)
                s.values = original
                start = (self.handle() + self.handle(True))/2 if part == 'both' else self.handle(part == 'high')
                QTest.mousePress(s, Qt.LeftButton, pos=start)
                x = start.x() + 9
                self.move_with_precision(x, False)
                coarse = s.values
                self.move_with_precision(x, True)
                self.assertEqual(s.values, coarse)
                self.move_with_precision(x+2, True)
                fine = s.values
                self.assertNotEqual(coarse, fine)
                self.move_with_precision(x+2, False)
                self.assertEqual(s.values, fine)
                QTest.keyClick(self.window, Qt.Key_Escape)
                QTest.mouseRelease(s, Qt.LeftButton, pos=start)
                self.assertEqual(s.values, original)

    def test_tip_is_temporary_and_clear_of_both_handles(self):
        s = self.slider
        self.before.setFocus()
        QTest.keyClick(self.before, Qt.Key_Tab)
        QTest.keyClick(s, Qt.Key_Right, Qt.ShiftModifier)
        self.assertEqual(s._readout, '8.26')
        self.assertTrue(s._dismiss.isActive())
        for lo, hi in ((11, 31), (130, 169), (11, 300), (280, 300)):
            rect = s._tip_bounds(lo, hi, 86)
            self.assertFalse(rect.isEmpty())
            self.assertTrue(s.rect().contains(rect.toAlignedRect()))
            for x in (lo, hi):
                self.assertTrue(rect.left() >= x + 16 or rect.right() <= x - 16)
        QTest.keyClick(s, Qt.Key_Escape)
        self.assertEqual(s._tip_alpha, 0.)
        self.assertFalse(s._dismiss.isActive())

    def test_flat_mode_bypasses_refraction_and_theme_invalidates_cache(self):
        s = self.slider
        with (patch('glass.QUALITY', 'flat'), patch('glass.DARK', True),
              patch('glass.scene', create=True) as scene,
              patch.object(s, '_refract', wraps=s._refract) as refract):
            s.values = 1., 100.
            s.grab()
            scene.assert_not_called()
            self.assertFalse(s._patches)
            refract.assert_not_called()
            dark_key = s._cache
            with patch('glass.DARK', False):
                s.grab()
                self.assertNotEqual(dark_key, s._cache)
                refract.assert_not_called()
        with patch('glass.QUALITY', 'fine'), patch('glass.SOLID', False):
            s.grab()
            self.assertEqual(len(s._patches), 2)

    def test_capsules_join_only_up_close_and_keep_separate_centres(self):
        left = QRectF(12, 3, 17.6, 24.5)
        for separation, linked in ((20, True), (23, True), (29, False)):
            right = left.translated(separation, 0)
            path = _surface(left, right)
            self.assertTrue(path.contains(left.center()))
            self.assertTrue(path.contains(right.center()))
            self.assertEqual(path.contains((left.center()+right.center())/2), linked)
            self.assertFalse(path.contains(left.topLeft()))

    def test_high_dpi_scene_is_refracted_and_cache_tracks_origin_and_pixels(self):
        s = self.slider
        s.values = 1., 100.
        origin = QPointF(30., 10.)
        source = QPixmap(840, 180)
        source.setDevicePixelRatio(2.)
        blue, gold = QColor('#1666bf'), QColor('#f0b009')
        source.fill(blue)
        # The stripe lies just inside the unmagnified sample position.
        x = origin.x()+s.position(1.)
        with QPainter(source) as p:
            p.fillRect(QRectF(x, 0, 4.5, 90), gold)

        def sample():
            patch_image = s._patches[0]
            d = patch_image.width()/26.
            return patch_image.pixelColor(round(18*d), round(8*d))

        with (patch('glass.QUALITY', 'fine'), patch('glass.SOLID', False),
              patch('glass.scene', return_value=(source, origin), create=True),
              patch.object(s, '_refract', wraps=s._refract) as refract):
            s.grab()
            self.assertEqual(source.toImage().pixelColor(round(2*(x+5)), 40), blue)
            self.assertGreater(sample().red(), 190)
            s.grab()
            self.assertEqual(refract.call_count, 2)
            origin.setX(origin.x()+12)
            s.grab()
            self.assertEqual(sample(), blue)
            previous = s._patches[0]
            source.fill(gold)
            s.grab()
            self.assertEqual(sample(), gold)
            self.assertEqual(previous.pixelColor(30, 24), blue)
            self.assertEqual(refract.call_count, 6)

    def test_spring_is_frame_rate_independent_and_settles_after_a_stall(self):
        def sample(hz):
            x, v = 0., 0.
            for _ in range(hz // 12):
                x, v = _spring(x, v, 1., 1/hz, 51.)
            return x, v
        a, b = sample(60), sample(144)
        self.assertAlmostEqual(a[0], b[0])
        self.assertAlmostEqual(a[1], b[1])
        self.assertEqual(_spring(*b, 0., .25, 51.), (0., 0.))
