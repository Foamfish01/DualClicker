"""Channel editors and custom status views."""
import math
import time
import glass

from PySide6.QtCore import QTimer, QRectF, Qt, Signal
from PySide6.QtGui import QPainterPath
from PySide6.QtWidgets import QButtonGroup, QMenu, QVBoxLayout, QWidget
from glass import (ACCENTS, BRIGHTS, BUTTONS, CENTER, INK, LEFT, MUTED,
                   NAMES, Button, Panel, Range, Stepper,
                   box, color, font, icon, label, linear, painter, row)
from hud import Hud


class Segments(QWidget):
    selected = Signal(int)

    def __init__(self, accent, names=NAMES, height=42):
        super().__init__()
        self.setFixedHeight(height)
        layout = row(0)
        self.setLayout(layout)
        layout.setContentsMargins(3, 3, 3, 3)
        self.accent = accent
        self.segment_count = len(names)
        self._edges = (0., 0.)
        self._speed = (0., 0.)
        self._target = 0.
        self._initial = ((0., 0., 30.), (0., 0., 36.))
        self.animation_clock = QTimer(self)
        self.animation_clock.setTimerType(Qt.PreciseTimer)
        self.animation_clock.timeout.connect(self.advance)
        self.started = 0.
        self.group = QButtonGroup(self)
        for i, name in enumerate(names):
            b = Button(name, style='segment', height=height-6, accent=accent)
            b.setCheckable(True)
            self.group.addButton(b, i)
            layout.addWidget(b, 1)
        self.group.idClicked.connect(self.selected.emit)

    def advance(self):
        elapsed = time.perf_counter()-self.started
        self._move(elapsed/.26 if glass.motion_enabled() else 1.)

    def _move(self, value):
        # Separate, critically damped edges. A reversal inherits the current
        # outline and velocity, while the hit targets and labels never move.
        if value >= 1.:
            self.animation_clock.stop()
            self._edges = (self._target,)*2
            self._speed = (0., 0.)
        else:
            t = value*.26
            edges, speeds = [], []
            for start, velocity, omega in self._initial:
                delta = start-self._target
                b = velocity+omega*delta
                decay = math.exp(-omega*t)
                edges.append(self._target+(delta+b*t)*decay)
                speeds.append((velocity-b*omega*t)*decay)
            self._edges, self._speed = tuple(edges), tuple(speeds)
        self.update()

    def select(self, i, animate=False):
        self.group.button(i).setChecked(True)
        if self.animation_clock.isActive():
            self.advance()
            self.animation_clock.stop()
        self._target = float(i)
        if animate and glass.motion_enabled() and self.isVisible():
            omega = (30., 36.) if sum(self._edges)/2 < i else (36., 30.)
            self._initial = tuple(zip(self._edges, self._speed, omega))
            self.started = time.perf_counter()
            refresh = max(60, min(144, self.screen().refreshRate()))
            self.animation_clock.start(round(1000/refresh))
        else:
            self._move(1.)

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        w = (self.width()-6)/self.segment_count
        a, b = self._edges
        height = self.height()-8-min(2.2, abs(a-b)*11)
        shape = QRectF(4+w*a, (self.height()-height)*.5, w*(1+b-a)-2, height)
        # Cut the rail out behind the travelling glass instead of adding a
        # second solid fill. The selected pill transmits the card beneath.
        rail = QPainterPath()
        rail.addRoundedRect(r, r.height()*.5, r.height()*.5)
        rail.addRoundedRect(shape, shape.height()*.5, shape.height()*.5)
        p.fillPath(rail, color('#010b1a', 109) if glass.DARK else color('#234576', 30))
        glass.lens(p, self, shape, shape.height()*.5, 'pill', compression=abs(a-b))
        if not glass.SOLID:
            box(p, shape, shape.height()*.5, color('white', 22 if glass.DARK else 29))
        p.end()


