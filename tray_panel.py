"""Compact native popup aligned to the tray on its own monitor."""
from time import perf_counter

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QActionGroup, QCursor, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QVBoxLayout, QWidget

import glass
from glass import (ACCENTS, INK, MUTED, Button, animation,
                   backdrop, box, color, font, icon, label, logo, painter, row, tool)
from panels import Badge
from appearance import THEMES
from shadows import WindowShadow
from profiles import activate_profile


class HotkeyControls(QWidget):
    """Keep the switch centred even when a running task ends under the pointer."""
    def __init__(self, owner, *, compact=False):
        super().__init__()
        height = 42 if compact else 52
        self.setFixedHeight(height)
        self.setMaximumWidth(526 if compact else 272)
        self.toggle = Button(style='main', height=height)
        self.toggle.setMinimumWidth(130)
        self.toggle.clicked.connect(owner.primary_action)
        self.stop = Button('停止本次', style='stop', height=36,
                           tip='停止两路任务，保留热键  Esc')
        self.stop.setFixedWidth(86)
        self.stop.setAccessibleName('停止本次')
        self.stop.setAccessibleDescription(self.stop.toolTip())
        self.stop.clicked.connect(owner.stop_all)
        self.stop.hide()
        self.stop.setEnabled(False)
        layout = row(0)
        if compact:
            # Keep the centre stable even when window protection stops a task
            # just before the pointer reaches the stop button.
            policy = self.stop.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            self.stop.setSizePolicy(policy)
            layout.addSpacing(93)
        layout.addWidget(self.toggle, 1)
        if compact:
            layout.addSpacing(7)
            layout.addWidget(self.stop)
        # In the editor, Stop belongs next to the live status in the title bar.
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
        self.setFixedHeight(38)
        self.last = None

    def refresh(self):
        e = self.owner.engine
        ch = e.channels[self.index]
        with e.lock:
            trigger = (ch.trigger or {}).get('label', '未绑定')
            if e.link_mode == 'alternate' and self.index:
                trigger = '交替'
            total = f'{ch.count:,} 次' if ch.count else ''
            if ch.delaying:
                total = f'{max(0., ch.started_at-perf_counter()):.1f} s 后开始'
            elif ch.resting:
                total = '休息中'
            elif ch.run:
                total = f'{ch.cps:.1f} CPS' if ch.cps else '点击中'
            elif '到限' in ch.stop_reason or '完成' in ch.stop_reason:
                total = ch.stop_reason
            state = (ch.button, trigger, total, bool(ch.run))
        if self.last != state:
            self.last = state
            self.setAccessibleName('，'.join(filter(None, (f'通道{self.index+1}', trigger, total))))
            self.update()

    def paintEvent(self, event):
        if not self.last:
            return
        button, trigger, total, running = self.last
        p = painter(self)
        ink = ACCENTS[self.index]
        icon(p, button, 13, self.height()/2, 20, ink)
        p.setFont(font(14, 600))
        p.setPen(color(INK))
        p.drawText(QRectF(32, 0, 62, self.height()), glass.LEFT, ('通道一', '通道二')[self.index])
        # Keep the trigger on the same trailing edge as counters come and go.
        right = Qt.AlignRight | Qt.AlignVCenter
        p.setFont(font(14, 400 if trigger == '未绑定' else 600))
        p.setPen(color(MUTED if trigger == '未绑定' else INK))
        key = p.fontMetrics().elidedText(trigger, Qt.ElideRight, 112)
        key_width = p.fontMetrics().horizontalAdvance(key) + 4
        x = self.width()-key_width-6
        p.drawText(QRectF(x, 0, key_width, self.height()), right, key)
        if total:
            p.setFont(font(14, 500))
            p.setPen(color(ink if running else MUTED))
            rect = QRectF(93, 0, x-113, self.height())
            p.drawText(rect, right, p.fontMetrics().elidedText(total, Qt.ElideRight, int(rect.width())))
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
        layout.setContentsMargins(19, 14, 19, 16)
        layout.setSpacing(7)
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
        self.badge.hide()
        head.addWidget(self.badge)
        head.addWidget(tool('expand', '打开主窗口', lambda: self.route(owner.expand, False)))
        self.more = tool('more', '更多操作', self.open_menu)
        head.addWidget(self.more)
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
        self.menu = QMenu(self)
        self.menu.addAction('迷你窗', lambda: self.route(owner.show_mini, False))
        self.menu.addAction('找回悬浮窗', lambda: self.route(owner.recover_hud, False))
        self.menu.addSeparator()
        themes = self.menu.addMenu('主题')
        group = QActionGroup(themes)
        self.modes = {}
        for key, title in THEMES.items():
            action = themes.addAction(title)
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(lambda checked, name=key: self.theme(name))
            self.modes[key] = action
        self.menu.addAction('设置', lambda: self.route(owner.open_settings))
        self.menu.addSeparator()
        self.menu.addAction('退出', lambda: self.route(owner.quit_app, False))
        self.menu.aboutToShow.connect(lambda: owner.set_menu(True))
        self.menu.aboutToHide.connect(lambda: owner.set_menu(False))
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

    def open_menu(self):
        self.sync_theme()
        anchor = QPoint(self.more.width()-self.menu.sizeHint().width(), self.more.height())
        self.menu.popup(self.more.mapToGlobal(anchor))

    def theme(self, name):
        self.owner.set_appearance(theme=name)
        self.sync_theme()

    def sync_theme(self):
        self.modes[self.owner.options.get('theme', 'system')].setChecked(True)

    def refresh(self):
        e = self.engine
        self.run_controls.sync(e.enabled if self.owner.has_trigger() else None,
                               any(ch.run for ch in e.channels))
        self.toggle.setEnabled(not e.blocked)
        if not self.isVisible():
            return
        self.badge.put(*self.owner.status.state)
        self.badge.setVisible(self.badge.state[0] not in ('已关闭', '未绑定', '待命'))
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
        if e.type() == QEvent.WindowDeactivate and self.isVisible() and not self.menu.isVisible():
            self.hide()
        return super().event(e)

    def hideEvent(self, e):
        self.menu.hide()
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
        mid = (a.y()+a.height()+b.y())/2
        box(p, QRectF(24, mid, self.width()-48, 1), .5, color(MUTED, 35))
        p.end()
