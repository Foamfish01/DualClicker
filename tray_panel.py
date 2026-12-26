"""Compact native popup aligned to the tray on its own monitor."""
from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QCursor, QPixmap
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

import glass
from glass import (ACCENTS, BLUE, INK, MUTED, RED, TEXT, TEAL, Button, animation,
                   backdrop, box, color, font, icon, label, logo, painter, row, tool)
from panels import Badge, Segments
from shadows import WindowShadow
from profiles import activate_profile


class HotkeyControls(QWidget):
    """Keep the switch centred even when a running task ends under the pointer."""
    def __init__(self, owner, *, compact=False):
        super().__init__()
        height, width, gap = (42, 86, 7) if compact else (52, 98, 10)
        self.setFixedHeight(height)
        self.setMaximumWidth(340 + 2*(width+gap))
        self.toggle = Button(style='main', height=height)
        self.toggle.setMinimumWidth(130)
        self.toggle.clicked.connect(owner.primary_action)
        self.stop = Button('停止本次', style='stop', height=36 if compact else 40,
                           tip='停止两路任务，保留热键  Esc')
        self.stop.setFixedWidth(width)
        self.stop.setAccessibleName('停止本次')
        self.stop.setAccessibleDescription(self.stop.toolTip())
        self.stop.clicked.connect(owner.stop_all)
        # Moving over the app can itself stop output. A click aimed at the
        # disappearing stop button must never land on the hotkey switch.
        policy = self.stop.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.stop.setSizePolicy(policy)
        self.stop.hide()
        self.stop.setEnabled(False)
        layout = row(0)
        layout.addSpacing(width+gap)
        layout.addWidget(self.toggle, 1)
        layout.addSpacing(gap)
        layout.addWidget(self.stop)
        self.setLayout(layout)

    def sizeHint(self):
        return QSize(self.maximumWidth(), self.height())

    def sync(self, state, running):
        self.toggle.set_hotkey_state(state)
        self.stop.setEnabled(running)
        self.stop.setVisible(running)


class Lane(QWidget):
    def __init__(self, owner, index):
        super().__init__()
        self.owner, self.index = owner, index
        self.setFixedHeight(42)
        self.last = None

    def refresh(self):
        e = self.owner.engine
        ch = e.channels[self.index]
        with e.lock:
            trigger = (ch.trigger or {}).get('label', '未绑定')
            if e.link_mode == 'alternate' and self.index:
                trigger = '交替'
            total = f'{ch.count:,} 次'
            if ch.delaying:
                total = '倒计时'
            elif ch.resting:
                total = '休息中'
            elif ch.run and ch.cps:
                total = f'{ch.cps:.1f} CPS'
            elif '到限' in ch.stop_reason or '完成' in ch.stop_reason:
                total = ch.stop_reason
            state = (ch.button, trigger, total, bool(ch.run))
        if self.last != state:
            self.last = state
            self.setAccessibleName(f'通道{self.index+1}，{trigger}，{total}')
            self.update()

    def paintEvent(self, event):
        if not self.last:
            return
        button, trigger, total, running = self.last
        p = painter(self)
        ink = ACCENTS[self.index]
        icon(p, button, 13, 21, 20, ink)
        p.setFont(font(14, 600))
        p.setPen(color(INK))
        p.drawText(QRectF(33, 0, 65, 42), glass.LEFT, ('通道一', '通道二')[self.index])
        p.setFont(font(14, 500))
        p.setPen(color(MUTED))
        p.drawText(QRectF(108, 0, 76, 42), glass.LEFT,
                   p.fontMetrics().elidedText(trigger, Qt.ElideRight, 74))
        p.setPen(color(ink if running else TEXT))
        p.drawText(QRectF(171, 0, self.width()-176, 42), Qt.AlignRight | Qt.AlignVCenter, total)
        p.end()


