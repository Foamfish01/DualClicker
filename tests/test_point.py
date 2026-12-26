"""Synthetic desktop for fixed-position checks. Never move the system pointer."""
from ctypes import wintypes as wt
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import Qt, QEvent, QPointF
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

import point
import targets

APP = r'C:\Tools\Canvas.exe'
ORIGIN, PIN, NEAR = (-1180, 220), (-930, 440), (-929, 440)
ROOT, SOURCE, CHILD = 101, 102, 103
PID = os.getpid()+11


class Desktop:
    """The production ctypes callers write into these actual POINT/RECT/DWORDs."""

    def __init__(self):
        self.pos = ORIGIN
        self.front = ROOT
        self.windows = {ORIGIN: SOURCE, PIN: CHILD, NEAR: CHILD}
        self.parents = {ROOT: ROOT, SOURCE: ROOT, CHILD: ROOT}
        self.owners = {hwnd: PID for hwnd in self.parents}
        self.bounds = (-1400, 20, -500, 920)
        self.app = APP
        self.opened, self.closed, self.moves = [], [], []
        self.after_move = None

    def cursor(self, result):
        if self.pos is None:
            return False
        assert isinstance(result._obj, wt.POINT)
        result._obj.x, result._obj.y = self.pos
        return True

    def foreground(self):
        return self.front

    def at_point(self, xy):
        assert isinstance(xy, wt.POINT)
        return self.windows.get((xy.x, xy.y))

    def process_id(self, hwnd, pid):
        assert isinstance(pid._obj, wt.DWORD)
        pid._obj.value = self.owners.get(hwnd, 0)
        return int(bool(pid._obj.value))

    def root(self, hwnd, kind):
        assert kind == 2
        return self.parents.get(hwnd)

    def rect(self, hwnd, result):
        if hwnd not in self.parents.values() or self.bounds is None:
            return False
        r = result._obj
        assert isinstance(r, wt.RECT)
        r.left, r.top, r.right, r.bottom = self.bounds
        return True

    def move(self, x, y):
        self.pos = (x, y)
        self.moves.append(self.pos)
        if self.after_move:
            self.after_move()
        return True

    def open(self, access, inherit, pid):
        assert (access, inherit) == (0x1000, False)
        if pid != PID:
            return 0
        self.opened.append(pid+1)
        return pid+1

    def image(self, handle, flags, path, size):
        assert handle == PID+1 and flags == 0
        assert isinstance(size._obj, wt.DWORD) and size._obj.value > len(self.app)
        path.value = self.app
        return bool(self.app)

    def close(self, handle):
        self.closed.append(handle)
        return True


