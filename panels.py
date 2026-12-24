"""Channel editor, segmented mouse selection and live heads-up display."""
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import QApplication, QButtonGroup, QMenu, QVBoxLayout, QWidget
from glass import (ACCENTS, BRIGHTS, BUTTONS, CENTER, INK, LEFT, MUTED,
                   NAMES, Button, Panel, Range, Stepper, animation,
                   box, color, font, halo, icon, label, linear, painter, row)


class Segments(QWidget):
    selected = Signal(int)

    def __init__(self, accent):
        super().__init__()
        self.setFixedHeight(42)
        layout = row(0)
        layout.setContentsMargins(3, 3, 3, 3)
        self.setLayout(layout)
        self.accent = accent
        self.pos = 0.
        self.anim = animation(self, self._move)
        self.group = QButtonGroup(self)
        for i, name in enumerate(NAMES):
            b = Button(name, style='flat', height=36, accent=accent)
            b.setCheckable(True)
            self.group.addButton(b, i)
            layout.addWidget(b, 1)
        self.group.idClicked.connect(self.selected.emit)

    def _move(self, value):
        self.pos = value
        self.update()

    def select(self, i, animate=False):
        self.group.button(i).setChecked(True)
        self.anim.stop()
        if animate:
            self.anim.setStartValue(self.pos)
            self.anim.setEndValue(float(i))
            self.anim.start()
        else:
            self._move(float(i))

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        box(p, r, 14, color('#6c8faa', 34), color('white', 171))
        w = (self.width()-6)/3
        rect = QRectF(4+w*self.pos, 4, w-2, self.height()-8)
        box(p, rect.translated(0, 1.5), 11, color('#294584', 31))
        box(p, rect, 11, QColor('white'), color('white', 190))
        p.end()


class Badge(QWidget):
    def __init__(self, text='未启用', ink=MUTED, filled=True):
        super().__init__()
        self.filled = filled
        self.setFixedSize(88 if filled else 74, 32)
        self.state = None
        self.put(text, ink)

    def put(self, text, ink):
        if (text, ink) != self.state:
            self.state = text, ink
            self.setAccessibleName(text)
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        text, ink = self.state
        p.setFont(font(13, 600))
        l = (self.width()-p.fontMetrics().horizontalAdvance(text)-16)/2 if self.filled else (
            self.width()-p.fontMetrics().horizontalAdvance(text)-17)
        if self.filled:
            box(p, QRectF(self.rect()).adjusted(1, 1, -1, -1), 15,
                color('white', 159), color('white', 189))
        if ink != MUTED:
            halo(p, l+4, 16, 10, ink, 74)
        box(p, QRectF(l, 12, 8, 8), 4, QColor(ink))
        p.setPen(QColor(ink))
        p.drawText(QRectF(l+16, 0, self.width()-l-15, self.height()), LEFT, text)
        p.end()


class MouseIcon(QWidget):
    def __init__(self, ch, index):
        super().__init__()
        self.ch, self.index = ch, index
        self.setFixedSize(42, 42)

    def paintEvent(self, e):
        p = painter(self)
        accent = ACCENTS[self.index]
        r = QRectF(1, 1, 40, 40)
        box(p, r, 15, linear(r, [(0, color('white', 214)), (1, color(BRIGHTS[self.index], 69))],
                             True), color('white', 231), 1.2)
        icon(p, self.ch.button, 21, 21, 24, accent)
        p.end()


