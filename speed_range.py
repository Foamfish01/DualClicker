"""Two speed handles over a shared, refracted scale."""
from array import array
from functools import lru_cache
import math
from operator import itemgetter
from time import perf_counter

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget


def _tint(color, alpha):
    c = QColor(color)
    c.setAlpha(alpha)
    return c


def _spring(value, velocity, target, dt, omega):
    """Exact critically damped step. A stale frame should simply settle."""
    if dt > .1:
        return target, 0.
    x = value - target
    b = velocity + omega * x
    decay = math.exp(-omega * dt)
    return target + (x + b * dt) * decay, (velocity - omega * b * dt) * decay


@lru_cache(maxsize=6)
def _lens_map(stride, radius):
    """Precompute a radial displacement once per scale / track width.

    The edge and centre meet the unwarped image with zero slope. The
    itemgetter gathers premultiplied pixels in C rather than visiting
    pixels from Python while the user is dragging.
    """
    offsets = []
    for yy in range(2 * radius):
        y = yy + .5 - radius
        for xx in range(2 * radius):
            x = xx + .5 - radius
            r = math.hypot(x, y)
            t = min(1., max(0., (1. - r / radius) / .86))
            scale = 1. - radius * .235 * (4. * t * (1. - t)) ** 2 / r
            offsets.append(round(yy + y * (scale - 1.)) * stride
                           + round(xx + x * (scale - 1.)))
    return itemgetter(*offsets)


def _surface(left, right):
    """Keep two independent centres, smoothly join the facing edges."""
    path = QPainterPath()
    gap = right.left() - left.right()
    if gap >= 7:
        path.addEllipse(left)
        path.addEllipse(right)
        return path

    u = min(1., 1. - gap / 7.)
    u = u * u * (3 - 2 * u)
    angle = 54 * u
    cy = left.center().y()
    mid = (left.right() + right.left()) / 2
    neck = 6.4 * u
    path.arcMoveTo(left, 180)
    for side, first, second in ((-1, left, right), (1, right, left)):
        span = (180 - angle) * (2 if side > 0 else 1)
        path.arcTo(first, 180 if side < 0 else 180 - angle, -span)
        start = path.currentPosition()
        end = QPointF(second.center().x() + side * math.cos(math.radians(angle)) * second.width() / 2,
                      cy + side * math.sin(math.radians(angle)) * second.height() / 2)
        top = cy + side * neck
        tangent = math.tan(math.radians(angle))
        dx1 = min(abs(mid - start.x()) * .52, abs(top - start.y()) * tangent) * -side
        dx2 = min(abs(mid - end.x()) * .52, abs(top - end.y()) * tangent) * side
        path.cubicTo(start.x() + dx1, start.y() - side * abs(dx1) / tangent,
                     mid + side * 1.3, top, mid, top)
        path.cubicTo(mid - side * 1.3, top, end.x() + dx2, end.y() - side * abs(dx2) / tangent,
                     end.x(), end.y())
    path.arcTo(left, -angle, -(180 - angle))
    path.closeSubpath()
    return path


