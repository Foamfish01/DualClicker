"""Shared vector materials, controls and channel panel."""
import ctypes
import math

from PySide6.QtCore import (QPointF, QRectF, QSize, Qt, Signal, QVariantAnimation,
                            QEasingCurve, QLocale)
from PySide6.QtGui import (QBrush, QColor, QFont, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QAbstractButton, QDoubleSpinBox, QHBoxLayout, QLabel,
                               QSizePolicy, QWidget)

INK = '#152946'
TEXT = '#344b69'
MUTED = '#526782'
BLUE = '#175ed6'
TEAL = '#00796e'
RED = '#bb3048'
ACCENTS = [BLUE, TEAL]
BRIGHTS = ['#347fff', '#12b8a5']
BUTTONS = ('left', 'right', 'middle')
NAMES = ('左键', '右键', '中键')
CENTER = Qt.AlignCenter
LEFT = Qt.AlignLeft | Qt.AlignVCenter
ROUND = Qt.RoundCap
EXPAND = QSizePolicy.Expanding
FIX = QSizePolicy.Fixed


def color(c, alpha=255):
    v = QColor(c)
    v.setAlpha(round(alpha))
    return v


def font(size=14, weight=400, latin=False):
    f = QFont('Segoe UI' if latin else 'Microsoft YaHei UI')
    f.setPixelSize(size)
    f.setWeight(QFont.Weight(weight))
    return f


def label(text, size=14, weight=400, ink=TEXT, latin=False):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setFont(font(size, weight, latin))
    w.setStyleSheet('color: ' + ink)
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
    """Satin core, dark lower lip, opposing highlights at the two edges."""
    rim = linear(r, [(0, '#ffffff'), (.36, '#a0ffffff'), (.70, '#58adcae6'),
                     (1, '#ecffffff')], True)
    white = lambda a: color('white', a * opacity)
    box(p, r, radius, linear(r, [(0, white(222)), (.05, white(157)),
        (.48, white(126)), (.92, white(152)), (1, white(204))]), rim, 1.35)
    box(p, r.adjusted(1.5, 1.5, -1.5, -1.5), radius-1.5, Qt.NoBrush,
        linear(r, [(0, white(134)), (.07, white(0)), (.89, white(0)),
                   (1, color('#558ec2', 33))]), 1.5)


def backdrop(p, r):
    """A continuous sheet of water behind all panels, cached by the window."""
    p.save()
    path = QPainterPath()
    path.addRoundedRect(r, 26, 26)
    p.setClipPath(path)
    p.translate(r.topLeft())
    p.scale(r.width()/800, r.height()/620)
    base = QRectF(0, 0, 800, 620)
    p.fillRect(base, linear(base, [(0, '#eaf3ff'), (.45, '#d5ebff'), (1, '#b8e8ef')], True))
    halo(p, 2, 322, 415, '#66a6ff', 190)
    halo(p, 465, -12, 330, '#b7a1ff', 170)
    halo(p, 763, 266, 355, '#66eddb', 194)
    halo(p, 191, 567, 330, '#bcadff', 174)
    halo(p, 635, 643, 290, '#e9ffff', 255)
    # Curved translucent folds with edge highlights.
    for i, (y, end, hue) in enumerate(((268, -125, '#77a3ff'),
                                        (410, 44, '#697afc'), (546, 157, '#02bacc'),
                                        (719, 295, '#87deff'))):
        curve = QPainterPath(QPointF(-60, y))
        curve.cubicTo(182, y-326+i*138, 442, end+534-i*66, 862, end-58)
        sheet = QPainterPath(curve)
        sheet.lineTo(860, 730)
        sheet.lineTo(-60, 730)
        sheet.closeSubpath()
        grad = QLinearGradient(254, y-42, 341, y+205)
        grad.setColorAt(0, color('white', 84))
        grad.setColorAt(.33, color(hue, 67))
        grad.setColorAt(1, color(hue, 0))
        p.fillPath(sheet, grad)
        for width, opacity in [(56, 12), (28, 19), (13, 25), (4, 58), (1.35, 167)]:
            p.strokePath(curve, QPen(color('white', opacity), width))
    halo(p, 370, 309, 307, '#f5fbff', 148)
    halo(p, 36, 19, 213, '#ffffff', 176)
    halo(p, 804, 545, 180, '#48bed6', 119)
    p.restore()
    box(p, r, 26, Qt.NoBrush, color('white', 210), 1.5)


