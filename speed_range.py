"""Two speed handles over a shared, refracted scale."""
from array import array
from functools import lru_cache
import math
from operator import itemgetter
from time import perf_counter

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget


# Logical half-sizes. The sample also covers the thin connection between caps.
_RX, _RY = 8.8, 12.25
_PX, _PY = 13, 14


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


@lru_cache(maxsize=4)
def _lens_map(d):
    """Sample through the curved capsule, returning to the rail at its edge.

    The central lift bends the horizontal track. Higher curvature near the
    bevel also pulls in the ticks. Gather the pixels in C during a drag.
    """
    offsets = []
    stride = 2*_PX*d
    for yy in range(2*_PY*d):
        y = (yy + .5)/d - _PY
        cap = max(0., abs(y) - (_RY - _RX))
        for xx in range(stride):
            x = (xx + .5)/d - _PX
            r = min(1., math.hypot(x, cap)/_RX)
            core = 1. - r*r
            bevel = (4*r*(1-r))**2
            dx = .28*core - x*(.24*core + .21*bevel)
            dy = 1.06*core - y*(.19*core + .14*bevel) - .35*bevel
            offsets.append(round(yy+dy*d)*stride + round(xx+dx*d))
    return itemgetter(*offsets)


def _surface(left, right):
    """Join the two vertical capsules along tangents to their facing shoulders."""
    path = QPainterPath()
    gap = right.left() - left.right()
    if gap >= 7.:
        for rect in (left, right):
            path.addRoundedRect(rect, rect.width()/2, rect.width()/2)
        return path

    u = min(1., (7.-gap)/6.)
    distance = min(left.height(), right.height()) * .445 * u*u*(3-2*u)
    cy = left.center().y()
    mid = (left.right()+right.left())/2

    def cap(rect, side):
        width = rect.width()
        return QRectF(rect.left(), rect.top() if side < 0 else rect.bottom()-width, width, width)

    def shoulder(rect, sign):
        radius = rect.width()/2
        angle = math.asin(max(0., (distance-rect.height()/2+radius)/radius))
        x = rect.center().x() + sign*radius*math.cos(angle)
        reach = min(abs(mid-x)*.8, distance*.42)
        return x, sign*reach*math.sin(angle), reach*math.cos(angle), math.degrees(angle)

    path.moveTo(left.center().x(), left.top())
    for side, first, second in ((-1, left, right), (1, right, left)):
        x0, dx0, dy0, angle0 = shoulder(first, -side)
        x1, dx1, dy1, angle1 = shoulder(second, side)
        y = cy + side*distance
        neck = cy + side*distance*.66
        path.arcTo(cap(first, side), -side*90, angle0-90)
        path.lineTo(x0, y)
        path.cubicTo(x0+dx0, y-side*dy0, (x0+mid)/2, neck, mid, neck)
        path.cubicTo((mid+x1)/2, neck, x1+dx1, y-side*dy1, x1, y)
        path.arcTo(cap(second, side), (180 if side < 0 else 0)-angle1, angle1-180)
        path.arcTo(cap(second, -side), 0 if side < 0 else 180, -90)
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
        """Only the two small lens patches need an opaque copy of the scene."""
        import glass
        source, origin = None, QPointF()
        scene = getattr(glass, 'scene', None)
        if not flat and scene:
            source, origin = scene(self)
        scene_key = source.cacheKey() if source is not None else None
        minimum = 1 if flat else (3 if glass.QUALITY == 'fine' else 2)
        d = max(minimum, min(4, math.ceil(self.devicePixelRatioF())))
        key = self.size(), accent, dark, flat, d, lo, hi, scene_key, origin.x(), origin.y()
        if key == self._cache:
            return
        image = QImage(self.width() * d, self.height() * d, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        image.setDevicePixelRatio(d)
        with QPainter(image) as p:
            p.setRenderHint(QPainter.Antialiasing)
            for i in range(33):
                x = 11 + (self.width() - 22) * i / 32
                ink = accent if lo <= x <= hi else '#b3cbe3' if dark else '#637e9f'
                p.setPen(QPen(_tint(ink, 126 if i % 4 == 0 else 73), .9))
                p.drawLine(QPointF(x, cy + 5), QPointF(x, cy + (10 if i % 4 == 0 else 7.6)))
            p.setPen(QPen(_tint('#c1d8f1' if dark else '#6886ab', 72 if flat else 57),
                          3.6, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(11, cy), QPointF(self.width() - 11, cy))
            # The two colours meet under the glass, without a painted dot.
            wash = QLinearGradient(lo-2.5, cy, hi+2.5, cy)
            edge = 5./(hi-lo+5.)
            for at, alpha in ((0., 0), (edge, 255), (1.-edge, 255), (1., 0)):
                wash.setColorAt(at, _tint(accent, alpha))
            p.setPen(QPen(wash, 3.6, Qt.SolidLine, Qt.FlatCap))
            p.drawLine(QPointF(lo-2.5, cy), QPointF(hi+2.5, cy))
        self._rail = image
        self._patches = () if flat else tuple(
            self._refract(x, cy, source, origin) for x in (lo, hi))
        self._cache = key

    def _refract(self, x, y, source, origin):
        d = round(self._rail.devicePixelRatio())
        w, h = 2*_PX, 2*_PY
        image = QImage(w*d, h*d, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        image.setDevicePixelRatio(d)
        with QPainter(image) as p:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            if source is not None and not source.isNull():
                scale = source.devicePixelRatioF()
                sample = QRectF((origin.x()+x-_PX)*scale, (origin.y()+y-_PY)*scale, w*scale, h*scale)
                p.drawPixmap(QRectF(0, 0, w, h), source, sample)
            p.drawImage(QPointF(_PX-x, _PY-y), self._rail)
        # The image owns its storage throughout. Release the writable view
        # before handing the finished patch back to any Qt painter.
        with image.bits().cast('I') as pixels:
            pixels[:] = array('I', _lens_map(d)(pixels))
        image.setDevicePixelRatio(1.)
        return image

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
            speed = self._speed if active else 0.
            press = self._press if active else 0.
            stretch = 1 + .16*abs(speed) + .055*press
            rx, ry = _RX*stretch, _RY/math.sqrt(stretch)+.55*press
            # At either end of the rail, let the trailing edge take up the strain.
            centre = min(self.width()-rx-.55, max(rx+.55, x+speed*1.05))
            rects.append(QRectF(centre - rx, cy - ry, 2 * rx, 2 * ry))
        lens = _surface(*rects)
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform |
                             QPainter.TextAntialiasing)
            if flat:
                p.drawImage(0, 0, self._rail)
                p.fillPath(lens, QColor('#15293f' if dark else '#ffffff'))
                p.setPen(QPen(QColor(accent), 1.6, Qt.SolidLine, Qt.RoundCap))
                p.drawPath(lens)
                for x in (lo, hi):
                    p.drawLine(QPointF(x, cy-3.7), QPointF(x, cy+3.7))
            else:
                self._paint_glass(p, lens, rects, (lo + hi) / 2, cy, accent, dark)
            if self.keyboard_focus:
                focus = QColor(accent).lighter(126) if dark else QColor(accent).darker(124)
                p.setPen(QPen(focus, 1.7))
                p.setBrush(Qt.NoBrush)
                rect = rects[self._handle == 'high']
                p.drawRoundedRect(rect, rect.width()/2, rect.width()/2)
            self._paint_tip(p, lo, hi, dark)

    def _paint_glass(self, p, lens, rects, mid, cy, accent, dark):
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        outside.addPath(lens)
        p.setClipPath(outside)
        p.drawImage(0, 0, self._rail)
        shade = '#030918' if dark else '#13345a'
        for width, alpha, dy in ((5., 15, 1.7), (2.4, 35, 1.25), (2.2, 56, .05)):
            p.setPen(QPen(_tint(shade, alpha), width))
            p.drawPath(lens.translated(0, dy))
        p.setClipPath(lens)
        for i, rect in enumerate(rects):
            p.save()
            p.setClipRect(QRectF(0 if not i else mid, 0, mid if not i else self.width() - mid,
                                 self.height()), Qt.IntersectClip)
            centre = rect.center()
            dx, dy = _PX*rect.width()/(2*_RX), _PY*rect.height()/(2*_RY)
            p.drawImage(QRectF(centre.x()-dx, cy-dy, dx*2, dy*2), self._patches[i])
            # A grazing reflection travels across the upper left shoulder.
            light = QLinearGradient(rect.topLeft(), rect.bottomRight())
            for at, ink, alpha in ((0., 'white', 129), (.2, 'white', 38),
                                   (.47, 'white', 5), (.72, accent, 14),
                                   (.88, 'white', 46), (1., accent, 41)):
                light.setColorAt(at, _tint(ink, alpha))
            p.fillRect(rect.adjusted(-2, -1, 2, 1), light)
            p.restore()
        p.setClipping(False)
        edge = QLinearGradient(0, cy-_RY, 0, cy+_RY)
        edge.setColorAt(0, _tint('white', 237))
        edge.setColorAt(.34, _tint('white', 162 if dark else 219))
        edge.setColorAt(.69, _tint('#d9efff' if dark else '#395574', 103))
        edge.setColorAt(1, _tint('#d9efff' if dark else 'white', 205))
        p.setPen(QPen(edge, 1.05))
        p.drawPath(lens)
