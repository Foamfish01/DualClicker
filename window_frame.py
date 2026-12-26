"""Keep Qt's alpha surface while letting Windows move, size and minimize it."""
import ctypes as ct
from ctypes import wintypes as wt
import sys

from PySide6.QtCore import QEvent, QObject, QEasingCurve, QTimer, QVariantAnimation, Qt
from PySide6.QtWidgets import QApplication, QLabel


_GWL_STYLE = -16
_WS_POPUP, _WS_OVERLAPPEDWINDOW = 0x80000000, 0x00CF0000
# FRAMECHANGED without moving, resizing, activating, or changing the Z-order.
_FRAME_FLAGS = 0x0020 | 0x0001 | 0x0002 | 0x0010 | 0x0004 | 0x0200
_WM_NCCALCSIZE, _WM_NCHITTEST = 0x83, 0x84
_WM_SYSCOMMAND, _SC_MINIMIZE, _SC_RESTORE = 0x112, 0xF020, 0xF120
_WM_SETTINGCHANGE, _WM_DWMCOMPOSITIONCHANGED, _WM_STYLECHANGED = 0x1A, 0x31E, 0x7D
_HTCLIENT, _HTCAPTION = 1, 2
# HTTOPLEFT ... HTBOTTOMRIGHT, arranged by row and column.
_HITS = ((13, 12, 14), (10, _HTCLIENT, 11), (16, 15, 17))


class _AnimationInfo(ct.Structure):
    _fields_ = [('size', wt.UINT), ('minimize', ct.c_int)]


class _MonitorInfo(ct.Structure):
    _fields_ = [('size', wt.DWORD), ('monitor', wt.RECT), ('work', wt.RECT), ('flags', wt.DWORD)]


def _bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, args
    return fn