class LaneSelector(Segments):
    currentChanged = Signal(int)

    def __init__(self):
        super().__init__(glass.BLUE, ('通道一', '通道二'), 38)
        self.setAccessibleName('编辑通道')
        self.select(0)
        self.selected.connect(self.setCurrentIndex)

    def setCurrentIndex(self, index):
        self.select(index, True)
        self.currentChanged.emit(index)

    def currentIndex(self):
        return self.group.checkedId()


class Badge(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(86, 32)
        self.state = None
        self.put('未绑定', MUTED)

    def put(self, text, ink):
        if (text, ink) != self.state:
            self.state = text, ink
            self.setAccessibleName(text)
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        text, ink = self.state
        p.setFont(font(14, 500))
        x = self.width()-p.fontMetrics().horizontalAdvance(text)-14
        box(p, QRectF(x-14, 12.5, 7, 7), 3.5, color(ink))
        p.setPen(color(ink))
        p.drawText(QRectF(x, 0, self.width()-x, self.height()), LEFT, text)
        p.end()


class MouseIcon(QWidget):
    def __init__(self, ch, index):
        super().__init__()
        self.ch, self.index = ch, index
        self.setFixedSize(24, 32)

    def paintEvent(self, e):
        p = painter(self)
        icon(p, self.ch.button, 12, 16, 24, ACCENTS[self.index])
        p.end()


class Counter(QWidget):
    """Show numbers only once the channel has produced output."""
    def __init__(self, ch, accent):
        super().__init__()
        self.setFixedHeight(32)
        self.ch, self.accent = ch, accent
        self.setToolTip('最近 8 个间隔的速度和本次启动以来的累计次数')

    def paintEvent(self, e):
        p = painter(self)
        with self.parentWidget().engine.lock:
            count, rate, running = self.ch.count, self.ch.cps, bool(self.ch.run)
            engine = self.parentWidget().engine
            task = engine.channels[0].task if engine.link_mode == 'alternate' else self.ch.task
            progress = engine.shared_count if engine.link_mode == 'alternate' else self.ch.run_count
            reason = self.ch.stop_reason
            summary = ''
            if running and self.ch.delaying:
                summary = f'{max(0, self.ch.started_at-time.perf_counter()):.1f} s 后开始'
            elif running and self.ch.resting:
                summary = '休息中'
            elif running and task.get('max_clicks'):
                summary = f"{progress}/{task['max_clicks']}"
            elif running and task.get('max_ms'):
                seconds = task['max_ms']/1000 - (time.perf_counter() - self.ch.started_at)
                summary = f'剩余 {max(0, seconds):.1f} s'
            elif running and engine.shared_limit:
                summary = f'{engine.shared_count}/{engine.shared_limit}'
            elif not running and reason and ('到限' in reason or '完成' in reason):
                summary = reason
        if count or running or summary:
            right = Qt.AlignVCenter | Qt.AlignRight
            p.setPen(color(MUTED))
            p.setFont(font(14, 500))
            total = summary or f'{count:,} 次'
            width = p.fontMetrics().horizontalAdvance(total)+2
            available = self.width()
            if running:
                p.setFont(font(16, 600, True))
                value = '' if self.ch.delaying or self.ch.resting else ('— CPS' if rate is None else f'{rate:.1f} CPS')
                vwidth = p.fontMetrics().horizontalAdvance(value)+3
                show_total = width+vwidth+16 <= available
                p.setPen(color(self.accent))
                if show_total or not summary:
                    p.drawText(QRectF(0, 0, available-(width+14 if show_total else 0), 32), right, value)
                if not show_total and not summary:
                    p.end()
                    return
            p.setPen(color(MUTED))
            p.setFont(font(14, 500))
            p.drawText(QRectF(self.rect()), right, total)
        p.end()


class _RateEditor(Stepper):
    """Keep focus visible without outlining every value at rest."""
    def paintEvent(self, event):
        if self.spin.hasFocus() or glass.SOLID or glass.QUALITY == 'flat':
            super().paintEvent(event)


class ChannelPanel(Panel):
    capture = Signal(int)
    command = Signal(int, str)
    editing_menu = Signal(bool)
    changed = Signal()
    notice = Signal(str)

    def __init__(self, engine, i):
        super().__init__()
        self.i, self.engine, self.ch = i, engine, engine.channels[i]
        self.accent = ACCENTS[i]
        self.last = None
        self._displayed_rates = None
        self._range = None
        stack = QVBoxLayout(self)
        stack.setContentsMargins(21, 14, 21, 14)
        stack.setSpacing(0)
        header = row(7)
        self.mouse = MouseIcon(self.ch, i)
        header.addWidget(self.mouse)
        name = ('通道一', '通道二')[i]
        self.title = label(name, 19, 700, INK)
        header.addWidget(self.title)
        self.counter = Counter(self.ch, self.accent)
        header.addWidget(self.counter, 1)
        stack.addLayout(header)
        stack.addSpacing(4)
        stack.addStretch(3)
        speeds = row(5)
        speeds.addWidget(label('速度 CPS', 14, 500, MUTED))
        speeds.addStretch()
        self.mode = Button(style='mode', accent=self.accent, height=30, tip='选择节奏')
        self.mode.setFont(font(14, 500))
        self.mode.setFixedWidth(91)
        self.mode.clicked.connect(self.choose_mode)
        speeds.addWidget(self.mode)
        stack.addLayout(speeds)
        steps = row(5)
        self.low = _RateEditor(self.accent, name+'最低速度')
        self.high = _RateEditor(self.accent, name+'最高速度')
        self.divider = QWidget()
        self.divider.setFixedSize(1, 18)
        self.divider.setStyleSheet('background: rgba(117,142,175,95)')
        steps.addWidget(self.low, 1)
        steps.addWidget(self.divider)
        steps.addWidget(self.high, 1)
        stack.addLayout(steps)
        self.low.edited.connect(self._edit_low)
        self.high.edited.connect(lambda b: self.set_rates(min(b, self.ch.rates[0]), b))
        self.slider = Range(BRIGHTS[i])
        self.slider.setAccessibleName(name+'速度范围')
        self.slider.edited.connect(self.set_rates)
        stack.addWidget(self.slider)
        stack.addSpacing(6)
        stack.addStretch(4)
        self.segments = Segments(self.accent)
        self.segments.setAccessibleName(name+'点击键')
        self.segments.selected.connect(self.select_button)
        stack.addWidget(self.segments)
        stack.addSpacing(7)
        stack.addStretch(2)
        self.bind = Button(style='bind', accent=self.accent, height=40, tip=name+'触发键')
        self.bind.clicked.connect(lambda: self.capture.emit(self.i))
        line = row(12)
        self.binding_label = label('触发键', 14, 500)
        line.addWidget(self.binding_label, 1)
        line.addWidget(self.bind, 2)
        stack.addLayout(line)
        self.reload()

    def _edit_low(self, value):
        low, high = self.ch.rates
        self.set_rates(value, value if low == high else max(value, high))

    def set_rates(self, a, b):
        if a == b and self.ch.rates[0] != self.ch.rates[1]:
            self._range = self.ch.rates
        changed = self.ch.rates != (a, b)
        self.ch.rates = a, b
        self._show_rates()
        if changed:
            self.changed.emit()

    def _show_rates(self):
        # Alternate playback borrows the first lane's timing without changing
        # the second lane's stored range or its last non-fixed setting.
        follow = self.i == 1 and self.engine.link_mode == 'alternate'
        a, b = self.engine.channels[0].rates if follow else self.ch.rates
        shown = a, b, self.ch.mode, follow
        if shown == self._displayed_rates:
            return
        self._displayed_rates = shown
        fixed = a == b
        if fixed != self.high.isHidden():
            # Hiding a focused upper editor would tab into the slider and
            # leave keyboard playback suspended after committing with Enter.
            if fixed and (focus := self.high.focusWidget()) and focus.hasFocus():
                focus.clearFocus()
            self.divider.setVisible(not fixed)
            self.high.setVisible(not fixed)
            name = ('通道一', '通道二')[self.i] + ('固定速度' if fixed else '最低速度')
            self.low.spin.setAccessibleName(name)
            for button in self.low.findChildren(Button):
                text = ('降低' if button.symbol == 'minus' else '提高') + name
                button.setToolTip(text)
                button.setAccessibleName(text)
        for spin, val in [(self.low.spin, a), (self.high.spin, b)]:
            spin.blockSignals(True)
            spin.setValue(val)
            spin.blockSignals(False)
        self.slider.values = a, b
        self.mode.setText('交替点击' if follow else '固定速度' if fixed else
                          ('平滑随机' if self.ch.mode == 'smooth' else '均匀随机'))

    def choose_mode(self):
        menu = QMenu(self)
        fixed = self.ch.rates[0] == self.ch.rates[1]
        for key, text in [('smooth', '平滑随机'), ('uniform', '均匀随机'), ('fixed', '固定速度')]:
            item = menu.addAction(text)
            item.setCheckable(True)
            item.setEnabled(not (self.i and self.engine.link_mode == 'alternate'))
            item.setChecked(key == ('fixed' if fixed else self.ch.mode))
            item.setData(key)
        menu.addSeparator()
        for command, title in [('task', '任务设置…'), ('copy', '复制另一通道节奏'),
                               ('swap', '交换两路参数'), ('reset', '清零本路累计')]:
            menu.addAction(title).setData(command)
        self.editing_menu.emit(True)
        try:
            result = menu.exec(self.mode.mapToGlobal(self.mode.rect().bottomLeft()))
            if result:
                key = result.data()
                if key in ('fixed', 'uniform', 'smooth'):
                    self.set_mode(key)
                else:
                    self.command.emit(self.i, key)
        finally:
            self.editing_menu.emit(False)
        menu.deleteLater()

    def set_mode(self, key):
        a, b = self.ch.rates
        if key == 'fixed':
            if a != b:
                self._range = a, b
                mid = round((a+b)/2, 2)
                self.set_rates(mid, mid)
            return
        self.ch.mode = key
        if a == b:
            a, b = self._range or (max(1, a-2), min(100, b+2))
        self.set_rates(a, b)
        self.changed.emit()

    def select_button(self, index):
        with self.engine.lock:
            first = self.engine.channels[0].trigger
            if ((self.ch.trigger and self.ch.trigger.get('button') == BUTTONS[index]) or
                    (self.engine.link_mode == 'alternate' and first and first.get('button') == BUTTONS[index])):
                self.segments.select(BUTTONS.index(self.ch.button))
                self.notice.emit('触发键和本通道的点击键不能相同')
                return
            self.ch.button = BUTTONS[index]
        self.changed.emit()
        self.segments.select(index, True)
        self.mouse.update()

    def reload(self):
        self.last = None
        self._range = None
        self.mouse.update()
        self.segments.select(BUTTONS.index(self.ch.button))
        self.set_rates(*self.ch.rates)
        self.refresh()

    def refresh(self):
        c = self.ch
        follow = self.engine.link_mode == 'alternate' and self.i == 1
        inherited = self.engine.channels[0].rates if follow else None
        state = (self.engine.enabled, c.trigger, bool(c.run), c.count, c.cps, follow, inherited,
                 c.resting, c.stop_reason, c.run_count, self.engine.shared_count, c.delaying,
                 c.task.get('trigger_mode'),
                 int(time.perf_counter()*10) if c.run and (c.task.get('max_ms') or follow or c.delaying) else 0)
        if self.last == state:
            return
        self.last = state
        action = '按键切换' if c.task.get('trigger_mode') == 'toggle' else '按住触发'
        self.binding_label.setText(action if c.trigger and not follow else '触发键')
        self.bind.symbol = ('mouse' if c.trigger['kind'] == 'mouse' else 'key') if c.trigger else ''
        title = c.trigger['label'] if c.trigger else '点击绑定'
        if follow:
            self.bind.symbol, title = '', '跟随通道一'
        self._show_rates()
        for control in (self.bind, self.low, self.high, self.slider):
            control.setEnabled(not follow)
        if self.bind.text() != title:
            self.bind.setText(title)
        self.counter.update()
