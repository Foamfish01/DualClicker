"""Soft light falloff outside each window, without changing its client geometry."""
import ctypes as ct
from ctypes import wintypes as wt
from functools import lru_cache
from math import ceil, erfc, sqrt
import sys

from PySide6.QtCore import QEvent, QMargins, QPointF, QRectF, QTimer, Qt, Slot
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QRadialGradient
from PySide6.QtWidgets import QApplication, QWidget


# (Gaussian sigma in DIP, vertical offset, light and dark theme opacities).
# The broad layer gives elevation. The fine layer keeps the surface grounded.
_LAYERS = {
    'main': ((17., 11., .30, .49), (3.8, 2., .145, .22)),
    'dialog': ((14., 9., .33, .51), (3.6, 2., .16, .23)),
    'tray': ((12., 8., .29, .47), (3., 1.5, .15, .22)),
    'hud': ((7., 4., .27, .45), (2.2, 1., .14, .20)),
}


def shadow_margins(kind='main'):
    sigma, shift, *_ = _LAYERS[kind][0]
    # Whole physical pixels on the standard Windows 125/150/175% steps.
    # Otherwise Qt may round the backing surface and move its far edge twice.
    def span(offset=0.):
        return 4*ceil((3.25*sigma+1+offset)/4)
    return QMargins(span(), span(-shift), span(), span(shift))


@lru_cache(maxsize=64)
def _stops(sigma, radius, strength, dark):
    # Integrate a Gaussian across the edge of a solid surface. The linear and
    # radial segments share exactly the same samples at their tangent points.
    extent = radius + ceil(3.25*sigma)
    stops = []
    for i in range(65):
        t = i/64
        distance = extent*t - radius
        ink = QColor('#01050d' if dark else '#0b1d38')
        ink.setAlphaF(strength * .5 * erfc(distance / (sqrt(2)*sigma)))
        stops.append((t, ink))
    return stops


def _layer(p, rect, radius, sigma, shift, strength, dark):
    extent = radius + ceil(3.25*sigma)
    stops = _stops(sigma, radius, strength, dark)
    left, right = rect.left()+radius, rect.right()-radius
    top, bottom = rect.top()+radius+shift, rect.bottom()-radius+shift
    for x, dx in ((left, -extent), (right, extent)):
        grad = QLinearGradient(x, top, x+dx, top)
        grad.setStops(stops)
        p.fillRect(QRectF(x, top, dx, bottom-top).normalized(), grad)
        for y, dy in ((top, -extent), (bottom, extent)):
            corner = QRadialGradient(QPointF(x, y), extent)
            corner.setStops(stops)
            p.fillRect(QRectF(x, y, dx, dy).normalized(), corner)
    for y, dy in ((top, -extent), (bottom, extent)):
        grad = QLinearGradient(left, y, left, y+dy)
        grad.setStops(stops)
        p.fillRect(QRectF(left, y, right-left, dy).normalized(), grad)
    if radius < shift:
        p.fillRect(QRectF(left, top, right-left, bottom-top), stops[0][1])


def paint_shadow(painter, rect, radius, kind='main'):
    """Paint outside the supplied body in logical coordinates, preserving its pixels."""
    import glass
    rect = QRectF(rect)
    if rect.isEmpty():
        return
    radius = max(0., min(float(radius), rect.width()/2, rect.height()/2))
    margin = shadow_margins(kind)
    path = QPainterPath()
    path.setFillRule(Qt.OddEvenFill)
    path.addRect(rect.adjusted(-margin.left(), -margin.top(), margin.right(), margin.bottom()))
    path.addRoundedRect(rect, radius, radius)
    painter.save()
    try:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setClipPath(path, Qt.IntersectClip)
        # Aliased *tile boundaries* avoid hairlines at fractional device scales.
        # The rounded inner clip remains antialiased.
        painter.setRenderHint(QPainter.Antialiasing, False)
        for sigma, shift, light, dark in _LAYERS[kind]:
            _layer(painter, rect, radius, sigma, shift, dark if glass.DARK else light, glass.DARK)
    finally:
        painter.restore()