# 24-unit stroke icons, sharing the same cap, join and optical size.
STROKES = {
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
    p.setPen(QPen(QColor(ink), width, Qt.SolidLine, ROUND, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    for line in STROKES.get(name, ()):
        p.drawPolyline([QPointF(*point) for point in line])
    if name == 'power':
        p.drawArc(QRectF(3.5, 3.7, 17, 17), 128*16, 284*16)
    elif name == 'stop':
        box(p, QRectF(4, 4, 16, 16), 4, QColor(ink))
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
            p.fillRect(QRectF(4 if name == 'left' else 12, 1, 8, 9.5), QColor(ink))
        elif name == 'middle':
            box(p, QRectF(9.4, 3.5, 5.2, 6), 2.6, QColor(ink))
    p.restore()


def logo(size):
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = painter(pix)
    r = QRectF(1, 1, size-2, size-2)
    box(p, r, size*.30, linear(r, [(0, '#71dcff'), (.44, '#327fff'),
        (1, '#403ed4')], True), color('white', 203), size*.025)
    p.scale(size/40, size/40)
    p.setPen(QPen(color('white', 240), 2.2, Qt.SolidLine, ROUND, Qt.RoundJoin))
    p.setBrush(QColor('white'))
    p.drawPolygon([QPointF(*v) for v in [(14, 14), (30, 20.5), (23, 23),
                                          (20.5, 30)]])
    p.drawLine(22, 22, 29, 29)
    for a,b,c,d in ((9, 9, 11, 11), (16, 7, 16, 9), (7, 16, 9, 16), (21, 11, 23, 9)):
        p.drawLine(a,b,c,d)
    p.end()
    return pix


def animation(widget, callback):
    a = QVariantAnimation(widget)
    a.setEasingCurve(QEasingCurve.OutCubic)
    a.setDuration(170)
    try:
        enabled = ctypes.c_int()
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
            if not enabled.value:
                a.setDuration(0)
    except AttributeError:
        pass
    a.valueChanged.connect(callback)
    return a


class Panel(QWidget):
    def paintEvent(self, event):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(3, 2, -3, -6)
        for i in (1, 2, 3):
            box(p, r.adjusted(-i, 2, i, i+2), 22+i, color('#2c579a', 9))
        # Sample the actual backdrop through a curved rim. Each inset bends
        # the image a little further inwards. Text is drawn above the lens.
        bg = getattr(self.window(), 'bg', None)
        if bg and not bg.isNull():
            p.save()
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            ratio = bg.devicePixelRatio()
            offset = QPointF(self.mapTo(self.window(), self.rect().topLeft()))
            for inset, bend in ((0, -6), (1.5, 0), (3, 5), (5, 9)):
                clip = QPainterPath()
                clip.addRoundedRect(r.adjusted(inset, inset, -inset, -inset), 22-inset, 22-inset)
                p.setClipPath(clip)
                src = r.translated(offset).adjusted(bend, bend, -bend, -bend)
                p.drawPixmap(r, bg, QRectF(src.topLeft()*ratio, src.size()*ratio))
            p.restore()
        tint(p, r, opacity=.94)
        box(p, r.adjusted(2, 2, -2, -2), 20, Qt.NoBrush, linear(r, [
            (0, '#adffffff'), (.15, '#04ffffff'), (.75, '#00ffffff'), (1, '#76ffffff')], True), 2.5)
        p.end()


class Button(QAbstractButton):
    def __init__(self, text='', symbol='', style='glass', height=40, accent=BLUE, tip=''):
        super().__init__()
        self.setText(text)
        self.symbol, self.style, self.accent = symbol, style, accent
        self.setFixedHeight(height)
        self.setSizePolicy(EXPAND, FIX)
        self.setCursor(Qt.PointingHandCursor)
        self.setFont(font(16 if style in ('main','stop') else 14, 600 if style != 'flat' else 400))
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip(tip)
        if tip:
            self.setAccessibleName(tip)
        self.level = 0.
        self.anim = animation(self, self._set_level)
        self.keyboard_focus = False
        if style == 'switch':
            self.pos = 0.
            self.slide = animation(self, self._set_pos)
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

    def paintEvent(self, event):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        x, y = r.center().x(), r.center().y()
        h = self.level
        if not self.isEnabled():
            p.setOpacity(.48)
        if self.isDown():
            p.translate(0, 1)
            r.adjust(1, 0, -1, -1)
        s = self.style
        rad = min(r.height()/2, 13 if s in ('bind','glass') else 28)
        ink = self.accent if self.isChecked() or h > .4 else TEXT
        if s == 'main':
            box(p, r.translated(0, 1.5), rad, color('#0a49c4', 90))
            g = linear(r, [(0, '#689fff'), (.13, '#4389ff'), (.66, '#2467ed'),
                           (.96, '#1e56dc'), (1, '#6596ff')])
            box(p, r, rad, g, color('white', 182))
            box(p, r, rad, color('white', h*31))
            box(p, r.adjusted(2, 1.5, -2, -2.5), rad-2, Qt.NoBrush,
                linear(r, [(0, '#99ffffff'), (.4, '#06ffffff'), (1, '#4fa6d5ff')]))
            ink = 'white'
        elif s in ('flat', 'mode', 'square'):
            box(p, r, rad, color(self.accent, (24 if self.isChecked() else 0)+h*22))
        else:
            tint(p, r, rad, .76+h*.22)
            if self.isChecked():
                box(p, r, rad, color(self.accent, 18), color(self.accent, 95))
        if self.isDown():
            box(p, r, rad, color(INK, 22))
        if self.hasFocus() and self.keyboard_focus:
            box(p, r, rad, Qt.NoBrush, color(self.accent, 215), 1.8)

        p.setFont(self.font())
        fm = p.fontMetrics()
        text = self.text()
        if s == 'bind':
            if self.symbol:
                icon(p, self.symbol, r.left()+22, y, 18, self.accent)
            icon(p, 'edit', r.right()-20, y, 16, MUTED)
            p.setPen(QColor(INK if text != '点击绑定' else self.accent))
            p.drawText(r, CENTER, fm.elidedText(text, Qt.ElideRight, int(r.width()-72)))
        elif s == 'mode':
            p.setPen(QColor(self.accent))
            p.drawText(r.adjusted(1, 0, -14, 0), CENTER, text)
            icon(p, 'down', r.right()-12, y, 13, self.accent, 2.2)
        elif s == 'switch':
            on = self.isChecked()
            box(p, QRectF(x-21, y-12, 42, 24), 12, QColor('#2273f3' if on else '#879ebc'))
            box(p, QRectF(x-19+20*self.pos, y-9, 18, 18), 9, QColor('white'))
        else:
            is_stop = s == 'stop'
            gap = (29 if s in ('main', 'stop') else 26) if text and self.symbol else 0
            after = 46 if is_stop else 0
            text = fm.elidedText(text, Qt.ElideRight, max(0, int(r.width()-gap-after-8)))
            tw = fm.horizontalAdvance(text)
            start = x-(tw+gap+after)/2
            if self.symbol:
                icon(p, self.symbol, start+10 if gap else x, y,
                     21 if s == 'main' else 18, RED if is_stop else ink, 2 if s == 'main' else 1.8)
            if text:
                p.setPen(QColor(ink))
                p.drawText(QRectF(start+gap-2, r.y(), tw+4, r.height()), CENTER, text)
            if is_stop:
                tag = QRectF(start+gap+tw+10, y-11, 36, 22)
                box(p, tag, 6, color('#ffffff', 106), color(MUTED, 75))
                p.setFont(font(12, 600, True))
                p.setPen(QColor(MUTED))
                p.drawText(tag, CENTER, 'Esc')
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
        layout.setContentsMargins(4, 0, 4, 0)
        self.spin = Spin()
        self.spin.setAccessibleName(name)
        self.spin.setLocale(QLocale.c())
        self.spin.setRange(1, 100)
        self.spin.setDecimals(2)
        self.spin.setKeyboardTracking(False)
        self.spin.editingFinished.connect(self.spin.clearFocus)
        self.spin.setAlignment(CENTER)
        self.spin.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.spin.setStyleSheet('QDoubleSpinBox { background:transparent; border:0; color:'+INK+
                                '; selection-background-color:'+accent+'; }')
        self.spin.setFont(font(21, 600, True))
        self.spin.setSizePolicy(QSizePolicy.Ignored, FIX)
        self.spin.valueChanged.connect(self.edited.emit)
        for side in (-1, 1):
            if side > 0:
                layout.addWidget(self.spin, 1)
            btn = tool('minus' if side < 0 else 'plus', ('降低' if side < 0 else '提高')+name,
                       lambda checked=False, d=side: self.spin.stepBy(d), 32, accent)
            btn.setAutoRepeat(True)
            btn.setAutoRepeatDelay(350)
            btn.setAutoRepeatInterval(65)
            layout.addWidget(btn)

    def paintEvent(self, event):
        p = painter(self)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        tint(p, rect, 15, .91)
        box(p, rect, 15, Qt.NoBrush, color(self.accent, 197 if self.spin.hasFocus() else 34),
            1.6 if self.spin.hasFocus() else 1)
        p.end()


class Spin(QDoubleSpinBox):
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


class Range(QWidget):
    edited = Signal(float, float)

    def __init__(self, accent):
        super().__init__()
        self.setFixedHeight(34)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip('拖动两端调整范围，拖动中间平移。数值相同时为固定速度。')
        self.values = (20., 30.)
        self.accent = accent
        self.drag = None

    def position(self, v, high=False):
        # Reserve a separate thumb width on the right. Even a 1 CPS span
        # can be adjusted with either handle without hitting its neighbour.
        return 11 + (20 if high else 0) + (self.width()-42)*(math.sqrt(v)-1)/9

    def value(self, pos, high=False):
        frac = (pos-11-(20 if high else 0))/max(1, self.width()-42)
        return round((1+9*min(1, max(0, frac)))**2)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        x = e.position().x()
        l, h = self.position(self.values[0]), self.position(self.values[1], True)
        if l+9 < x < h-9 and self.values[0] != self.values[1]:
            part = 'both'
        else:
            part = 'low' if x < (l+h)/2 else 'high'
        self.drag = (part, x, self.values)
        if min(abs(x-l), abs(x-h)) > 9:
            self.mouseMoveEvent(e)
        self.update()

    def mouseMoveEvent(self, e):
        if not self.drag:
            return
        part, x, (a, b) = self.drag
        v = self.value(e.position().x(), part == 'high')
        if part == 'both':
            d = min(100-b, max(1-a, self.value(e.position().x()-10)-self.value(x-10)))
            self.edited.emit(a+d, b+d)
        elif part == 'low':
            self.edited.emit(min(v,b), b)
        else:
            self.edited.emit(a, max(v,a))

    def mouseReleaseEvent(self, e):
        self.drag = None
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        a, b = self.position(self.values[0]), self.position(self.values[1], True)
        box(p, QRectF(10, 11, self.width()-20, 5), 2.5, color('#7794b3', 64))
        box(p, QRectF(a, 11, max(1, b-a), 5), 2.5, QColor(self.accent))
        for j in range(41):
            x = 11+(self.width()-22)*j/40
            p.setPen(QPen(color(self.accent if a <= x <= b else MUTED, 117 if j%5 == 0 else 56), 1))
            p.drawLine(QPointF(x, 23), QPointF(x, 29 if j%5 == 0 else 26))
        for x in sorted({a,b}):
            halo(p, x, 15, 14, INK, 97)
            box(p, QRectF(x-9, 4.5, 18, 18), 9, QColor('white'), color(self.accent, 135), 1.15)
            box(p, QRectF(x-5, 8.5, 10, 10), 5, QColor(self.accent))
        p.end()
