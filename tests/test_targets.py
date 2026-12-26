"""Synthetic Win32 messages and process results. No input listeners or real clicks."""
import ctypes as ct
from ctypes import wintypes as wt
import os
import sys
import unittest
from unittest.mock import Mock, call, patch

import targets as t

APP = r'C:\Apps\Example\Editor.exe'


class TargetTests(unittest.TestCase):
    def setUp(self):
        self.win = Mock()
        self.win.foreground.return_value = 201
        self.win.at_point.return_value = 202
        self.win.cursor.return_value = True
        self.win.open.side_effect = lambda _access, _inherit, pid: pid+100
        self.front, self.under = os.getpid()+1, os.getpid()+2
        self.paths = {self.front: APP, self.under: APP}

        def pid(window, result):
            result._obj.value = self.front if window == 201 else self.under
            return 42

        def image(handle, flags, path, size):
            path.value = self.paths.get(handle-100, '')
            return bool(path.value)

        self.win.process_id.side_effect = pid
        self.win.image.side_effect = image
        patcher = patch.object(t, '_win', self.win)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_full_path_comparison(self):
        self.assertTrue(t.matches(APP, 'c:/apps/example/EDITOR.EXE'))
        self.assertTrue(t.matches(APP, '\\\\?\\'+APP))
        self.assertTrue(t.matches(r'\\host\share\Editor.exe', r'\\?\UNC\host\share\Editor.exe'))
        for bad in ('', None, 'Editor.exe', r'\Editor.exe', 'C:Editor.exe', r'D:\Editor.exe',
                    'C:/Apps/Other/Editor.exe', APP+'\0', 'C:/Apps/other.bat'):
            self.assertFalse(t.matches(APP, bad))
        self.assertFalse(t.matches('', ''))
        self.assertFalse(t.matches('Editor.exe', 'Editor.exe'))

    def test_unrestricted_path_still_uses_local_ui_guard(self):
        fake = Mock()
        with patch.dict(sys.modules, {'inputs': fake}):
            for value in (False, True):
                fake.output_allowed.return_value = value
                self.assertIs(t.allowed(''), value)
        self.win.foreground.assert_not_called()

    def test_foreground_and_point_must_both_match(self):
        self.assertTrue(t.allowed(APP))
        self.assertEqual(t.foreground_path(), APP)
        self.assertEqual(self.win.close.call_count, 3)
        self.paths[self.under] = r'D:\Other\Editor.exe'
        self.assertFalse(t.allowed(APP))
        self.paths[self.under], self.paths[self.front] = APP, ''
        self.assertFalse(t.allowed(APP))
        self.assertFalse(t.foreground_path())
        self.assertEqual(self.win.open.call_count, self.win.close.call_count)

    def test_same_pid_only_queried_once_and_focus_changes_rejected(self):
        self.under = self.front
        self.assertTrue(t.allowed(APP))
        self.win.open.assert_called_once_with(0x1000, False, self.front)
        self.win.foreground.side_effect = [201, 203]
        self.assertFalse(t.allowed(APP))
        self.win.foreground.side_effect = None
        self.win.at_point.side_effect = [202, 204]
        self.assertFalse(t.allowed(APP))

    def test_unknown_or_self_target_fails_closed(self):
        self.win.cursor.return_value = False
        self.assertFalse(t.allowed(APP))
        self.win.cursor.return_value = True
        self.win.at_point.return_value = None
        self.assertFalse(t.allowed(APP))
        self.win.at_point.return_value = 202
        self.win.open.side_effect = None
        self.win.open.return_value = 0
        self.assertFalse(t.allowed(APP))
        self.win.open.return_value = 44
        self.win.image.side_effect = OSError()
        self.assertFalse(t.allowed(APP))
        self.win.close.assert_called_once_with(44)
        self.front = os.getpid()
        self.assertFalse(t.allowed(APP))
        self.assertFalse(t.foreground_path())

    def test_queued_foreground_events_preserve_a_brief_switch(self):
        paths = []
        self.win.watch_foreground.return_value = 71
        self.paths[self.under] = other = r'D:\Other\Editor.exe'
        monitor = t.SafetyMonitor(self.fail, paths.append)
        self.addCleanup(monitor.close)
        self.assertTrue(monitor.register(21))
        proc = self.win.watch_foreground.call_args.args[3]
        self.win.watch_foreground.assert_called_once_with(3, 3, None, proc, 0, 0, 0)
        self.assertEqual(paths, [])
        # Window 201 is already back in front by the time the events arrive.
        proc(71, 3, 202, 0, 0, 5, 1)
        proc(71, 3, 201, 0, 0, 6, 2)
        self.assertEqual(paths, [other, APP])
        self.win.foreground.assert_not_called()
        proc(71, 3, 0, 0, 0, 0, 3)
        self.win.image.side_effect = OSError()
        proc(71, 3, 201, 0, 0, 6, 4)
        self.front = os.getpid()
        proc(71, 3, 201, 0, 0, 6, 5)
        self.assertEqual(paths, [other, APP, '', '', ''])
        self.assertEqual(self.win.open.call_count, self.win.close.call_count)

    def test_foreground_window_reuse_is_unknown(self):
        paths = []
        self.win.watch_foreground.return_value = 77
        monitor = t.SafetyMonitor(self.fail, paths.append)
        self.addCleanup(monitor.close)
        self.assertTrue(monitor.register(21))
        proc = self.win.watch_foreground.call_args.args[3]
        with patch.object(t, '_pid', side_effect=[self.front, self.under]):
            proc(77, 3, 201, 0, 0, 6, 4)
        self.assertEqual(paths, [''])


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.win = Mock()
        self.win.watch_session.return_value = True
        self.win.watch_device.side_effect = [101, 102, 103, 104]
        patcher = patch.object(t, '_win', self.win)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.events = []
        self.monitor = t.SafetyMonitor(self.events.append)
        self.addCleanup(self.monitor.close)
        self.assertTrue(self.monitor.register(21))

    def test_pyside_pointer_without_declared_length(self):
        from shiboken6 import VoidPtr
        msg = wt.MSG()
        msg.hWnd, msg.message, msg.wParam = 21, 0x02B1, 7
        self.monitor.native_event(VoidPtr(ct.addressof(msg)))
        self.assertEqual(self.events, ['系统锁屏'])

    def emit(self, code, event, data=None, hwnd=21):
        msg = wt.MSG()
        msg.hWnd, msg.message, msg.wParam = hwnd, code, event
        msg.lParam = ct.addressof(data) if data is not None else 0
        self.monitor.native_event(ct.addressof(msg))

    def test_locks_and_sleep_only(self):
        self.emit(0x2B1, 7, hwnd=22)
        self.emit(0x2B1, 7)
        self.emit(0x2B1, 8)
        self.emit(0x218, 4)
        self.emit(0x218, 18)
        self.assertEqual(self.events, ['系统锁屏', '系统休眠'])

    def test_keyboard_and_mouse_removal_only(self):
        data = t._DeviceInterface()
        data.size = ct.sizeof(data)
        data.kind = 5
        self.emit(0x219, 0x8004, data)
        self.emit(0x219, 0x8004)
        for guid in t._INPUT_CLASSES:
            data.guid[:] = guid
            self.emit(0x219, 0x8000, data)
            self.emit(0x219, 0x8004, data)
        data.kind = 2
        self.emit(0x219, 0x8004, data)
        data.kind, data.size = 5, 12
        self.emit(0x219, 0x8004, data)
        self.assertEqual(self.events, ['输入设备已断开']*2)

    def test_reregister_releases_every_registration_once(self):
        self.assertTrue(self.monitor.register(22))
        self.emit(0x2B1, 7)
        self.emit(0x2B1, 7, hwnd=22)
        self.monitor.close()
        self.monitor.close()
        self.emit(0x2B1, 7, hwnd=22)
        self.assertEqual(self.events, ['系统锁屏'])
        self.assertEqual(self.win.unwatch_session.call_args_list, [call(21), call(22)])
        self.assertEqual(self.win.unwatch_device.call_args_list, [call(i) for i in range(101, 105)])
        self.win.watch_foreground.assert_not_called()

    def test_foreground_hook_release_and_stale_events(self):
        self.win.watch_device.side_effect = None
        self.win.watch_foreground.side_effect = [71, 72, None]
        monitor = t.SafetyMonitor(self.fail, self.events.append)
        self.addCleanup(monitor.close)
        self.assertTrue(monitor.register(22))
        proc = self.win.watch_foreground.call_args.args[3]
        self.assertTrue(monitor.register(23))
        proc(71, 3, 0, 0, 0, 0, 1)
        proc(72, 4, 0, 0, 0, 0, 2)
        self.assertEqual(self.events, [])
        proc(72, 3, 0, 0, 0, 0, 3)
        self.assertEqual(self.events, [''])
        self.assertFalse(monitor.register(24))
        monitor.close()
        monitor.close()
        proc(72, 3, 0, 0, 0, 0, 4)
        self.assertEqual(self.events, [''])
        self.assertEqual(self.win.unwatch_foreground.call_args_list, [call(71), call(72)])

    def test_partial_registration_cleanup(self):
        self.win.watch_session.return_value = False
        self.win.watch_device.side_effect = [None, 107]
        self.assertFalse(self.monitor.register(23))
        self.monitor.close()
        self.win.unwatch_session.assert_called_once_with(21)
        self.win.unwatch_device.assert_called_with(107)