class Counter(QWidget):
    def __init__(self, c, accent):
        super().__init__()
        self.setFixedHeight(34)
        self.ch, self.accent = c, accent
        self.setToolTip('实测 CPS 根据最近最多 8 个点击间隔计算。累计次数为本次启动以来的点击数。')

    def paintEvent(self, e):
        p = painter(self)
        icon(p, 'wave', 11, 17, 20, self.accent, 2.1)
        p.setPen(QColor(INK))
        p.setFont(font(19, 600, True))
        cps = self.ch.cps
        text = f'{cps:.1f}' if cps is not None else '– –'
        p.drawText(QRectF(30, -1, 96, 34), LEFT, text)
        x = 38+p.fontMetrics().horizontalAdvance(text)
        p.setFont(font(12, 600, True))
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(x, 1, 50, 34), LEFT, 'CPS')
        count = f'{self.ch.count:,}'
        p.setPen(QColor(INK))
        p.setFont(font(16, 600, True))
        x = self.width()-p.fontMetrics().horizontalAdvance(count)-1
        p.drawText(QRectF(x, 0, self.width()-x, 34), LEFT, count)
        p.setFont(font(13))
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(x-36, 0, 34, 34), LEFT, '累计')
        p.end()


class ChannelPanel(Panel):
    capture = Signal(int)
    notice = Signal(str)

    def __init__(self, engine, i):
        super().__init__()
        self.i, self.engine, self.ch = i, engine, engine.channels[i]
        self.accent = ACCENTS[i]
        self.last = None
        stack = QVBoxLayout(self)
        stack.setContentsMargins(24, 18, 24, 14)
        stack.setSpacing(0)
        header = row(10)
        self.mouse = MouseIcon(self.ch, i)
        header.addWidget(self.mouse)
        name = ('通道一', '通道二')[i]
        header.addWidget(label(name, 19, 700, INK))
        header.addStretch()
        self.badge = Badge(filled=False)
        header.addWidget(self.badge)
        stack.addLayout(header)
        stack.addStretch(5)
        speeds = row(5)
        speeds.addWidget(label('速度范围', 14, 600))
        speeds.addWidget(label('CPS', 13, 600, MUTED, True))
        speeds.addStretch()
        self.mode = Button(style='mode', accent=self.accent, height=30, tip='选择随机方式。两端相同时固定速度。')
        self.mode.setFont(font(13, 500))
        self.mode.setFixedWidth(88)
        self.mode.clicked.connect(self.choose_mode)
        speeds.addWidget(self.mode)
        stack.addLayout(speeds)
        stack.addSpacing(4)
        steps = row(6)
        self.low = Stepper(self.accent, name+'最低速度')
        self.high = Stepper(self.accent, name+'最高速度')
        steps.addWidget(self.low, 1)
        steps.addWidget(label('–', 20, 400, MUTED, True))
        steps.addWidget(self.high, 1)
        stack.addLayout(steps)
        self.low.edited.connect(lambda a: self.set_rates(a, max(a, self.ch.rates[1])))
        self.high.edited.connect(lambda b: self.set_rates(min(b, self.ch.rates[0]), b))
        self.slider = Range(BRIGHTS[i])
        self.slider.edited.connect(self.set_rates)
        stack.addSpacing(3)
        stack.addWidget(self.slider)
        stack.addStretch(3)
        self.segments = Segments(self.accent)
        self.segments.selected.connect(self.select_button)
        self.bind = Button(style='bind', accent=self.accent, height=43, tip=name+'触发键，点击重新绑定')
        self.bind.clicked.connect(lambda: self.capture.emit(self.i))
        for text, w in [('点击键', self.segments), ('触发键', self.bind)]:
            line = row(12)
            line.addWidget(label(text, 14, 500))
            line.addWidget(w, 1)
            stack.addLayout(line)
            stack.addSpacing(6)
            stack.addStretch(2)
        stack.addSpacing(3)
        divider = QWidget()
        divider.setFixedHeight(1)
        divider.setStyleSheet('background:rgba(63,97,135,35)')
        stack.addWidget(divider)
        stack.addSpacing(4)
        stack.addStretch(1)
        self.counter = Counter(self.ch, self.accent)
        stack.addWidget(self.counter)
        self.reload()

    def set_rates(self, a, b):
        self.ch.rates = a, b
        for spin, val in [(self.low.spin, a), (self.high.spin, b)]:
            spin.blockSignals(True)
            spin.setValue(val)
            spin.blockSignals(False)
        self.slider.values = a, b
        self.slider.update()
        self.mode.setText('固定速度' if a == b else
                          ('平滑随机' if self.ch.mode == 'smooth' else '均匀随机'))

    def choose_mode(self):
        menu = QMenu(self)
        for key, text in [('smooth', '平滑随机'), ('uniform', '均匀随机')]:
            item = menu.addAction(text)
            item.setCheckable(True)
            item.setChecked(self.ch.mode == key)
            item.setData(key)
        result = menu.exec(self.mode.mapToGlobal(QPoint(0, self.mode.height())))
        if result:
            self.ch.mode = result.data()
            self.set_rates(*self.ch.rates)
            self.notice.emit('调开速度范围后使用'+result.text() if self.ch.rates[0] == self.ch.rates[1]
                             else ('相邻点击的速度平缓变化' if self.ch.mode == 'smooth' else '每次点击独立抽取速度'))
        menu.deleteLater()

    def select_button(self, index):
        with self.engine.lock:
            if self.ch.trigger and self.ch.trigger.get('button') == BUTTONS[index]:
                self.segments.select(BUTTONS.index(self.ch.button))
                self.notice.emit('触发键和本通道的点击键不能相同')
                return
            self.ch.button = BUTTONS[index]
        self.segments.select(index, True)
        self.mouse.update()

    def reload(self):
        self.mouse.update()
        self.segments.select(BUTTONS.index(self.ch.button))
        self.set_rates(*self.ch.rates)
        self.refresh()

    def refresh(self):
        c = self.ch
        state = (self.engine.enabled, c.trigger, bool(c.run), c.count, c.cps)
        if self.last == state:
            return
        self.last = state
        self.bind.symbol = 'mouse' if c.trigger and c.trigger['kind'] == 'mouse' else 'key'
        title = c.trigger['label'] if c.trigger else '点击绑定'
        if self.bind.text() != title:
            self.bind.setText(title)
        if c.run:
            self.badge.put('连点中', self.accent)
        elif not c.trigger:
            self.badge.put('未绑定', MUTED)
        elif self.engine.enabled:
            self.badge.put('待命', self.accent)
        else:
            self.badge.put('已绑定', MUTED)
        self.counter.update()


