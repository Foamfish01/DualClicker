"""Shared vector materials, controls and channel panel."""
import ctypes
import math
from pathlib import Path
from PySide6.QtSvg import QSvgRenderer

from PySide6.QtCore import (QEvent, QPointF, QRectF, QSize, Qt, Signal, QVariantAnimation,
                            QEasingCurve, QLocale)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient, QRegion)
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QDoubleSpinBox, QHBoxLayout,
                               QLabel, QLineEdit, QSizePolicy, QSpinBox, QWidget)
from speed_range import Range
from optics import field, refract

INK = '#132944'
TEXT = '#344b69'
MUTED = '#526782'
BLUE = '#145cce'
TEAL = '#00796e'
RED = '#bb3048'
ACCENTS = [BLUE, TEAL]
BRIGHTS = ['#2169e8', '#039c8e']
BUTTONS = ('left', 'right', 'middle')
NAMES = ('左键', '右键', '中键')
CENTER = Qt.AlignCenter
LEFT = Qt.AlignLeft | Qt.AlignVCenter
ROUND = Qt.RoundCap
EXPAND = QSizePolicy.Expanding
FIX = QSizePolicy.Fixed


DARK = False
SOLID = False
REDUCED = False
QUALITY = 'fine'
DARK_COLORS = {INK: '#f1f6ff', TEXT: '#dce6f6', MUTED: '#afc3db', BLUE: '#90bcff',
               TEAL: '#64e4cd', RED: '#ff9ca7', '#896019': '#ffd087',
               BRIGHTS[0]: '#74adff', BRIGHTS[1]: '#47d6bc'}


def tone(c):
    return DARK_COLORS.get(c, c) if DARK and isinstance(c, str) else c


def color(c, alpha=255):
    v = QColor(tone(c))
    v.setAlpha(round(alpha))
    return v


def blend(a, b, t):
    a, b = QColor(tone(a)), QColor(tone(b))
    return QColor(*(round(x*(1-t)+y*t) for x,y in zip(a.getRgb(), b.getRgb())))


def font(size=14, weight=400, latin=False):
    f = QFont('Microsoft YaHei')
    f.setHintingPreference(QFont.PreferNoHinting)
    f.setPixelSize(size)
    # YaHei ships a regular and a bold cut. Avoid synthesized intermediate strokes.
    f.setWeight(QFont.Bold if weight >= 600 else QFont.Normal)
    return f


def label(text, size=14, weight=400, ink=TEXT, latin=False):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setFont(font(size, weight, latin))
    w.setProperty('baseInk', ink)
    w.setStyleSheet('color: ' + tone(ink))
    return w


def row(gap=8):
    box = QHBoxLayout()
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(gap)
    return box


def painter(widget):
    p = QPainter(widget)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    return p


def linear(rect, stops, diag=False):
    end = rect.bottomRight() if diag else rect.bottomLeft()
    g = QLinearGradient(rect.topLeft(), end)
    for pos, c in stops:
        g.setColorAt(pos, QColor(c))
    return QBrush(g)


def halo(p, x, y, radius, c, alpha):
    g = QRadialGradient(x, y, radius)
    g.setColorAt(0, color(c, alpha))
    g.setColorAt(1, color(c, 0))
    p.fillRect(QRectF(x-radius, y-radius, 2*radius, 2*radius), g)


def box(p, r, rad, fill, stroke=None, width=1):
    p.setBrush(fill)
    p.setPen(QPen(stroke, width) if stroke else Qt.NoPen)
    p.drawRoundedRect(r, rad, rad)


