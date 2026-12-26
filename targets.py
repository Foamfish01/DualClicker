"""Windows foreground/point checks and passive session/device notifications."""
import ctypes as ct
from ctypes import wintypes as wt
import ntpath
import os
from uuid import UUID


# Register the two input interface classes, not generic USB or HID devices.
# https://learn.microsoft.com/windows-hardware/drivers/install/guid-devinterface-keyboard
# https://learn.microsoft.com/windows-hardware/drivers/install/guid-devinterface-mouse
_INPUT_CLASSES = (
    UUID('884b96c3-56ef-11d1-bc8c-00a0c91405dd').bytes_le,
    UUID('378de44c-56ef-11d1-bc8c-00a0c91405dd').bytes_le,
)
_QUERY_LIMITED_INFORMATION = 0x1000
_WM_WTSSESSION_CHANGE, _WTS_SESSION_LOCK = 0x02B1, 7
_WM_POWERBROADCAST, _PBT_APMSUSPEND = 0x0218, 4
_WM_DEVICECHANGE, _DBT_DEVICEREMOVECOMPLETE = 0x0219, 0x8004
_DBT_DEVTYP_DEVICEINTERFACE = 5
_EVENT_SYSTEM_FOREGROUND = 0x0003
_WINEVENT_OUTOFCONTEXT = 0
_WinEventProc = getattr(ct, 'WINFUNCTYPE', ct.CFUNCTYPE)(
    None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)


class _DeviceInterface(ct.Structure):
    _fields_ = [('size', wt.DWORD), ('kind', wt.DWORD), ('reserved', wt.DWORD),
                ('guid', ct.c_ubyte * 16), ('name', wt.WCHAR * 1)]


class _Windows:
    def __init__(self):
        user, kernel, wts = (ct.WinDLL(name) for name in ('user32', 'kernel32', 'wtsapi32'))

        def bind(dll, name, result, *args):
            fn = getattr(dll, name)
            fn.argtypes, fn.restype = args, result
            return fn

        self.foreground = bind(user, 'GetForegroundWindow', wt.HWND)
        self.root = bind(user, 'GetAncestor', wt.HWND, wt.HWND, wt.UINT)
        self.rect = bind(user, 'GetWindowRect', wt.BOOL, wt.HWND, ct.POINTER(wt.RECT))
        self.move = bind(user, 'SetCursorPos', wt.BOOL, ct.c_int, ct.c_int)
        self.cursor = bind(user, 'GetCursorPos', wt.BOOL, ct.POINTER(wt.POINT))
        self.at_point = bind(user, 'WindowFromPoint', wt.HWND, wt.POINT)
        self.process_id = bind(user, 'GetWindowThreadProcessId', wt.DWORD,
                               wt.HWND, ct.POINTER(wt.DWORD))
        self.open = bind(kernel, 'OpenProcess', wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
        self.image = bind(kernel, 'QueryFullProcessImageNameW', wt.BOOL, wt.HANDLE,
                          wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD))
        self.close = bind(kernel, 'CloseHandle', wt.BOOL, wt.HANDLE)
        self.watch_session = bind(wts, 'WTSRegisterSessionNotification', wt.BOOL,
                                  wt.HWND, wt.DWORD)
        self.unwatch_session = bind(wts, 'WTSUnRegisterSessionNotification', wt.BOOL, wt.HWND)
        self.watch_device = bind(user, 'RegisterDeviceNotificationW', wt.HANDLE,
                                 wt.HANDLE, wt.LPVOID, wt.DWORD)
        self.unwatch_device = bind(user, 'UnregisterDeviceNotification', wt.BOOL, wt.HANDLE)
        self.watch_foreground = bind(user, 'SetWinEventHook', wt.HANDLE,
                                     wt.DWORD, wt.DWORD, wt.HMODULE, _WinEventProc,
                                     wt.DWORD, wt.DWORD, wt.DWORD)
        self.unwatch_foreground = bind(user, 'UnhookWinEvent', wt.BOOL, wt.HANDLE)


_win = _Windows() if os.name == 'nt' else None


def _path_key(path):
    # Never compare just the filename, resolve relative paths against the
    # clicker's directory, or access a network path for a string comparison.
    if not isinstance(path, str) or not path or '\0' in path:
        return ''
    path = ntpath.normcase(path)
    if path.startswith('\\\\?\\unc\\'):
        path = '\\\\' + path[8:]
    elif path.startswith('\\\\?\\'):
        path = path[4:]
    drive, tail = ntpath.splitdrive(path)
    if not drive or not tail.startswith('\\') or not tail.endswith('.exe'):
        return ''
    return ntpath.normpath(path)


def matches(a: str, b: str) -> bool:
    """Compare complete absolute executable paths, rejecting unknown values."""
    key = _path_key(a)
    return bool(key and key == _path_key(b))


def _pid(hwnd):
    pid = wt.DWORD()
    if hwnd and _win.process_id(hwnd, ct.byref(pid)) and pid.value != os.getpid():
        return pid.value
    return 0