class Range(QWidget):
    edited = Signal(float, float)

    def __init__(self, accent):
        super().__init__()
        self.setMinimumWidth(48)
        self.setFixedHeight(34)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName('速度范围')
        self.accent = accent
        self.drag = None
        self.keyboard_focus = False
        self._handle = 'low'
        self._cache = None
        self._press = self._speed = 0.
        self._pressure_v = self._speed_v = self._flow = 0.
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._advance)
        self._readout = ''
        self._tip_alpha = 0.
        self._dismiss = QTimer(self, singleShot=True)
        self._dismiss.timeout.connect(self._hide_tip)
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(105)
        self._fade.setStartValue(1.)
        self._fade.setEndValue(0.)
        self._fade.valueChanged.connect(self._tip_frame)
        self.values = (20., 30.)

    @property
    def values(self):
        return self._values

    @values.setter
    def values(self, pair):
        if getattr(self, '_values', None) == pair:
            return
        self._values = tuple(pair)
        self._describe()
        self.update()

    def _describe(self):
        a, b = self.values
        endpoint = '上限' if self._handle == 'high' else '下限'
        self.setAccessibleDescription(f'{a:g} 至 {b:g} CPS，{endpoint}。方向键调节，Shift 微调，Ctrl 平移')

    def position(self, v, high=False):
        # Even a fixed speed has two independently reachable targets.
        return 11 + (20 if high else 0) + (self.width() - 42) * (math.sqrt(v) - 1) / 9

    def _raw(self, pos, high=False):
        frac = (pos - 11 - (20 if high else 0)) / max(1, self.width() - 42)
        return (1 + 9 * min(1, max(0, frac))) ** 2

    def value(self, pos, high=False):
        return round(self._raw(pos, high))

    def _edit(self, a, b):
        pair = round(a, 2), round(b, 2)
        if pair != self.values:
            self.values = pair
            self.edited.emit(*pair)

    def _shift(self, a, b, delta):
        delta = max(1 - a, min(100 - b, delta))
        self._edit(a + delta, b + delta)

    def _show_tip(self, part, duration=0):
        self._dismiss.stop()
        self._fade.stop()
        a, b = self.values
        self._readout = (f'{a:g} – {b:g}' if part == 'both' and a != b
                         else f'{b if part == "high" else a:g}')
        self._tip_alpha = 1.
        if duration:
            self._dismiss.start(duration)
        self.update()

    def _tip_frame(self, alpha):
        self._tip_alpha = alpha
        self.update()

    def _hide_tip(self, immediate=False):
        import glass
        self._dismiss.stop()
        self._fade.stop()
        if immediate or not self.isVisible() or not glass.motion_enabled():
            self._tip_frame(0.)
        else:
            self._fade.start()

    def focusInEvent(self, e):
        self.keyboard_focus = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason)
        self._handle = 'high' if e.reason() == Qt.BacktabFocusReason else 'low'
        self._describe()
        if self.keyboard_focus:
            self._show_tip(self._handle, 820)
        self.update()
        super().focusInEvent(e)

    def focusNextPrevChild(self, forward):
        if self.keyboard_focus and forward == (self._handle == 'low'):
            self._handle = 'high' if forward else 'low'
            self._describe()
            self._show_tip(self._handle, 820)
            return True
        return super().focusNextPrevChild(forward)

    def focusOutEvent(self, e):
        self.keyboard_focus = False
        self._hide_tip(True)
        super().focusOutEvent(e)

    def keyPressEvent(self, e):
        if not self.keyboard_focus:
            return super().keyPressEvent(e)
        if e.key() == Qt.Key_Escape:
            self.clearFocus()
            return
        step = .01 if e.modifiers() & Qt.ShiftModifier else 1
        delta = {Qt.Key_Left: -step, Qt.Key_Down: -step, Qt.Key_Right: step, Qt.Key_Up: step,
                 Qt.Key_Home: -100, Qt.Key_End: 100, Qt.Key_PageUp: 10, Qt.Key_PageDown: -10}.get(e.key())
        if delta is None:
            return super().keyPressEvent(e)
        a, b = self.values
        if e.modifiers() & Qt.ControlModifier:
            self._shift(a, b, delta)
            self._show_tip('both', 820)
            return
        elif self._handle == 'low':
            self._edit(min(b, max(1., a + delta)), b)
        else:
            self._edit(a, min(100., max(a, b + delta)))
        self._show_tip(self._handle, 820)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        focused = QApplication.focusWidget()
        if isinstance(focused, Range):
            focused.clearFocus()
        x = e.position().x()
        a, b = self.values
        lo, hi = self.position(a), self.position(b, True)
        part = 'both' if lo + 10 < x < hi - 10 else ('low' if x < (lo + hi) / 2 else 'high')
        self._handle = part
        self.drag = (part, x, self.values)
        self._anchor = (x, self.values)
        self._fine = bool(e.modifiers() & Qt.ShiftModifier)
        QApplication.instance().installEventFilter(self)
        self._snap = part != 'both' and min(abs(x - lo), abs(x - hi)) > 10
        self._previous = x, perf_counter()
        self._flow = 0.
        self._animate()
        if self._snap:
            self.mouseMoveEvent(e)
        else:
            self._show_tip(part)

    def mouseMoveEvent(self, e):
        if not self.drag:
            return
        part = self.drag[0]
        x = e.position().x()
        prev, stamp = self._previous
        now = perf_counter()
        self._previous = x, now
        self._flow = math.tanh((x - prev) / max(4., (now - stamp) * 900))
        self._animate()
        fine = bool(e.modifiers() & Qt.ShiftModifier)
        if fine != self._fine:
            # Change only the next displacement's precision. The rollback point
            # in self.drag stays intact even after repeated Shift toggles.
            self._anchor = prev, self.values
            self._snap = False
            self._fine = fine
        origin, (a, b) = self._anchor
        precision = 2 if fine else 0
        if part == 'both':
            self._shift(a, b, round(self._raw(x - 10) - self._raw(origin - 10), precision))
            self._show_tip(part)
            return
        high = part == 'high'
        old = b if high else a
        raw = self._raw(x if self._snap else self.position(old, high) + x - origin, high)
        if self._snap or raw in (1, 100):
            value = round(raw, precision)
        else:
            value = min(100., max(1., old + round(raw - old, precision)))
        if high:
            self._edit(a, max(a, value))
        else:
            self._edit(min(value, b), b)
        self._show_tip(part)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._finish()

    def _finish(self, cancel=False):
        if self.drag:
            QApplication.instance().removeEventFilter(self)
            _, _, pair = self.drag
            self.drag = None
            if cancel:
                self._edit(*pair)
                self._hide_tip(True)
            else:
                self._dismiss.start(300)
            self._animate()

    def eventFilter(self, target, e):
        # A mouse drag never takes keyboard focus. Observe the local Esc
        # for its duration, without consuming the application's stop key.
        if e.type() == QEvent.KeyPress and e.key() == Qt.Key_Escape:
            self._finish(cancel=True)
        return False

    def event(self, e):
        if e.type() in (QEvent.UngrabMouse, QEvent.WindowDeactivate, QEvent.Hide):
            self._finish(cancel=True)
            if e.type() != QEvent.UngrabMouse:
                self._hide_tip(True)
                self._settle()
        return super().event(e)

    def _settle(self):
        self._timer.stop()
        self._press = self._speed = 0.
        self._pressure_v = self._speed_v = self._flow = 0.

    def _animate(self):
        import glass
        if not self.isVisible() or not glass.motion_enabled():
            self._settle()
        elif not self._timer.isActive():
            self._stamp = perf_counter()
            self._timer.start(round(1000 / max(60., min(144., self.screen().refreshRate()))))
        self.update()

    def _advance(self):
        import glass
        if not self.isVisible() or not glass.motion_enabled():
            self._settle()
            self.update()
            return
        now = perf_counter()
        dt, self._stamp = max(0., now - self._stamp), now
        target = float(self.drag is not None)
        flow = self._flow * math.exp(-max(0., now - self._previous[1]) / .042) if self.drag else 0.
        self._press, self._pressure_v = _spring(self._press, self._pressure_v, target, dt, 51.)
        self._speed, self._speed_v = _spring(self._speed, self._speed_v, flow, dt, 68.)
        if max(abs(target - self._press), abs(flow), abs(self._speed)) < .008:
            self._press, self._speed = target, 0.
            self._pressure_v = self._speed_v = 0.
            self._timer.stop()
        self.update()

    def _scale(self, lo, hi, cy, accent, dark, flat):
        """Render the track into a supersampled transparent image."""
        d = max(1 if flat else 2, math.ceil(self.devicePixelRatioF()))
        key = self.size(), accent, dark, flat, d, lo, hi
        if key == self._cache:
            return
        image = QImage(self.width() * d, self.height() * d, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        image.setDevicePixelRatio(d)
        p = QPainter(image)
        p.setRenderHint(QPainter.Antialiasing)
        for i in range(33):
            x = 11 + (self.width() - 22) * i / 32
            ink = accent if lo <= x <= hi else '#b3cbe3' if dark else '#637e9f'
            p.setPen(QPen(_tint(ink, 126 if i % 4 == 0 else 73), .9))
            p.drawLine(QPointF(x, cy + 5), QPointF(x, cy + (10 if i % 4 == 0 else 7.6)))
        p.setPen(QPen(_tint('#c1d8f1' if dark else '#6886ab', 72 if flat else 57),
                      3.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(11, cy), QPointF(self.width() - 11, cy))
        p.setPen(QPen(QColor(accent), 3.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(lo, cy), QPointF(hi, cy))
        p.end()
        self._rail = image
        self._patches = () if flat else (self._refract(lo, cy), self._refract(hi, cy))
        self._cache = key

    def _refract(self, x, y):
        image = self._rail
        d = round(image.devicePixelRatio())
        r = 11 * d
        stride = image.width()
        offset = (round(y * d) - r) * stride + round(x * d) - r
        pixels = image.constBits().cast('I')
        data = array('I', _lens_map(stride, r)(pixels[offset:]))
        return QImage(data, 2 * r, 2 * r, QImage.Format_ARGB32_Premultiplied).copy()

    def _tip_bounds(self, lo, hi, width):
        """Place transient feedback on unused rail, never over a handle or input."""
        anchor = {'low': lo, 'high': hi, 'both': (lo + hi) / 2}[self._handle]
        spans = [(1, lo - 16), (lo + 16, hi - 16), (hi + 16, self.width() - 1)]
        positions = [min(end - width, max(start, anchor - width/2))
                     for start, end in spans if end - start >= width]
        if not positions:
            return QRectF()
        x = min(positions, key=lambda v: abs(v + width/2 - anchor))
        return QRectF(x, 4., width, 24.)

    def _paint_tip(self, p, lo, hi, dark):
        import glass
        if not self._tip_alpha:
            return
        f = glass.font(13, 600, True)
        bounds = self._tip_bounds(lo, hi, QFontMetricsF(f).horizontalAdvance(self._readout) + 18)
        if bounds.isEmpty():
            return
        p.save()
        p.setOpacity(self._tip_alpha)
        glass.box(p, bounds, 10, QColor('#e0edff' if dark else '#203959'))
        p.setFont(f)
        p.setPen(QColor('#142c4a' if dark else '#ffffff'))
        p.drawText(bounds, Qt.AlignCenter, self._readout)
        p.restore()

    def paintEvent(self, e):
        import glass
        dark, flat = glass.DARK, glass.QUALITY == 'flat' or glass.SOLID
        accent = glass.tone(self.accent)
        a, b = self.values
        lo, hi = self.position(a), self.position(b, True)
        cy = self.height() / 2 - 1
        self._scale(lo, hi, cy, accent, dark, flat)
        rects = []
        for name, x in (('low', lo), ('high', hi)):
            active = not flat and self._handle in (name, 'both')
            stretch = 1 + (.08 * abs(self._speed) + .03 * self._press if active else 0)
            rx, ry = 9.6 * stretch, 9.6 / stretch
            # Keep the core centred on its true value while the leading rim swells.
            centre = x + self._speed * .65 if active else x
            rects.append(QRectF(centre - rx, cy - ry, 2 * rx, 2 * ry))
        lens = _surface(*rects)
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform |
                         QPainter.TextAntialiasing)
        if flat:
            p.drawImage(0, 0, self._rail)
            p.fillPath(lens, QColor('#15293f' if dark else '#ffffff'))
            p.setPen(QPen(QColor(accent), 1.3))
            p.drawPath(lens)
        else:
            self._paint_glass(p, lens, rects, (lo + hi) / 2, cy, accent, dark)
        p.setBrush(QColor(accent))
        p.setPen(QPen(_tint('#16304c' if dark else 'white', 212), 1.1))
        for x in (lo, hi):
            p.drawEllipse(QPointF(x, cy), 4.4, 4.4)
        if self.keyboard_focus:
            focus = QColor(accent).lighter(126) if dark else QColor(accent).darker(124)
            p.setPen(QPen(focus, 1.7))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(rects[self._handle == 'high'])
        self._paint_tip(p, lo, hi, dark)
        p.end()

    def _paint_glass(self, p, lens, rects, mid, cy, accent, dark):
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        outside.addPath(lens)
        p.setClipPath(outside)
        p.drawImage(0, 0, self._rail)
        for width, alpha in ((4., 11), (1.8, 20)):
            p.setPen(QPen(_tint('#1d4679', alpha), width))
            p.drawPath(lens.translated(0, 1.4))
        p.setClipPath(lens)
        for i, rect in enumerate(rects):
            p.save()
            p.setClipRect(QRectF(0 if not i else mid, 0, mid if not i else self.width() - mid,
                                 self.height()), Qt.IntersectClip)
            margin = rect.width() * .07
            p.drawImage(rect.adjusted(-margin, -margin, margin, margin), self._patches[i])
            p.restore()
        p.setClipping(False)
        face = QLinearGradient(0, cy - 10, 0, cy + 10)
        base = '#19314f' if dark else 'white'
        face.setColorAt(0, _tint('#6583a3' if dark else 'white', 214))
        face.setColorAt(.47, _tint(base, 130))
        face.setColorAt(.86, _tint(base, 171))
        face.setColorAt(1, _tint(accent, 42))
        p.fillPath(lens, face)
        edge = QLinearGradient(0, cy - 10, 0, cy + 10)
        edge.setColorAt(0, _tint('white', 182 if dark else 255))
        edge.setColorAt(.5, _tint('white', 84 if dark else 196))
        edge.setColorAt(1, _tint(accent, 99))
        p.setPen(QPen(edge, 1.1))
        p.drawPath(lens)