def tint(p, r, radius=22, opacity=1.0):
    """A quiet translucent surface with a single light-catching edge."""
    if SOLID:
        box(p, r, radius, color('#101827' if DARK else '#ffffff'), color(MUTED, 171))
        return
    def mix(hue, alpha):
        return color(hue, min(255, alpha*opacity))

    if DARK:
        body = [(0, mix('#465d81', 90)), (.46, mix('#172c49', 90)), (1, mix('#102137', 119))]
        rim = [(0, color('#ceeaff', 123)), (.32, color('#a1c0eb', 42)),
               (.66, color('#8dc6f3', 20)), (1, color('#cafaff', 103))]
    else:
        body = [(0, mix('#ffffff', 134)), (.46, mix('#f6fbff', 79)), (1, mix('#ffffff', 108))]
        rim = [(0, color('white', 254)), (.35, color('white', 163)),
               (.67, color('#ddf5ff', 113)), (1, color('white', 231))]
    box(p, r, radius, linear(r, body, True), linear(r, rim, True), 1.)
    if QUALITY == 'fine':
        # A grazing reflection follows the curvature and disappears on the flats.
        inset = r.adjusted(1., 1., -1., -1.)
        light = linear(r, [(0, color('white', 38 if DARK else 119)),
                           (.09, color('white', 0)), (.90, color('white', 0)),
                           (1, color('#7dd9ff' if DARK else 'white', 24 if DARK else 82))])
        box(p, inset, radius-1, Qt.NoBrush, light, 1.1)


def backdrop(p, r, radius=23):
    """One continuous field of light, shared by the window and its lenses."""
    if SOLID:
        box(p, r, radius, color('#060b14' if DARK else '#e9eff8'), color(MUTED))
        return
    p.save()
    path = QPainterPath()
    path.addRoundedRect(r, radius, radius)
    p.setClipPath(path)
    p.translate(r.topLeft())
    p.scale(r.width()/800, r.height()/530)
    base = QRectF(0, 0, 800, 530)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.drawImage(base, field(DARK))
    halo(p, 99, -5, 222, '#0b1831' if DARK else '#ffffff', 156)
    halo(p, 333, 218, 227, '#101830' if DARK else '#ffffff', 88)
    halo(p, 703, 112, 176, '#071a31' if DARK else '#effffc', 94)
    p.restore()
    outline = linear(r, [(0, color('white', 145 if DARK else 253)),
                         (.55, color('#9cd7ff' if DARK else '#ffffff', 50 if DARK else 159)),
                         (1, color('white', 106 if DARK else 239))], True)
    box(p, r, radius, Qt.NoBrush, outline, 1.1)


# 24-unit stroke icons, sharing the same cap, join and optical size.
STROKES = {
    'back': [[(15, 5), (8, 12), (15, 19)]],
    'next': [[(9, 5), (16, 12), (9, 19)]],
    'shield': [[(12, 2), (20, 5), (20, 12), (18, 17), (12, 22), (6, 17), (4, 12), (4, 5), (12, 2)],
               [(8, 11), (11, 14), (16, 9)]],
    'exit': [[(11, 4), (5, 4), (5, 20), (11, 20)], [(10, 12), (21, 12)],
             [(17, 8), (21, 12), (17, 16)]],
    'settings': [[(3, 7), (7, 7)], [(13, 7), (21, 7)], [(3, 17), (11, 17)], [(17, 17), (21, 17)],
                 [(7, 7), (8, 5), (10, 4), (12, 5), (13, 7), (12, 9), (10, 10), (8, 9), (7, 7)],
                 [(11, 17), (12, 15), (14, 14), (16, 15), (17, 17), (16, 19), (14, 20), (12, 19), (11, 17)]],
    'expand': [[(4, 10), (4, 4), (10, 4)], [(14, 20), (20, 20), (20, 14)], [(4, 4), (20, 20)]],
    'close': [[(6, 6), (18, 18)], [(18, 6), (6, 18)]],
    'minus': [[(5, 12), (19, 12)]],
    'plus': [[(5, 12), (19, 12)], [(12, 5), (12, 19)]],
    'down': [[(6, 9), (12, 15), (18, 9)]],
    'check': [[(4, 12), (9, 17), (20, 6)]],
    'pin': [[(11, 3), (21, 13)], [(13, 5), (7, 10), (4, 10), (14, 20),
             (14, 17), (19, 11)], [(9, 15), (3, 21)]],
    'edit': [[(4, 20), (5, 15), (16, 4), (20, 8), (9, 19), (4, 20)],
             [(13.5, 6.5), (17.5, 10.5)]],
    'move': [[(12, 2), (12, 22)], [(2, 12), (22, 12)], [(9, 5), (12, 2), (15, 5)],
             [(9, 19), (12, 22), (15, 19)], [(5, 9), (2, 12), (5, 15)],
             [(19, 9), (22, 12), (19, 15)]],
    'wave': [[(2, 12), (6, 12), (9, 4), (14, 20), (17, 12), (22, 12)]],
    'play': [[(7, 4), (20, 12), (7, 20), (7, 4)]],
    'folder': [[(3, 9), (21, 9), (21, 18), (20, 19), (4, 19), (3, 18), (3, 5),
               (4, 4), (9, 4), (12, 7), (20, 7), (21, 8), (21, 9)]],
    'power': [[(12, 2), (12, 11)]],
    'key': [[(8, 16), (16, 16)]],
    'save': [[(4, 4), (16, 4), (20, 8), (20, 20), (4, 20), (4, 4)],
             [(8, 4), (8, 10), (16, 10), (16, 5)], [(8, 20), (8, 14), (16, 14), (16, 20)]],
    'trash': [[(3, 6), (21, 6)], [(9, 3), (15, 3)], [(6, 6), (7, 21), (17, 21), (18, 6)],
              [(10, 10), (10, 17)], [(14, 10), (14, 17)]],
    'monitor': [[(8, 21), (16, 21)], [(12, 17), (12, 21)]],
}