class FixedPointTests(unittest.TestCase):
    def setUp(self):
        self.win = Desktop()
        native = patch.object(targets, '_win', self.win)
        native.start()
        self.addCleanup(native.stop)
        self.local = Mock(return_value=True)
        adapters = patch.dict(sys.modules, {'inputs': SimpleNamespace(output_allowed=self.local)})
        adapters.start()
        self.addCleanup(adapters.stop)
        self.target = point.window_at(PIN)
        self.fixed = point.FixedPoint(PIN, self.target)
        self.a, self.b = object(), object()

    def tearDown(self):
        self.assertEqual(self.win.opened, self.win.closed)

    def test_first_press_moves_once_then_new_press_can_reposition(self):
        self.assertEqual(self.target, (ROOT, PID, CHILD, *self.win.bounds))
        self.assertTrue(self.fixed.allows((self.a,), APP))
        self.assertEqual(self.win.pos, PIN)
        self.assertTrue(self.fixed.allows((self.a,), APP))
        self.win.pos = NEAR
        self.assertFalse(self.fixed.allows((self.a,), APP))
        self.assertEqual(self.win.moves, [PIN])
        self.assertTrue(self.fixed.allows((self.b,), APP))
        self.assertEqual(self.win.moves, [PIN, PIN])

    def test_overlapping_lanes_never_reclaim_a_moved_pointer(self):
        self.win.pos = PIN
        self.assertTrue(self.fixed.allows((self.a,), APP))
        self.win.pos = ORIGIN
        self.assertFalse(self.fixed.allows((self.a, self.b), APP))
        self.win.pos = PIN
        self.assertTrue(self.fixed.allows((self.a, self.b), APP))
        self.win.pos = NEAR
        self.assertFalse(self.fixed.allows((self.b,), APP))
        self.assertFalse(self.fixed.allows((self.a, self.b), APP))
        self.assertEqual(self.win.moves, [])

    def test_shared_alternating_hold_and_unrestricted_guard(self):
        self.local.return_value = False
        self.assertFalse(self.fixed.allows((self.a, self.a), ''))
        self.assertEqual(self.win.moves, [])
        self.local.return_value = True
        self.assertTrue(self.fixed.allows((self.a, self.a), ''))
        self.win.pos = ORIGIN
        self.assertFalse(self.fixed.allows((self.a, self.a), ''))
        self.assertEqual(self.win.moves, [PIN])
        self.assertEqual(self.win.opened, [])

    def test_unknown_cursor_window_or_empty_run_never_moves(self):
        self.assertFalse(self.fixed.allows((), APP))
        with patch.object(targets, '_win', None):
            self.assertFalse(self.fixed.allows((self.a,), APP))
            self.assertIsNone(point.cursor())
            self.assertIsNone(point.window_at(PIN))
        for pos in (None, (100, 200)):
            self.win.pos = pos
            self.assertFalse(self.fixed.allows((self.a,), APP))
        self.win.pos = ORIGIN
        self.win.bounds = None
        self.assertFalse(self.fixed.allows((self.a,), APP))
        self.assertEqual(self.win.moves, [])

    def test_cross_window_even_same_executable_and_foreground_mismatch(self):
        self.win.parents[SOURCE] = 201
        self.assertFalse(self.fixed.allows((self.a,), APP))
        self.win.parents[SOURCE] = ROOT
        self.win.owners[SOURCE] = PID+2
        self.assertFalse(self.fixed.allows((self.a,), APP))
        self.win.owners[SOURCE] = PID
        self.win.front = 201
        self.assertFalse(self.fixed.allows((self.a,), APP))
        self.assertEqual(self.win.moves, [])

    def test_target_identity_includes_child_pid_parent_and_bounds(self):
        for field, key, value in (('windows', PIN, SOURCE), ('owners', CHILD, PID+9),
                                  ('parents', CHILD, 202), ('owners', CHILD, os.getpid())):
            with self.subTest(field=field, value=value), patch.dict(getattr(self.win, field), {key: value}):
                self.assertFalse(self.fixed.allows((self.a,), APP))
        self.win.bounds = (-1400, 20, -499, 920)
        self.assertFalse(self.fixed.allows((self.a,), APP))
        self.assertEqual(self.win.moves, [])

    def test_target_authorization_required_before_and_after_reposition(self):
        for app in ('', r'D:\Tools\Canvas.exe'):
            self.win.app = app
            self.assertFalse(self.fixed.allows((self.a,), APP))
        self.assertEqual(self.win.moves, [])
        self.win.app = APP
        self.win.after_move = lambda: setattr(self.win, 'app', r'D:\Tools\Canvas.exe')
        self.assertFalse(self.fixed.allows((self.a,), APP))
        self.assertEqual(self.win.moves, [PIN])

    def test_move_failure_or_new_foreground_after_move_blocks_output(self):
        with patch.object(self.win, 'move', return_value=False) as move:
            self.assertFalse(self.fixed.allows((self.a,), APP))
            move.assert_called_once_with(*PIN)
        with patch.object(self.win, 'move', return_value=True):
            # The OS can clip the actual position to an active clipping rect.
            self.assertFalse(self.fixed.allows((self.a,), APP))
        self.win.after_move = lambda: setattr(self.win, 'front', 202)
        self.assertFalse(self.fixed.allows((self.b,), APP))
        self.assertEqual(self.win.moves, [PIN])

    def test_changed_child_during_move_is_rejected(self):
        self.win.after_move = lambda: self.win.windows.update({PIN: SOURCE})
        self.assertFalse(self.fixed.allows((self.a,), APP))
        self.assertEqual(self.win.moves, [PIN])

    def test_queued_foreground_switch_within_same_executable_stops(self):
        from auto_clicker import ClickerApp
        engine = SimpleNamespace(stop_all=Mock())
        owner = SimpleNamespace(is_quitting=False, point=self.fixed, engine=engine)
        paths = []
        monitor = targets.SafetyMonitor(self.fail, paths.append,
                                        lambda hwnd: ClickerApp.point_focus(owner, hwnd))
        # No native registration. Both events are delivered after focus returned.
        monitor._hook = 42
        self.win.owners[205] = PID
        self.assertEqual(self.win.foreground(), ROOT)
        monitor._foreground(42, 3, 205, 0, 0, 0, 1)
        monitor._foreground(42, 3, ROOT, 0, 0, 0, 2)
        self.assertEqual(paths, [APP, APP])
        engine.stop_all.assert_called_once_with('前台已切换')
        self.assertEqual(self.win.moves, [])

    def test_cursor_moved_during_initial_authorization_is_not_pulled_back(self):
        def check(_app):
            self.win.pos = NEAR
            return True

        with patch.object(targets, 'allowed', side_effect=check):
            self.assertFalse(self.fixed.allows((self.a,), APP))
        self.assertEqual(self.win.moves, [])

    def test_focus_switch_while_authorizing_cannot_redirect_pointer(self):
        def check(_app):
            self.win.front = ROOT + 1
            return True

        with patch.object(targets, 'allowed', side_effect=check):
            self.assertFalse(self.fixed.allows((self.a,), APP))
        self.assertEqual(self.win.moves, [])

    def test_cursor_moved_inside_same_child_during_final_check(self):
        def check(_app):
            if self.win.moves:
                self.win.pos = NEAR
            return True

        with patch.object(targets, 'allowed', side_effect=check):
            self.assertFalse(self.fixed.allows((self.a,), APP))
        self.assertEqual(self.win.moves, [PIN])


class PickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.own = QApplication.instance() is None
        cls.app = QApplication.instance() or QApplication(['point-test'])

    @classmethod
    def tearDownClass(cls):
        if cls.own:
            cls.app.shutdown()

    def setUp(self):
        self.win = Desktop()
        native = patch.object(targets, '_win', self.win)
        native.start()
        self.addCleanup(native.stop)
        self.win.pos = PIN

    @staticmethod
    def gesture(button=None):
        # Deliver a synthetic Qt event directly. Never show a modal window.
        def run(dialog):
            if button is None:
                dialog.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
            else:
                dialog.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, QPointF(1, 1),
                                                     QPointF(1, 1), button, Qt.NoButton, Qt.NoModifier))
            return dialog.result()
        return patch.object(point.Picker, 'exec', run)

    def test_cancel_and_unavailable_cursor_keep_existing_choice(self):
        from options import Tasks
        previous = point.FixedPoint(PIN, point.window_at(PIN))
        settings = SimpleNamespace(point=previous, set_point=Mock(), window=lambda: None)
        for button in (None, Qt.RightButton, Qt.MiddleButton, Qt.LeftButton):
            self.win.pos = None if button == Qt.LeftButton else PIN
            with self.subTest(button=button), self.gesture(button):
                Tasks.choose_point(settings)
                settings.set_point.assert_not_called()
                self.assertIs(settings.point, previous)
        self.assertEqual(self.win.moves, [])

    def test_selection_uses_physical_cursor_and_rejects_clicker_itself(self):
        with self.gesture(Qt.LeftButton):
            chosen = point.pick(None)
            self.assertEqual(chosen.xy, PIN)
            self.assertEqual(chosen.target, (ROOT, PID, CHILD, *self.win.bounds))
            self.win.owners[CHILD] = os.getpid()
            with self.assertRaises(ValueError):
                point.pick(None)
        self.assertEqual(self.win.moves, [])