class _Windows:
    def __init__(self):
        user = ct.WinDLL('user32')
        self.style = _bind(user, 'GetWindowLongW', wt.DWORD, wt.HWND, ct.c_int)
        self.set_style = _bind(user, 'SetWindowLongW', wt.DWORD, wt.HWND, ct.c_int, wt.DWORD)
        self.position = _bind(user, 'SetWindowPos', wt.BOOL, wt.HWND, wt.HWND,
                              ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT)
        self.send = _bind(user, 'SendMessageW', ct.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        self.to_client = _bind(user, 'ScreenToClient', wt.BOOL, wt.HWND, ct.POINTER(wt.POINT))
        self.zoomed = _bind(user, 'IsZoomed', wt.BOOL, wt.HWND)
        self.monitor = _bind(user, 'MonitorFromRect', wt.HANDLE, ct.POINTER(wt.RECT), wt.DWORD)
        self.info = _bind(user, 'GetMonitorInfoW', wt.BOOL, wt.HANDLE, ct.POINTER(_MonitorInfo))
        self.system = _bind(user, 'SystemParametersInfoW', wt.BOOL, wt.UINT, wt.UINT,
                            ct.c_void_p, wt.UINT)
        try:
            dwm = ct.WinDLL('dwmapi')
            self.composition = _bind(dwm, 'DwmIsCompositionEnabled', wt.LONG, ct.POINTER(wt.BOOL))
            self.attribute = _bind(dwm, 'DwmSetWindowAttribute', wt.LONG, wt.HWND,
                                   wt.DWORD, ct.c_void_p, wt.DWORD)
        except (OSError, AttributeError):
            self.attribute = None

    def install(self, hwnd):
        # GWL_STYLE is a DWORD even on x64. Leave WS_EX_LAYERED and TOPMOST
        # under Qt's control. Never call SetLayeredWindowAttributes on this HWND.
        previous = self.style(hwnd, _GWL_STYLE)
        if not previous:
            return False
        updated = (previous & ~_WS_POPUP) | _WS_OVERLAPPEDWINDOW
        if previous == updated:
            return True
        if not self.set_style(hwnd, _GWL_STYLE, updated):
            return False
        if self.position(hwnd, None, 0, 0, 0, 0, _FRAME_FLAGS):
            return True
        self.set_style(hwnd, _GWL_STYLE, previous)
        return False

    def motion(self):
        from glass import motion_enabled
        # SPI_GETANIMATION is separate from client-area animations.
        info = _AnimationInfo(ct.sizeof(_AnimationInfo), 0)
        return bool(motion_enabled() and self.system(0x48, info.size, ct.byref(info), 0)
                    and info.minimize)

    def transitions(self, hwnd, enabled):
        # DWMWA_TRANSITIONS_FORCEDISABLED grants permission. The compositor
        # still decides which surfaces and transitions are eligible.
        active = wt.BOOL()
        disabled = wt.BOOL(not enabled)
        return bool(self.attribute and self.composition(ct.byref(active)) == 0 and active.value
                    and self.attribute(hwnd, 3, ct.byref(disabled), ct.sizeof(disabled)) == 0)

    def fit_maximized(self, address):
        # Windows adds its invisible resize frame around a maximized window.
        # Both NCCALCSIZE_PARAMS and the simple form start with a RECT.
        rect = wt.RECT.from_address(address)
        info = _MonitorInfo(ct.sizeof(_MonitorInfo))
        if not self.info(self.monitor(ct.byref(rect), 2), ct.byref(info)):
            return
        work = info.work
        if (rect.left > work.left or rect.top > work.top or
                rect.right < work.right or rect.bottom < work.bottom):
            return
        rect.left, rect.top = work.left, work.top
        rect.right, rect.bottom = work.right, work.bottom


def _hit(widget, x, y, zoomed):
    """Local Qt logical coordinates. Corner and edge hits must precede caption."""
    if not zoomed:
        col = 0 if x < 9 else 2 if x >= widget.width()-9 else 1
        row = 0 if y < 9 else 2 if y >= widget.height()-9 else 1
        if row != 1 or col != 1:
            return _HITS[row][col]
    if y >= 64:
        return _HTCLIENT
    child = widget.childAt(int(x), int(y))
    if child is None or isinstance(child, QLabel) or child is getattr(widget, 'status', None):
        return _HTCAPTION
    return _HTCLIENT


def _backend():
    if sys.platform == 'win32' and QApplication.platformName() == 'windows':
        try:
            return _Windows()
        except (OSError, AttributeError):
            pass
    return None


class WindowFrame(QObject):
    """Forward the owner's nativeEvent here. None means continue with Qt."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self._win = _backend()
        self._hwnd = 0
        self._installed = self._fallback = self._issuing = False
        self._direction = ''
        if not self._win:
            return
        self._refresh = QTimer(self, singleShot=True)
        self._refresh.timeout.connect(self.refresh)
        self._fade = QVariantAnimation(self)
        self._fade.valueChanged.connect(owner.setWindowOpacity)
        self._fade.finished.connect(self._finish)
        owner.installEventFilter(self)
        self._refresh.start(0)

    def refresh(self):
        if not self._win:
            return
        # internalWinId() cannot accidentally recreate a window on destruction.
        self._hwnd = int(self.owner.internalWinId() or 0)
        if not self._hwnd:
            self._installed = self._fallback = False
            return
        # SetWindowPos synchronously sends WM_NCCALCSIZE.
        self._installed = True
        self._installed = self._win.install(self._hwnd)
        self._policy()

    def _policy(self):
        motion = self._win.motion()
        dwm = self._win.transitions(self._hwnd, motion and self._installed)
        self._fallback = motion and not (self._installed and dwm)
        if self._direction and not self._fallback:
            self._finish()

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Show:
            self.refresh()
        elif kind in (QEvent.WinIdChange, QEvent.StyleChange, QEvent.PaletteChange):
            self._refresh.start(0)
        elif kind == QEvent.WindowStateChange and event.oldState() & Qt.WindowMinimized:
            if self._fallback and not obj.isMinimized():
                self._animate('in')
        elif kind in (QEvent.Close, QEvent.Hide):
            self._cancel()
        return False

    def native_event(self, event_type, message):
        if not self._hwnd or message is None or event_type != b'windows_generic_MSG':
            return None
        # shiboken's unsized VoidPtr is false even for valid Win32 messages.
        address = int(message)
        if address < 65536:
            return None
        msg = wt.MSG.from_address(address)
        if msg.hWnd != self._hwnd:
            return None
        code = msg.message
        if code in (_WM_SETTINGCHANGE, _WM_DWMCOMPOSITIONCHANGED, _WM_STYLECHANGED):
            self._refresh.start(0)
        elif code == _WM_SYSCOMMAND and not self._issuing:
            command = msg.wParam & 0xFFF0
            if command in (_SC_MINIMIZE, _SC_RESTORE):
                self._policy()
                if command == _SC_MINIMIZE and self._fallback:
                    self._animate('out')
                    return True, 0
                if command == _SC_RESTORE:
                    self._cancel()
        elif self._installed:
            if code == _WM_NCCALCSIZE:
                if (msg.lParam >= 65536 and self._win.zoomed(self._hwnd)
                        and not self.owner.isFullScreen()):
                    self._win.fit_maximized(msg.lParam)
                return True, 0
            if code == _WM_NCHITTEST:
                point = wt.POINT(ct.c_short(msg.lParam).value, ct.c_short(msg.lParam >> 16).value)
                if self._win.to_client(self._hwnd, ct.byref(point)):
                    scale = self.owner.devicePixelRatioF()
                    return True, _hit(self.owner, point.x/scale, point.y/scale,
                                      self._win.zoomed(self._hwnd))
        return None

    def minimize(self):
        if self.owner.isMinimized():
            return
        self.refresh()
        if self._fallback:
            self._animate('out')
        else:
            self._minimize_now()

    def _minimize_now(self):
        if self._installed:
            self._issuing = True
            try:
                self._win.send(self._hwnd, _WM_SYSCOMMAND, _SC_MINIMIZE, 0)
            finally:
                self._issuing = False
        if not self.owner.isMinimized():
            self.owner.showMinimized()

    def restore(self):
        self._cancel()
        self.refresh()
        if self.owner.isMinimized():
            if self._installed and self.owner.isVisible():
                self._win.send(self._hwnd, _WM_SYSCOMMAND, _SC_RESTORE, 0)
            if self.owner.isMinimized():
                self.owner.setWindowState(self.owner.windowState() & ~Qt.WindowMinimized)
        self.owner.show()

    def _animate(self, direction):
        # When DWM is unavailable, only fade the actual widget. No fake taskbar
        # coordinates, captured desktop, extra overlay, or window geometry changes.
        if self._direction == direction:
            return
        if not self._direction:
            self._opacity = self.owner.windowOpacity()
        self._fade.stop()
        self._direction = direction
        closing = direction == 'out'
        start = self.owner.windowOpacity() if closing else self._opacity*.45
        end = self._opacity*.28 if closing else self._opacity
        self._fade.setDuration(92 if closing else 128)
        self._fade.setEasingCurve(QEasingCurve.InCubic if closing else QEasingCurve.OutCubic)
        self._fade.setStartValue(start)
        self._fade.setEndValue(end)
        self._fade.start()

    def _cancel(self):
        if self._direction:
            self._direction = ''
            self._fade.stop()
            self.owner.setWindowOpacity(self._opacity)

    def _finish(self):
        if self._direction == 'out' and self.owner.isVisible():
            self._minimize_now()
        self._cancel()