def icon(p, name, x, y, size, ink, width=1.85):
    p.save()
    p.translate(x-size/2, y-size/2)
    p.scale(size/24, size/24)
    p.setPen(QPen(color(ink), width, Qt.SolidLine, ROUND, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    for line in STROKES.get(name, ()):
        p.drawPolyline([QPointF(*point) for point in line])
    if name == 'power':
        p.drawArc(QRectF(3.5, 3.7, 17, 17), 128*16, 284*16)
    elif name == 'theme':
        p.drawEllipse(QRectF(3, 3, 18, 18))
        p.setBrush(color(ink))
        p.drawPie(QRectF(3, 3, 18, 18), 90*16, -180*16)
    elif name == 'stop':
        box(p, QRectF(4, 4, 16, 16), 4, color(ink))
    elif name == 'monitor':
        p.drawRoundedRect(QRectF(2, 3, 20, 14), 2.5, 2.5)
    elif name == 'key':
        p.drawRoundedRect(QRectF(1.5, 5, 21, 14), 3, 3)
        for yy in (9, 12.4):
            for xx in (6, 10, 14, 18):
                p.drawPoint(QPointF(xx, yy))
    elif name in BUTTONS or name == 'mouse':
        body = QPainterPath()
        body.addRoundedRect(QRectF(4.5, 1.8, 15, 20.4), 7.5, 7.5)
        p.drawPath(body)
        p.setClipPath(body)
        p.drawLine(QPointF(12, 2), QPointF(12, 10.4))
        p.drawLine(QPointF(4.5, 10.4), QPointF(19.5, 10.4))
        if name in ('left', 'right'):
            p.fillRect(QRectF(4 if name == 'left' else 12, 1, 8, 9.5), color(ink))
        elif name == 'middle':
            box(p, QRectF(9.4, 3.5, 5.2, 6), 2.6, color(ink))
    p.restore()


def logo(size):
    """Use the same vector master for the window, taskbar, tray and executable."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    svg = QSvgRenderer(str(Path(__file__).resolve().parent/'assets'/'dualclicker.svg'))
    if not svg.isValid():
        p = painter(pix)
        p.scale(size/64, size/64)
        box(p, QRectF(1, 1, 62, 62), 15, color('#102447'))
        p.setPen(QPen(color('#77dfe9'), 8, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(12, 12, 40, 40), -35*16, 165*16)
        p.setBrush(color('white'))
        p.setPen(Qt.NoPen)
        p.drawPolygon([QPointF(10, 24), QPointF(21, 55), QPointF(28, 43), QPointF(40, 37)])
        p.end()
        return pix
    p = painter(pix)
    svg.render(p, QRectF(0, 0, size, size))
    p.end()
    return pix


def motion_enabled():
    """Honour the Windows client-area animation preference."""
    if REDUCED or QUALITY == 'flat':
        return False
    try:
        enabled = ctypes.c_int()
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
            return bool(enabled.value)
    except AttributeError:
        pass
    return True


def animation(widget, callback, duration=170):
    a = QVariantAnimation(widget)
    a.setEasingCurve(QEasingCurve.OutCubic)
    a.setProperty('motionDuration', duration)
    a.setDuration(duration if motion_enabled() else 0)
    a.valueChanged.connect(callback)
    return a


def scene(widget):
    """The internal window scene before labels or interactive controls are drawn."""
    window = widget.window()
    texture = getattr(window, 'bg', None) or getattr(window, '_film', None)
    return texture, widget.mapTo(window, QPointF())


def _surface(p, bg, origin, r, radius):
    """Refract the window's own texture. Each band is one physical pixel.

    The offset and its first derivative vanish at both edges of the bevel.
    Paint outer to inner, clipping to rounded contours, then cache the result.
    """
    scale = bg.devicePixelRatio()
    path = QPainterPath()
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    n = max(5, round(11*scale))
    for i in range(n+1):
        t = i/n
        inset = i/scale
        bend = 5.3 * 16*t*t*(1-t)*(1-t)
        rim = r.adjusted(inset, inset, -inset, -inset)
        path.clear()
        path.addRoundedRect(rim, radius-inset, radius-inset)
        if i != n:
            # Restrict actual painting to a thin band, avoiding a full redraw
            # for every sample on large high-DPI panes.
            inner = rim.adjusted(2/scale, 2/scale, -2/scale, -2/scale)
            path.addRoundedRect(inner, radius-inset-2/scale, radius-inset-2/scale)
        p.setClipPath(path)
        src = rim.translated(origin).adjusted(bend, bend, -bend, -bend)
        p.drawPixmap(rim, bg, QRectF(src.topLeft()*scale, src.size()*scale))
    p.restore()


class Panel(QWidget):
    """Cached glass, with a local reflection that follows a nearby pointer."""
    def __init__(self):
        super().__init__()
        self._cache_key = self._surface = None
        self._light = QPointF()
        self._intensity = 0.
        self._fade = animation(self, self._light_level, 150)
        self._follow = animation(self, self._move_light, 94)
        self.setAttribute(Qt.WA_Hover)

    def _update_rim(self):
        # Pointer light only travels along the perimeter. Repainting the
        # entire panel would also repaint the speed editors on every frame.
        r = self.rect()
        self.update(QRegion(r).subtracted(QRegion(r.adjusted(16, 16, -16, -16))))

    def _move_light(self, pos):
        self._light = pos
        self._update_rim()

    def _light_level(self, value):
        self._intensity = value
        self._update_rim()

    def event(self, e):
        if e.type() in (QEvent.HoverEnter, QEvent.HoverMove, QEvent.HoverLeave):
            if self._fade.duration() and not SOLID:
                leave = e.type() == QEvent.HoverLeave
                if not leave:
                    self._follow.stop()
                    if e.type() == QEvent.HoverEnter:
                        self._move_light(e.position())
                    else:
                        self._follow.setStartValue(self._light)
                        self._follow.setEndValue(e.position())
                        self._follow.start()
                if e.type() != QEvent.HoverMove:
                    self._fade.stop()
                    self._fade.setStartValue(self._intensity)
                    self._fade.setEndValue(0. if leave else 1.)
                    self._fade.start()
        return super().event(e)

    def lens_rect(self):
        return QRectF(self.rect()).adjusted(3, 2, -3, -5)

    def paintEvent(self, event):
        scale = self.devicePixelRatioF()
        key = self.size(), scale, DARK, SOLID, QUALITY
        r = self.lens_rect()
        if key != self._cache_key:
            self._cache_key = key
            self._surface = QPixmap(self.size()*scale)
            self._surface.setDevicePixelRatio(scale)
            self._surface.fill(Qt.transparent)
            p = painter(self._surface)
            if not SOLID:
                shadow = QPainterPath()
                shadow.addRect(QRectF(self.rect()))
                shadow.addRoundedRect(r, 25, 25)
                p.setClipPath(shadow)
                for i in (3, 2, 1):
                    box(p, r.adjusted(-i, 1, i, 1.5+i), 25+i,
                        color('#020819' if DARK else '#1c4283', 19 if DARK else 12))
                p.setClipping(False)
            if SOLID or QUALITY == 'flat':
                tint(p, r, 25)
            else:
                rim(p, r, 25)
            p.end()
        p = painter(self)
        p.drawPixmap(0, 0, self._surface)
        if self._intensity > .001 and self._fade.duration() and not SOLID:
            glint(p, r, 25, self._light, self._intensity)
            glint(p, r, 25, r.center()*2-self._light, self._intensity*.35)
        p.end()


def rim(p, r, radius, power=1.):
    """Light catching two opposite arcs of glass. Leave the centre clear."""
    def light(a):
        return color('white', min(255, a*power*(.67 if DARK else 1.)))
    edge = linear(r, [(0, light(239)), (.24, light(69)), (.55, light(24)),
                      (.78, light(52)), (1, light(217))], True)
    box(p, r, radius, Qt.NoBrush, edge, .95)


def glint(p, r, radius, pos, strength):
    """A travelling highlight on the curved shoulder, clear through the middle."""
    spread = min(154., max(53., r.width()*.52))
    glow = QRadialGradient(pos, spread)
    glow.setColorAt(0., color('white', 239*strength))
    glow.setColorAt(.46, color('#c5fbff', 103*strength))
    glow.setColorAt(1., color('#95bfff', 0))
    for inset, opacity, width in ((2.4, .13, 4.5), (.35, .97, 1.45)):
        p.save()
        p.setOpacity(p.opacity()*opacity)
        box(p, r.adjusted(inset, inset, -inset, -inset),
            radius-inset, Qt.NoBrush, QBrush(glow), width)
        p.restore()


def lens(p, widget, r, radius, kind='key', *, lift=1., compression=0.):
    """Refract the scene below the control once per shape or texture change."""
    if SOLID or QUALITY == 'flat':
        box(p, r, radius, color('#203149' if DARK else '#ffffff'), color(MUTED, 95))
        return
    texture, origin = scene(widget)
    if lift:
        shadow = '#020b18' if DARK else '#0c417b'
        p.save()
        outside = QPainterPath()
        outside.addRect(QRectF(widget.rect()))
        outside.addRoundedRect(r, radius, radius)
        p.setClipPath(outside, Qt.IntersectClip)
        for grow, level in ((1.4, 14), (.45, 31)):
            box(p, r.adjusted(-grow, .3, grow, grow+.9*lift), radius+grow,
                color(shadow, level*lift*(1.6 if DARK else 1.)))
        p.restore()
    if (texture is not None and not texture.isNull()
            and not getattr(widget.window(), 'resizing', False)):
        at = r.translated(origin)
        scale = widget.devicePixelRatioF() if QUALITY == 'fine' else 1.
        key = texture.cacheKey(), at, scale, radius, kind, DARK, compression
        if key != getattr(widget, '_lens_key', None):
            widget._lens = refract(texture, at, radius, kind, DARK, scale, compression)
            widget._lens_key = key
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(r, widget._lens)
    rim(p, r, radius)


class _FieldGlass:
    """Draw the window material beneath Qt's editor, caret and focus state."""
    def paintEvent(self, event):
        if not SOLID and QUALITY != 'flat':
            with QPainter(self) as p:
                p.setRenderHint(QPainter.Antialiasing)
                lens(p, self, QRectF(self.rect()).adjusted(1, 1, -1, -1), 11, lift=.38)
        super().paintEvent(event)


class Choice(_FieldGlass, QComboBox):
    pass


class Number(_FieldGlass, QSpinBox):
    pass


class Seconds(_FieldGlass, QDoubleSpinBox):
    pass


class TextField(_FieldGlass, QLineEdit):
    pass


class Button(QAbstractButton):
    def __init__(self, text='', symbol='', style='glass', height=40, accent=BLUE, tip=''):
        super().__init__()
        self.setText(text)
        self.symbol, self.style, self.accent = symbol, style, accent
        self.setFixedHeight(height)
        self.setSizePolicy(EXPAND, FIX)
        self.setCursor(Qt.PointingHandCursor)
        self.setFont(font(15 if style in ('main', 'stop') else 14,
                          600 if style in ('main', 'bind') else 400))
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip(tip)
        if tip:
            self.setAccessibleName(tip)
        self.level = 0.
        self.anim = animation(self, self._set_level, 130)
        self.setMouseTracking(True)
        self.light = None
        self.pressure = 0.
        self.press_anim = animation(self, self._set_pressure, 78)
        self.pressed.connect(lambda: self._press(True))
        self.released.connect(lambda: self._press(False))
        self.keyboard_focus = False
        if style == 'switch':
            self.pos = 0.
            self.slide = animation(self, self._set_pos, 210)
            self.toggled.connect(self._slide)

    def _set_pos(self, value):
        self.pos = value
        self.update()

    def _slide(self, checked):
        self.slide.stop()
        if not self.isVisible():
            self._set_pos(float(checked))
            return
        self.slide.setStartValue(self.pos)
        self.slide.setEndValue(float(checked))
        self.slide.start()

    def focusInEvent(self, e):
        self.keyboard_focus = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason,
                                            Qt.ShortcutFocusReason)
        super().focusInEvent(e)

    def keyPressEvent(self, e):
        # A bound Space/arrow must not also activate the last focused button.
        names = {Qt.Key_Space: 'space', Qt.Key_Left: 'left', Qt.Key_Right: 'right',
                 Qt.Key_Up: 'up', Qt.Key_Down: 'down'}
        key = names.get(e.key())
        window = self.window()
        engine = getattr(window, 'engine', None)
        if key and engine:
            triggers = [engine.master]
            if engine.enabled:
                triggers.extend(c.trigger for c in engine.channels)
            if any(t and t.get('key') == key for t in triggers):
                e.accept()
                return
        if key and getattr(window, 'capturing', False):
            e.accept()
            return
        super().keyPressEvent(e)

    def sizeHint(self):
        return QSize(42, self.height())

    def _set_level(self, value):
        self.level = value
        self.update()

    def _animate(self, value):
        self.anim.stop()
        self.anim.setStartValue(self.level)
        self.anim.setEndValue(value)
        self.anim.start()

    def enterEvent(self, e):
        self._animate(1.)

    def leaveEvent(self, e):
        self._animate(0.)

    def _press(self, pressed):
        self.press_anim.stop()
        if not self.isVisible() or self.autoRepeat():
            self._set_pressure(float(pressed))
            return
        start = self.pressure
        if self.press_anim.duration():
            self.press_anim.setCurrentTime(0)
            self.press_anim.setDuration(78 if pressed else 168)
        self.press_anim.setStartValue(start)
        self.press_anim.setEndValue(float(pressed))
        self.press_anim.start()

    def _set_pressure(self, value):
        self.pressure = value
        self.update()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self.anim.duration() and self.style in ('main', 'glass', 'bind', 'stop'):
            self.light = event.position()
            self.update()

    def paintEvent(self, event):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        x, y = r.center().x(), r.center().y()
        h = self.level if self.isEnabled() else 0
        s = self.style
        down = self.pressure if self.isEnabled() else 0
        inset = min(2.2, r.width()*.014)*down
        r.adjust(inset, 1.15*down, -inset, -.45*down)
        rad = min(r.height()*.5, 24 if s in ('main','stop') else 16)
        if s in ('main','glass','bind','stop'):
            r.adjust(.7, .1, -.7, -1.2)
            y = r.center().y()
        ink = self.accent if self.isChecked() or h>.45 else TEXT
        if not self.isEnabled():
            ink = MUTED
            p.setOpacity(.76)
        if s == 'main':
            if SOLID or QUALITY == 'flat':
                box(p, r, rad, color('#1a5cd5'))
                ink = 'white'
            else:
                lens(p, self, r, rad, 'action', lift=1.-down, compression=down)
                ink = '#f4faff' if DARK else '#00368c'
                wash = '#3287ff' if DARK else '#1574ff'
                box(p, r, rad, linear(r, [(0., color(wash, 82 if DARK else 36)),
                                         (1., color(wash, 116 if DARK else 78))], True),
                    color(wash, 109), .85)
                rim(p, r, rad, .72)
        elif s == 'switch':
            # Retain the thumb's leading edge when direction reverses.
            pos = self.pos
            stretch = math.sin(math.pi*pos)*3.4 + 1.4*down
            c = blend('#435774' if DARK else '#9eafc4', '#2f6add' if DARK else '#185bd5', pos)
            track = QRectF(x-21, y-12, 42, 24)
            thumb = QRectF(x-18.6+18*pos-stretch*.5, y-9.5, 19.2+stretch, 19)
            if SOLID or QUALITY == 'flat':
                box(p, track, 12, c)
                box(p, thumb, 9.5, color('white'))
            else:
                path = QPainterPath()
                path.addRoundedRect(track, 12, 12)
                path.addRoundedRect(thumb, 9.5, 9.5)
                p.fillPath(path, c)
                lens(p, self, thumb, 9.5, 'thumb', lift=1.-down, compression=down)
                box(p, thumb, 9.5, color('white', (99 if DARK else 54)*(1.-.75*down)))
                rim(p, thumb, 9.5, 1.24)
        elif s in ('flat', 'mode', 'square','segment'):
            if s == 'segment':
                if self.isChecked():
                    ink = (('#d0e8ff' if self.accent == BLUE else '#aefff0') if DARK
                           else ('#084bab' if self.accent == BLUE else '#00645c'))
                else:
                    ink = TEXT
            opacity = 24 if self.isChecked() and s != 'segment' else 0
            box(p, r, rad, color(self.accent, opacity+h*18))
        else:
            if s == 'stop':
                ink = RED if self.isEnabled() else MUTED
            if s == 'bind' and not self.symbol:
                ink = self.accent
            lens(p, self, r, rad, 'action' if s == 'stop' else 'key', lift=1.-down, compression=down)
            if s == 'stop' and self.isEnabled():
                box(p, r, rad, color(RED, 14), color(RED, 74))
            if h:
                box(p, r, rad, color(ink, 7*h), color(ink, 50*h))
        if s in ('main','glass','bind','stop') and h and self.anim.duration() and not SOLID:
            light = self.light if self.light is not None else QPointF(x, r.top())
            glint(p, r, rad, light, h*(1.-.35*down))
            glint(p, r, rad, r.center()*2-light, h*.46)
        if down:
            box(p, r, rad, color('#081733', 31*down))
            p.translate(0, down*.45)
        if self.hasFocus() and self.keyboard_focus:
            box(p, r, rad, Qt.NoBrush, color(self.accent, 226), 1.8)
        p.setFont(font(14, 600) if s == 'segment' and self.isChecked() else self.font())
        fm = p.fontMetrics()
        text = self.text()
        if s == 'bind':
            tw = r.width()-42 if self.symbol else r.width()-12
            title = fm.elidedText(text, Qt.ElideRight, max(0,int(tw)))
            gap = 24 if self.symbol else 0
            if gap:
                icon(p, self.symbol, x-(fm.horizontalAdvance(title)+gap)/2+8, y, 17, self.accent)
            if text == '点击绑定':
                p.setFont(font(14))
            p.setPen(color(INK if text != '点击绑定' else self.accent))
            p.drawText(r.adjusted(gap, 0, 0, 0), CENTER, title)
        elif s == 'mode':
            p.setPen(color(self.accent))
            p.drawText(r.adjusted(1, 0, -14, 0), CENTER, text)
            icon(p, 'down', r.right()-12, y, 13, self.accent, 2.2)
        elif s != 'switch':
            gap = (28 if s in ('main','stop') else 25) if text and self.symbol else 0
            tw = fm.horizontalAdvance(text)
            start = x-(tw+gap)/2
            if self.symbol:
                icon(p, self.symbol, start+9 if gap else x, y,
                     20 if s == 'main' else 18, ink, 2 if s == 'main' else 1.8)
            if text:
                p.setPen(color(ink))
                p.drawText(QRectF(start+gap-2, r.y(), tw+4, r.height()), CENTER, text)
        p.end()


def tool(symbol, tip, action, size=34, accent=BLUE):
    button = Button('', symbol, 'square', size, accent, tip)
    button.setFixedWidth(size)
    button.clicked.connect(action)
    return button


class Stepper(QWidget):
    edited = Signal(float)

    def __init__(self, accent, name):
        super().__init__()
        self.accent = accent
        self.setFixedHeight(46)
        self.setSizePolicy(EXPAND, FIX)
        layout = row(0)
        self.setLayout(layout)
        layout.setContentsMargins(3, 0, 3, 0)
        self.spin = Spin()
        self.spin.setAccessibleName(name)
        self.spin.setLocale(QLocale.c())
        self.spin.setRange(1, 100)
        self.spin.setDecimals(2)
        self.spin.setKeyboardTracking(False)
        self.spin.editingFinished.connect(self.spin.clearFocus)
        self.spin.setAlignment(CENTER)
        self.spin.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.spin.setStyleSheet('QDoubleSpinBox { background:transparent; border:0; color:'+tone(INK)+
                                '; selection-background-color:'+accent+'; }')
        self.spin.setFont(font(21, 600, True))
        self.spin.setSizePolicy(QSizePolicy.Ignored, FIX)
        self.spin.valueChanged.connect(self.edited.emit)
        for side in (-1, 1):
            if side > 0:
                layout.addWidget(self.spin, 1)
            btn = tool('minus' if side < 0 else 'plus', ('降低' if side < 0 else '提高')+name,
                       lambda checked=False, d=side: self.spin.stepBy(d), 28, accent)
            btn.setAutoRepeat(True)
            btn.setAutoRepeatDelay(350)
            btn.setAutoRepeatInterval(65)
            layout.addWidget(btn)

    def paintEvent(self, event):
        p = painter(self)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        active = self.spin.hasFocus()
        lens(p, self, rect, 16, lift=.58)
        if active:
            box(p, rect, 16, color(self.accent, 9), color(self.accent, 191), 1.5)
        p.end()


class Spin(QDoubleSpinBox):
    def resizeEvent(self, e):
        super().resizeEvent(e)
        # Keep equal type sizes for both ends while leaving room for 99.99
        # and the editor's caret, even in the narrowest window.
        for size in (21, 20, 19, 18, 17, 16):
            face = font(size, 600, True)
            if QFontMetrics(face).horizontalAdvance('99.99')+8 <= self.width():
                break
        if self.font().pixelSize() != size:
            self.setFont(face)

    def textFromValue(self, value):
        return f'{value:.2f}'.rstrip('0').rstrip('.')

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.parentWidget().update()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.parentWidget().update()

    def wheelEvent(self, e):
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()