class TrayPanel(QWidget):
    def __init__(self, owner):
        super().__init__(owner, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.owner = owner
        self.engine = owner.engine
        self.setObjectName('quickPanel')
        self.bg = self.bg_key = None
        self.setWindowTitle('DualClicker')
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedWidth(364)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(21, 17, 21, 15)
        layout.setSpacing(9)
        head = row(5)
        mark = label('')
        pix = logo(84)
        pix.setDevicePixelRatio(3)
        mark.setPixmap(pix)
        head.addWidget(mark)
        head.addWidget(label('DualClicker', 17, 600, INK, True))
        head.addStretch()
        self.badge = Badge()
        self.badge.setFixedWidth(74)
        head.addWidget(self.badge)
        head.addWidget(tool('expand', '打开主窗口', lambda: self.route(owner.expand, False)))
        head.addWidget(tool('settings', '设置', lambda: self.route(owner.open_settings)))
        layout.addLayout(head)
        self.lanes = [Lane(owner, i) for i in (0, 1)]
        for lane in self.lanes:
            layout.addWidget(lane)
        self.run_controls = HotkeyControls(owner, compact=True)
        self.toggle, self.stop = self.run_controls.toggle, self.run_controls.stop
        layout.addWidget(self.run_controls, 0, Qt.AlignHCenter)
        self.quick = row(5)
        layout.addLayout(self.quick)
        self.picks = []
        for _ in range(2):
            b = Button(style='bind', height=36)
            b.clicked.connect(lambda checked=False, item=b: self.choose(item.profile))
            self.quick.addWidget(b, 1)
            self.picks.append(b)
        self.themes = Segments(BLUE, ('浅色', '深色', '跟随系统'), 39)
        self.themes.selected.connect(lambda i: self.theme(('light', 'dark', 'system')[i]))
        self.modes = {k: self.themes.group.button(i) for i, k in enumerate(('light', 'dark', 'system'))}
        layout.addWidget(self.themes)
        foot = row(3)
        for title, symbol, fn, length in [('迷你窗', 'monitor', owner.show_mini, 10),
                                          ('找回悬浮窗', 'move', owner.recover_hud, 13),
                                          ('退出', 'exit', owner.quit_app, 8)]:
            b = Button(title, symbol, style='flat', height=36, accent=RED if title == '退出' else BLUE)
            b.clicked.connect(lambda checked=False, action=fn: self.route(action, False))
            foot.addWidget(b, length)
        layout.addLayout(foot)
        self.entry = animation(self, self._enter, 178)
        self.entry.setStartValue(0.)
        self.entry.setEndValue(1.)
        self.shadow = WindowShadow(self, 'tray')

    def route(self, fn, show=True):
        self.hide()
        if show:
            self.owner.show_window()
        QTimer.singleShot(0, fn)

    def choose(self, profile):
        self.hide()
        try:
            activate_profile(self.owner, profile, False)
        except (ValueError, OSError) as exc:
            self.owner.show_window()
            self.owner.notify(str(exc), True)

    def theme(self, name):
        self.owner.set_appearance(theme=name)
        self.sync_theme(True)

    def sync_theme(self, animate=False):
        self.themes.select(tuple(self.modes).index(self.owner.options.get('theme', 'system')), animate)

    def refresh(self):
        e = self.engine
        self.run_controls.sync(e.enabled if self.owner.has_trigger() else None,
                               any(ch.run for ch in e.channels))
        self.toggle.setEnabled(not e.blocked)
        if not self.isVisible():
            return
        self.badge.put(*self.owner.status.state)
        for lane in self.lanes:
            lane.refresh()

    def show_at(self, pos=None):
        if self.owner.dialog:
            self.owner.show_window()
            return
        if self.isVisible():
            self.hide()
            return
        self.owner.reload_profiles()
        preferred = self.owner.recommendation()
        picks = sorted((p for p in self.owner.configs if p.get('favorite') or p == preferred),
                       key=lambda p: (p == preferred, p.get('last_used', 0)), reverse=True)
        for i, b in enumerate(self.picks):
            b.setVisible(i < len(picks))
            if i < len(picks):
                b.profile = choice = picks[i]
                b.symbol = 'folder' if choice == preferred else 'pin'
                b.setText(('推荐 · ' if choice == preferred else '')+choice['name'])
                b.setToolTip('载入并停用两路 · '+choice['name'])
        self.sync_theme()
        self.adjustSize()
        pos = pos or QCursor.pos()
        screen = QApplication.screenAt(pos) or self.owner.screen()
        bounds = screen.availableGeometry().adjusted(9, 9, -9, -9)
        above = pos.y() > bounds.center().y()
        x = min(pos.x()-self.width()//2, bounds.right()-self.width()+1)
        y = pos.y()-self.height()-10 if above else pos.y()+10
        self.origin = QPoint(max(bounds.left(), x), max(bounds.top(), min(y, bounds.bottom()-self.height()+1)))
        self.direction = 1 if above else -1
        self.move(self.origin)
        self.show()
        self.refresh()
        self.raise_()
        self.activateWindow()
        if self.entry.duration() and QApplication.platformName() != 'offscreen':
            self._enter(0.)
            self.entry.start()

    def _enter(self, t):
        if self.isVisible() and hasattr(self, 'origin'):
            self.move(self.origin + QPoint(0, round(9*(1-t)*self.direction)))
            self.setWindowOpacity(.78+.22*t)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(e)

    def event(self, e):
        if e.type() == QEvent.WindowDeactivate and self.isVisible():
            self.hide()
        return super().event(e)

    def hideEvent(self, e):
        self.entry.stop()
        self.setWindowOpacity(1.)
        super().hideEvent(e)

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        scale = self.devicePixelRatioF()
        key = self.size(), scale, glass.DARK, glass.SOLID, glass.QUALITY
        if self.bg_key != key:
            self.bg_key = key
            self.bg = QPixmap(self.size()*scale)
            self.bg.setDevicePixelRatio(scale)
            self.bg.fill(Qt.transparent)
            surface = painter(self.bg)
            backdrop(surface, r)
            surface.end()
        p.drawPixmap(0, 0, self.bg)
        a, b = self.lanes
        box(p, QRectF(29, a.y()+a.height()+4, self.width()-58, 1), .5, color(MUTED, 42))
        p.end()
