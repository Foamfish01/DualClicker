"""Shared vector materials, controls and channel panel."""
import ctypes
import math
from pathlib import Path
from PySide6.QtSvg import QSvgRenderer

from PySide6.QtCore import (QEvent, QPointF, QRectF, QSize, Qt, Signal, QVariantAnimation,
                            QEasingCurve, QLocale)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QAbstractButton, QDoubleSpinBox, QHBoxLayout, QLabel,
                               QSizePolicy, QWidget)
from speed_range import Range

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
    if DARK:
        box(p, r, radius, linear(r, [(0, '#eb24354d'), (1, '#e4162337')], True),
            linear(r, [(0, '#566a89a6'), (1, '#267e9db5')], True))
        return
    white = lambda a: color('white', a * opacity)
    edge = linear(r, [(0, white(248)), (.34, white(174)),
                      (.66, color('#96b6cd', 64)), (1, white(210))], True)
    box(p, r, radius, linear(r, [(0, white(185)), (.5, white(151)),
                                 (1, white(169))], True), edge, .95)


def backdrop(p, r):
    """One painted background. Light from the folds continues under the lenses."""
    if SOLID:
        box(p, r, 23, color('#060b14' if DARK else '#e9eff8'), color(MUTED))
        return
    p.save()
    path = QPainterPath()
    path.addRoundedRect(r, 23, 23)
    p.setClipPath(path)
    p.translate(r.topLeft())
    p.scale(r.width()/800, r.height()/530)
    base = QRectF(0, 0, 800, 530)
    if DARK:
        p.fillRect(base, linear(base, [(0, '#0d1425'), (.5, '#101b2c'), (1, '#0b1a28')], True))
        halo(p, 178, 35, 405, '#305497', 126)
        halo(p, 674, 187, 360, '#086762', 114)
        halo(p, 383, 521, 375, '#29435f', 97)
        for y, hue in ((378, '#99bbff'), (496, '#79daeb')):
            line = QPainterPath(QPointF(-20, y))
            line.cubicTo(290, y-380, 526, y+138, 852, y-288)
            p.strokePath(line, QPen(color(hue, 12), 19))
            p.strokePath(line, QPen(color(hue, 49), 1.1))
        p.restore()
        box(p, r, 23, Qt.NoBrush, color('#a7caff', 78))
        return
    p.fillRect(base, linear(base, [(0, '#eff5ff'), (.50, '#dae8fa'), (1, '#d7f3f2')], True))
    halo(p, 94, 246, 356, '#8ebaff', 209)
    halo(p, 408, -4, 356, '#adaefc', 154)
    halo(p, 742, 183, 295, '#67dacf', 193)
    halo(p, 325, 549, 300, '#92b6fd', 123)
    # Edge-lit sheets, each one defined in the same coordinate system as the
    # controls. Contrast sits in the gaps, not behind the digits.
    for start, points, hue, alpha in [
            (135, (205, -91, 455, 273, 857, -67), '#6088ed', 90),
            (389, (278, 38, 481, 509, 887, 66), '#668cf0', 75),
            (543, (239, 300, 427, 626, 900, 194), '#2689c6', 104)]:
        curve = QPainterPath(QPointF(-64, start))
        curve.cubicTo(*points)
        layer = QPainterPath(curve)
        layer.lineTo(920, 620)
        layer.lineTo(-70, 620)
        layer.closeSubpath()
        grad = QLinearGradient(144, start-115, 172, start+53)
        grad.setColorAt(0, color('white', 108))
        grad.setColorAt(.34, color(hue, alpha))
        grad.setColorAt(1, color(hue, 0))
        p.fillPath(layer, grad)
        for width, strength in ((34, 12), (15, 19), (6, 27), (1.05, 157)):
            p.strokePath(curve, QPen(color('white', strength), width))
    halo(p, 17, 5, 273, '#ffffff', 200)
    halo(p, 397, 269, 274, '#eff6ff', 178)
    halo(p, 762, 512, 183, '#81dce4', 127)
    p.restore()
    box(p, r, 23, Qt.NoBrush, color('white', 212), 1.1)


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
        bend = 3.2 * 16*t*t*(1-t)*(1-t)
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
        self.setAttribute(Qt.WA_Hover)

    def _light_level(self, value):
        self._intensity = value
        self.update()

    def event(self, e):
        if e.type() in (QEvent.HoverEnter, QEvent.HoverMove, QEvent.HoverLeave):
            if self._fade.duration():
                leave = e.type() == QEvent.HoverLeave
                if not leave:
                    self._light = e.position()
                    self.update()
                if e.type() != QEvent.HoverMove:
                    self._fade.stop()
                    self._fade.setStartValue(self._intensity)
                    self._fade.setEndValue(0. if leave else 1.)
                    self._fade.start()
        return super().event(e)

    def paintEvent(self, event):
        bg = getattr(self.window(), 'bg', None)
        scale = self.devicePixelRatioF()
        origin = QPointF(self.mapTo(self.window(), self.rect().topLeft()))
        key = self.size(), scale, origin, bg.cacheKey() if bg else 0
        r = QRectF(self.rect()).adjusted(3, 2, -3, -5)
        if key != self._cache_key:
            self._cache_key = key
            self._surface = QPixmap(self.size()*scale)
            self._surface.setDevicePixelRatio(scale)
            self._surface.fill(Qt.transparent)
            p = painter(self._surface)
            for i in (3, 2, 1):
                box(p, r.adjusted(-i, 1, i, 1.5+i), 21+i, color('#355a87', 5))
            if (QUALITY == 'fine' and not SOLID and bg and not bg.isNull()
                    and not getattr(self.window(), 'resizing', False)):
                _surface(p, bg, origin, r, 21)
            tint(p, r, 21, .99)
            p.end()
        p = painter(self)
        p.drawPixmap(0, 0, self._surface)
        if self._intensity > .001 and self._fade.duration() and not SOLID:
            g = QRadialGradient(self._light, 144)
            g.setColorAt(0, color('white', 226*self._intensity))
            g.setColorAt(1, color('white', 0))
            box(p, r, 21, Qt.NoBrush, QBrush(g), 1.55)
        p.end()