class _Windows:
    def __init__(self):
        user = ct.WinDLL('user32')

        def bind(name, result, *args):
            fn = getattr(user, name)
            fn.restype, fn.argtypes = result, args
            return fn

        self.style = bind('GetWindowLongW', wt.DWORD, wt.HWND, ct.c_int)
        self.position = bind('SetWindowPos', wt.BOOL, wt.HWND, wt.HWND, ct.c_int, ct.c_int,
                             ct.c_int, ct.c_int, wt.UINT)
        self.client = bind('GetClientRect', wt.BOOL, wt.HWND, ct.POINTER(wt.RECT))
        self.screen = bind('ClientToScreen', wt.BOOL, wt.HWND, ct.POINTER(wt.POINT))
        self.iconic = bind('IsIconic', wt.BOOL, wt.HWND)
        self.zoomed = bind('IsZoomed', wt.BOOL, wt.HWND)

    def follow(self, layer, owner, margins, scale):
        # Only the shadow moves. It is deliberately unowned: an owned HWND
        # would always float above its owner and could cover other windows.
        rect, origin = wt.RECT(), wt.POINT()
        if (not self.client(owner, ct.byref(rect))
                or not self.screen(owner, ct.byref(origin))):
            return False
        flags = 0x0010 | 0x0200  # SWP_NOACTIVATE | SWP_NOOWNERZORDER
        top = bool(self.style(owner, -20) & 8)  # WS_EX_TOPMOST
        if top != bool(self.style(layer, -20) & 8):
            self.position(layer, -1 if top else -2, 0, 0, 0, 0, flags | 3)
        left, right = round(margins.left()*scale), round(margins.right()*scale)
        up, down = round(margins.top()*scale), round(margins.bottom()*scale)
        return self.position(layer, owner, origin.x-left, origin.y-up,
                             rect.right+left+right, rect.bottom+up+down, flags)


class WindowShadow(QWidget):
    """A nonactivating, input-transparent tool surface, immediately below its body."""

    def __init__(self, owner, kind='main'):
        flags = (Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint |
                 Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.setFocusPolicy(Qt.NoFocus)
        self._owner, self.kind = owner, kind
        self._margin = shadow_margins(kind)
        self._handle = None
        self._alpha = 1.
        self._win = None
        if sys.platform == 'win32' and QApplication.platformName() == 'windows':
            self._win = _Windows()
        self._settle = QTimer(self, singleShot=True)
        self._settle.timeout.connect(self.sync)
        owner.destroyed.connect(self._dispose)
        owner.installEventFilter(self)
        if owner.isVisible():
            self.sync()

    @Slot()
    def _dispose(self):
        self._settle.stop()
        self._owner = self._handle = None
        self.hide()
        self.deleteLater()

    @Slot()
    def _opacity(self):
        owner = self._owner
        if owner is None:
            return
        alpha = owner.windowOpacity()
        if self.kind == 'hud':
            import glass
            if not glass.SOLID:
                alpha *= getattr(owner, '_revealed', 1.) * (1.-.15*getattr(owner, '_dimmed', 0.))
        if abs(self._alpha-alpha) >= 1/510:
            self._alpha = alpha
            if self._win:
                self.setWindowOpacity(alpha)
            else:
                self.update()

    @Slot()
    def sync(self):
        owner = self._owner
        if (owner is None or not owner.isVisible() or owner.isMinimized()
                or owner.isMaximized() or owner.isFullScreen()):
            self.hide()
            return
        hwnd = int(owner.internalWinId() or 0) if self._win else 0
        if self._win and (not hwnd or self._win.iconic(hwnd) or self._win.zoomed(hwnd)):
            self.hide()
            return
        handle = owner.windowHandle()
        if self._handle is not handle and handle is not None:
            self._handle = handle
            handle.opacityChanged.connect(self._opacity)
        self._opacity()
        if not self._win or not self.isVisible():
            bounds = owner.geometry().marginsAdded(self._margin)
            if self.geometry() != bounds:
                self.setGeometry(bounds)
        if not self.isVisible():
            self.show()
        if self._win:
            if not self._win.follow(int(self.internalWinId()), hwnd, self._margin,
                                    owner.devicePixelRatioF()):
                self.hide()

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Hide:
            self._settle.stop()
            self.hide()
        elif kind in (QEvent.Move, QEvent.Resize):
            self.sync()
        elif kind in (QEvent.Show, QEvent.WindowStateChange, QEvent.ZOrderChange,
                      QEvent.WindowActivate, QEvent.WindowDeactivate, QEvent.WinIdChange,
                      QEvent.DevicePixelRatioChange):
            if kind in (QEvent.Show, QEvent.WindowStateChange):
                self.sync()
            self._settle.start(0)
        elif kind in (QEvent.StyleChange, QEvent.PaletteChange):
            self.update()
        elif kind == QEvent.Paint and self.kind == 'hud':
            self._opacity()
        return False

    def paintEvent(self, event):
        body = QRectF(self.rect().marginsRemoved(self._margin))
        radius = 23.
        if self.kind == 'hud':
            radius = min(body.height()*.405, body.width()*.12, 54.)
        if self.kind == 'dialog':
            radius = 26.
            body.adjust(2, 2, -2, -3)
        else:
            body.adjust(1, 1, -1, -1)
        p = QPainter(self)
        try:
            if not self._win:
                p.setOpacity(self._alpha)
            paint_shadow(p, body, radius, self.kind)
        finally:
            p.end()
