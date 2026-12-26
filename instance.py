"""One Windows launch per user and interactive session, with a wake-up signal."""
import ctypes as ct
from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR, LPVOID, LPWSTR

from PySide6.QtCore import QObject, QWinEventNotifier, Signal, Slot
from shiboken6 import VoidPtr


class _SecurityAttributes(ct.Structure):
    _fields_ = [('length', DWORD), ('descriptor', LPVOID), ('inherit', BOOL)]


def _api(library, name, result, *arguments):
    function = getattr(library, name)
    function.argtypes, function.restype = arguments, result
    return function


_kernel = ct.WinDLL('kernel32', use_last_error=True)
_advapi = ct.WinDLL('advapi32', use_last_error=True)
_token_info = _api(_advapi, 'GetTokenInformation', BOOL, HANDLE, DWORD, LPVOID,
                   DWORD, ct.POINTER(DWORD))
_sid_string = _api(_advapi, 'ConvertSidToStringSidW', BOOL, LPVOID, ct.POINTER(LPWSTR))
_descriptor = _api(_advapi, 'ConvertStringSecurityDescriptorToSecurityDescriptorW',
                   BOOL, LPCWSTR, DWORD, ct.POINTER(LPVOID), ct.POINTER(DWORD))
_create = _api(_kernel, 'CreateEventExW', HANDLE, ct.POINTER(_SecurityAttributes),
               LPCWSTR, DWORD, DWORD)
_signal = _api(_kernel, 'SetEvent', BOOL, HANDLE)
_free = _api(_kernel, 'LocalFree', LPVOID, LPVOID)
_close = _api(_kernel, 'CloseHandle', BOOL, HANDLE)

_PROCESS_TOKEN = HANDLE(-4)  # GetCurrentProcessToken() pseudo-handle, Windows 8+
_TOKEN_USER = 1
_EVENT_ACCESS = 0x00100002  # SYNCHRONIZE | EVENT_MODIFY_STATE
_ALREADY_EXISTS = 183


def _current_sid():
    size = DWORD()
    _token_info(_PROCESS_TOKEN, _TOKEN_USER, None, 0, ct.byref(size))
    if not size.value:
        raise ct.WinError(ct.get_last_error())
    data = ct.create_string_buffer(size.value)
    if not _token_info(_PROCESS_TOKEN, _TOKEN_USER, data, size, ct.byref(size)):
        raise ct.WinError(ct.get_last_error())
    # TOKEN_USER starts with SID_AND_ATTRIBUTES.Sid.
    sid = LPWSTR()
    if not _sid_string(LPVOID.from_buffer(data), ct.byref(sid)):
        raise ct.WinError(ct.get_last_error())
    try:
        return sid.value
    finally:
        _free(sid)


def _open_event(name):
    sid = _current_sid()
    descriptor = LPVOID()
    acl = f'D:P(A;;0x{_EVENT_ACCESS:x};;;{sid})'
    if not _descriptor(acl, 1, ct.byref(descriptor), None):
        raise ct.WinError(ct.get_last_error())
    try:
        security = _SecurityAttributes(ct.sizeof(_SecurityAttributes), descriptor, False)
        # Atomic create-or-open. Local\ scopes the name to this Windows session.
        ct.set_last_error(0)
        handle = _create(ct.byref(security), f'Local\\{name}.{sid}', 0, _EVENT_ACCESS)
        error = ct.get_last_error()
        if not handle:
            raise ct.WinError(error)
        return handle, error == _ALREADY_EXISTS
    finally:
        _free(descriptor)


class InstanceGuard(QObject):
    requested = Signal()

    def __init__(self, name='Foamfish01.DualClicker'):
        super().__init__()
        self._name = name
        self._event = self._notifier = None

    def acquire(self):
        """Return True for the owner. Duplicates only signal the existing event."""
        if self._event is not None:
            return True
        event, existing = _open_event(self._name)
        if existing:
            try:
                if not _signal(event):
                    raise ct.WinError(ct.get_last_error())
                return False
            finally:
                _close(event)
        self._event = event
        try:
            # PySide's Windows HANDLE conversion expects a pointer, not a Python int.
            self._notifier = QWinEventNotifier(VoidPtr(event), self)
            self._notifier.activated.connect(self._wake)
        except Exception:
            self.close()
            raise
        return True

    @Slot()
    def _wake(self):
        self.requested.emit()

    @Slot()
    def close(self):
        if self._notifier is not None:
            self._notifier.setEnabled(False)
            self._notifier.deleteLater()
            self._notifier = None
        if self._event is not None:
            _close(self._event)
            self._event = None