class Hud(QWidget):
    locked = Signal()

    def __init__(self, engine):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.engine, self.editing, self.drag = engine, False, None
        self.setMinimumSize(160, 40)
        self.setMaximumSize(900, 200)
        self.resize(378, 62)
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(screen.right()-self.width()-28, screen.top()+28)
        self.previous = None

    def edit(self, enabled):
        if self.editing == enabled:
            return
        self.editing, self.drag = enabled, None
        geom = self.geometry()
        visible = self.isVisible()
        self.setWindowFlag(Qt.WindowTransparentForInput, not enabled)
        self.setGeometry(geom)
        self.setCursor(Qt.SizeAllCursor if enabled else Qt.ArrowCursor)
        if visible:
            self.show()
        self.update()

    def refresh(self):
        state = (self.engine.enabled, self.engine.blocked, tuple((c.button, c.cps, bool(c.run))
                                            for c in self.engine.channels))
        if self.previous != state:
            self.previous = state
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        w, h = self.width(), self.height()
        r = QRectF(1.5, 1.5, w-3, h-3)
        rad = min(29, h*.44)
        g = linear(r, [(0, '#e24a658b'), (.18, '#da1a385e'), (.64, '#d913263e'),
                       (1, '#dd28485f')], True)
        box(p, r, rad, g, linear(r, [(0, '#feffffff'), (.37, '#81b2deff'),
            (.8, '#55c5fff5'), (1, '#deffffff')], True), 1.3)
        box(p, r.adjusted(1.7, 1.7, -1.7, -1.7), rad-1.5,
            linear(r, [(0, '#42ffffff'), (.17, '#07ffffff'), (.55, '#00ffffff'),
                       (.96, '#1589e3ff'), (1, '#58cefffe')]))
        active = any(ch.run for ch in self.engine.channels)
        dot = '#6af5ad' if self.engine.enabled else '#ced8ea'
        short = w < 294
        compact = 230 <= w < 294
        scale = min(w/(246 if compact else 191 if short else 372),
                    h/(40 if compact else 35 if short else 51))
        mid = h*.5
        left = (28 if short else 78)*scale
        d = (15 if short else 17)*scale
        halo(p, d, mid, scale*13, dot, 116 if self.engine.enabled else 46)
        box(p, QRectF(d-4*scale, mid-4*scale, 8*scale, 8*scale), 4*scale, QColor(dot))
        if not short:
            p.setFont(font(max(10, round(12*scale)), 600))
            p.setPen(QColor('white'))
            message = '编辑中' if self.editing else ('运行中' if active else
                      ('暂停' if self.engine.blocked else '待命') if self.engine.enabled else '未启用')
            p.drawText(QRectF(23*scale, 0, left-25*scale, h), CENTER, message)
        unit = (w-left-6*scale)/2
        for i, ch in enumerate(self.engine.channels):
            x = left + unit*i
            p.setPen(QPen(color('white', 65), 1))
            p.drawLine(QPointF(x, mid-10*scale), QPointF(x, mid+10*scale))
            p.save()
            p.translate(x+unit/2, mid)
            accent = ('#90c5ff', '#66ecda')[i]
            if compact:
                icon(p, ch.button, -39*scale, 0, 17*scale, accent)
                p.translate(10*scale, 0)
            elif not short:
                icon(p, ch.button, -53*scale, 0, 18*scale, accent)
            p.setPen(QColor(accent))
            p.setFont(font(max(10, round(13*scale)), 600))
            p.drawText(QRectF((-40 if not short else -36)*scale, -mid, 30*scale, h),
                       CENTER, NAMES[BUTTONS.index(ch.button)])
            p.setPen(QColor('white'))
            cps = ch.cps
            value = f'{cps:.1f}' if cps is not None else '– –'
            p.setFont(font(max(11, round((15 if short or len(value)>4 else 18)*scale)), 600, True))
            p.drawText(QRectF(-8*scale, -mid, 46*scale, h), CENTER, value)
            if not short:
                p.setFont(font(max(9, round(10*scale)), 600, True))
                p.setPen(QColor('#d6e5f4'))
                p.drawText(QRectF(39*scale, -mid, 26*scale, h), CENTER, 'CPS')
            p.restore()
        if self.editing:
            box(p, r, rad, Qt.NoBrush, QColor('#79eafa'), 2)
            for x in (12, w-12):
                box(p, QRectF(x-5, h-17, 10, 10), 5, QColor('white'), QColor('#30c6ed'), 2)
        p.end()

    def _edge(self, pos):
        if pos.y() >= self.height()-25:
            if pos.x() <= 25:
                return -1
            if pos.x() >= self.width()-25:
                return 1
        return 0

    def mousePressEvent(self, e):
        if self.editing and e.button() == Qt.LeftButton:
            self.drag = (self._edge(e.position()), e.globalPosition().toPoint(), self.geometry())

    def mouseMoveEvent(self, e):
        if not self.editing:
            return
        if not self.drag:
            self.setCursor({0: Qt.SizeAllCursor, -1: Qt.SizeBDiagCursor,
                            1: Qt.SizeFDiagCursor}[self._edge(e.position())])
            return
        side, start, geom = self.drag
        d = e.globalPosition().toPoint()-start
        if side:
            w = max(160, min(900, geom.width()+d.x()*side))
            self.setGeometry(geom.x()+(geom.width()-w if side < 0 else 0),
                             geom.y(), w, max(40, min(200, geom.height()+d.y())))
        else:
            self.move(geom.topLeft()+d)

    def mouseDoubleClickEvent(self, e):
        if self.editing:
            self.locked.emit()

    def mouseReleaseEvent(self, e):
        self.drag = None