def _executable(pid):
    if not pid:
        return ''
    handle = _win.open(_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ''
    try:
        size = wt.DWORD(32768)
        path = ct.create_unicode_buffer(size.value)
        return path.value if _win.image(handle, 0, path, ct.byref(size)) else ''
    finally:
        _win.close(handle)


def foreground_path() -> str:
    if _win is None:
        return ''
    try:
        window = _win.foreground()
        pid = _pid(window)
        path = _executable(pid)
        return path if path and _win.foreground() == window and _pid(window) == pid else ''
    except OSError:
        return ''


def _targets():
    point = wt.POINT()
    foreground = _win.foreground()
    if not foreground or not _win.cursor(ct.byref(point)):
        return None
    under = _win.at_point(point)
    pid, hit = _pid(foreground), _pid(under)
    if not pid or not hit:
        return None
    return foreground, under, pid, hit


def allowed(target_path: str) -> bool:
    """Check both windows immediately before output. Do not cache PID mappings."""
    if target_path == '':
        from inputs import output_allowed
        return output_allowed()
    target = _path_key(target_path)
    if not target or _win is None:
        return False
    try:
        initial = _targets()
        if not initial:
            return False
        _, _, front, under = initial
        if target != _path_key(_executable(front)):
            return False
        if under != front and target != _path_key(_executable(under)):
            return False
        # Reject a focus/point change during potentially slow path queries.
        return _targets() == initial
    except OSError:
        return False


class SafetyMonitor:
    """Register and close on the Qt message-loop thread. No raw input streams."""
    def __init__(self, callback, on_foreground=None, on_window=None):
        self.callback = callback
        self.on_foreground = on_foreground
        self.on_window = on_window
        self.hwnd = 0
        self._session = False
        self._devices = []
        self._hook = None
        # Hold the ctypes callback for the entire lifetime of the native hook.
        self._proc = _WinEventProc(self._foreground) if on_foreground is not None else None

    def _foreground(self, hook, event, window, _object, _child, _thread, _time):
        if not self._hook or hook != self._hook or event != _EVENT_SYSTEM_FOREGROUND:
            return
        # An out-of-context event is queued. Resolve its HWND, not the current
        # foreground, or a fast switch away and back could look like two matches.
        if self.on_window:
            self.on_window(window)
        try:
            pid = _pid(window)
            path = _executable(pid)
            if not _path_key(path) or _pid(window) != pid:
                path = ''
        except OSError:
            path = ''
        if hook == self._hook:
            self.on_foreground(path)

    def register(self, hwnd: int) -> bool:
        self.close()
        if not hwnd or _win is None:
            return False
        self.hwnd = int(hwnd)
        # NOTIFY_FOR_THIS_SESSION and DEVICE_NOTIFY_WINDOW_HANDLE are both 0.
        self._session = bool(_win.watch_session(self.hwnd, 0))
        for guid in _INPUT_CLASSES:
            device = _DeviceInterface()
            device.size = ct.sizeof(device)
            device.kind = _DBT_DEVTYP_DEVICEINTERFACE
            device.guid[:] = guid
            token = _win.watch_device(self.hwnd, ct.byref(device), 0)
            if token:
                self._devices.append(token)
        if self._proc is not None:
            self._hook = _win.watch_foreground(
                _EVENT_SYSTEM_FOREGROUND, _EVENT_SYSTEM_FOREGROUND, None,
                self._proc, 0, 0, _WINEVENT_OUTOFCONTEXT)
        return (self._session and len(self._devices) == len(_INPUT_CLASSES)
                and (self._proc is None or bool(self._hook)))

    def close(self):
        if self._hook:
            hook, self._hook = self._hook, None
            _win.unwatch_foreground(hook)
        if self._session:
            _win.unwatch_session(self.hwnd)
            self._session = False
        for token in self._devices:
            _win.unwatch_device(token)
        self._devices.clear()
        self.hwnd = 0

    def native_event(self, message):
        if not self.hwnd or message is None:
            return
        try:
            # A Qt VoidPtr can have no declared length even for a valid address.
            address = int(message)
            if address < 65536:
                return
            msg = wt.MSG.from_address(address)
            if msg.hWnd != self.hwnd:
                return
            event = msg.message, msg.wParam
            if event == (_WM_WTSSESSION_CHANGE, _WTS_SESSION_LOCK):
                reason = '系统锁屏'
            elif event == (_WM_POWERBROADCAST, _PBT_APMSUSPEND):
                reason = '系统休眠'
            elif event == (_WM_DEVICECHANGE, _DBT_DEVICEREMOVECOMPLETE):
                if msg.lParam < 65536:
                    return
                data = _DeviceInterface.from_address(msg.lParam)
                if (data.size < _DeviceInterface.name.offset
                        or data.kind != _DBT_DEVTYP_DEVICEINTERFACE
                        or bytes(data.guid) not in _INPUT_CLASSES):
                    return
                reason = '输入设备已断开'
            else:
                return
        except (OSError, TypeError, ValueError):
            return
        self.callback(reason)