def keycap(p, r, radius, hover, down, accent, stop=False):
    """Diffuse face, a hairline at the rim and a soft contact shadow."""
    if SOLID:
        box(p, r, radius, color('#203149' if DARK else '#ffffff'), color(accent, 155))
        return
    face = '#aac9fc' if DARK else '#ffffff'
    base = 29 if DARK else 178
    lift = 1-down
    shadow = '#030811' if DARK else '#2a4c7c'
    box(p, r.translated(0, 1.35*lift), radius, color(shadow, 37*lift if DARK else 20*lift))
    rim = linear(r, [(0, color('#c4deff' if DARK else '#ffffff', 59 if DARK else 252)),
                     (.48, color('#8ca8cc', 40 if DARK else 56)),
                     (1, color('#6384ad', 43 if DARK else 79))])
    fill = linear(r, [(0, color(face, base+hover*(11 if DARK else 29))),
                      (1, color(face, base-(7 if DARK else 28)))], True)
    box(p, r, radius, fill, rim, .96)
    if stop or hover > 0:
        box(p, r, radius, color(accent, (10 if stop else 0)+hover*8),
            color(accent, (38 if stop else 0)+hover*54), .9)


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
        if self.press_anim.duration():
            self.press_anim.setDuration(78 if pressed else 168)
        self.press_anim.setStartValue(self.pressure)
        self.press_anim.setEndValue(float(pressed))
        self.press_anim.start()

    def _set_pressure(self, value):
        self.pressure = value
        self.update()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self.anim.duration() and self.style in ('main', 'glass', 'bind', 'stop'):
            self.light = event.position().x()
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
        rad = min(r.height()*.39, 16 if s in ('main','stop') else 12)
        if s in ('main','glass','bind','stop'):
            r.adjust(.7, .1, -.7, -1.2)
            y = r.center().y()
        ink = self.accent if self.isChecked() or h>.45 else TEXT
        if not self.isEnabled():
            ink = MUTED
            p.setOpacity(.76)
        if s == 'main':
            if not SOLID:
                shadow = '#030815' if DARK else '#1c438d'
                for spread, strength in ((1.6, 16), (.65, 25)):
                    box(p, r.adjusted(-spread, 1, spread, 1+spread), rad+spread,
                        color(shadow, strength*(1-down)))
            stops = ([(0, '#427cec'), (.58, '#326be1'), (1, '#2c5fd1')] if DARK else
                     [(0, '#2469e5'), (.52, '#195bda'), (1, '#174ec0')])
            edge = linear(r, [(0, '#4c84ea'), (.56, '#235dd1'), (1, '#184aad')], True)
            box(p, r, rad, linear(r, stops, True), edge, .9)
            if not SOLID:
                box(p, r.adjusted(.65, .65, -.65, -.65), rad-.65, Qt.NoBrush,
                    linear(r, [(0, color('white', 69)), (.42, color('white', 6)),
                               (1, color('white', 22))]), .8)
            ink = 'white'
        elif s == 'switch':
            # Retain the thumb's leading edge when direction reverses.
            pos = self.pos
            stretch = math.sin(math.pi*pos)*3.4 + 1.4*down
            c = blend('#435774' if DARK else '#9eafc4', '#2f6add' if DARK else '#185bd5', pos)
            box(p, QRectF(x-21, y-12, 42, 24), 12, c)
            rim = QRectF(x-18.6+18*pos-stretch*.5, y-9.5, 19.2+stretch, 19)
            box(p, rim.translated(0, 1), 9.5, color('#051835', 55))
            box(p, rim, 9.5, color('white', 251))
        elif s in ('flat', 'mode', 'square','segment'):
            if s == 'segment':
                ink = self.accent if self.isChecked() else TEXT
            opacity = 24 if self.isChecked() and s != 'segment' else 0
            box(p, r, rad, color(self.accent, opacity+h*18))
        else:
            if s == 'stop':
                ink = RED if self.isEnabled() else MUTED
            if s == 'bind' and not self.symbol:
                ink = self.accent
            keycap(p, r, rad, h, down, ink, s == 'stop' and self.isEnabled())
        if s in ('main','glass','bind','stop') and h and self.anim.duration():
            g = QRadialGradient(QPointF(self.light if self.light is not None else x, -5),
                                min(r.width()*.62, 136))
            g.setColorAt(0, color('white', (26 if s == 'main' else 21 if DARK else 62)*h))
            g.setColorAt(1, color('white', 0))
            box(p, r, rad, QBrush(g))
        if down:
            box(p, r, rad, color('#081733', 31*down))
            p.translate(0, down*.45)
        if self.hasFocus() and self.keyboard_focus:
            box(p, r, rad, Qt.NoBrush, color(self.accent, 226), 1.8)
        p.setFont(self.font())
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
        fill = color('#091526', 164 if active else 119) if DARK else color('#ffffff', 187 if active else 119)
        stroke = color(self.accent, 193) if active else color('#7395b4', 69 if DARK else 53)
        box(p, rect, 12, fill, stroke, 1.5 if active else .95)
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
