# -*- coding: utf-8 -*-
"""DualClicker · 双通道连点器 by Foamfish01"""
import os
import sys
from time import monotonic

import appearance
import glass
import targets

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QDoubleSpinBox, QLineEdit,
                               QMenu, QScrollArea, QSizePolicy,
                               QSystemTrayIcon, QVBoxLayout, QWidget)
from click_engine import Engine
from glass import (BLUE, CENTER, INK, MUTED, RED, TEAL, TEXT, Button, Range, backdrop,
                   font, label, logo, painter, row, tool)
from panels import Badge, ChannelPanel, Hud, LaneSelector
from preview import Preview
from profiles import Profiles
from sheets import Sheet
from shadows import WindowShadow
from tray_panel import HotkeyControls, TrayPanel
from window_frame import WindowFrame
from settings import (atomic_save, config_dir, engine_data, load_engine, load_profiles,
                      load_session, read_json, save_session)


def geometry_data(w):
    geom = w.normalGeometry() if w.isMaximized() else w.geometry()
    return dict(x=geom.x(), y=geom.y(), w=geom.width(), h=geom.height(), units='dip')


def restore(w, data):
    if not isinstance(data, dict) or not data:
        return
    try:
        x, y = int(data['x']), int(data['y'])
        width, height = int(data['w']), int(data['h'])
        screens = QApplication.screens()
        screen = QApplication.primaryScreen()
        for candidate in screens:
            r = candidate.geometry()
            factor = 1 if data.get('units') == 'dip' else candidate.devicePixelRatio()
            if (r.x() <= x < r.x()+r.width()*factor and
                    r.y() <= y < r.y()+r.height()*factor):
                screen = candidate
                break
        bounds = screen.availableGeometry()
        if data.get('units') != 'dip':
            scale = screen.devicePixelRatio()
            origin = screen.geometry().topLeft()
            x = origin.x()+round((x-origin.x())/scale)
            y = origin.y()+round((y-origin.y())/scale)
            width, height = round(width/scale), round(height/scale)
            if not isinstance(w, Hud):
                width, height = max(width, 744), max(height, 608)
        width = max(w.minimumWidth(), min(width, w.maximumWidth(), bounds.width()))
        height = max(w.minimumHeight(), min(height, w.maximumHeight(), bounds.height()))
        x = max(bounds.x(), min(bounds.right()+1-width, x))
        y = max(bounds.y(), min(bounds.bottom()+1-height, y))
        w.setGeometry(x, y, width, height)
    except (TypeError, KeyError, ValueError, OverflowError):
        pass


class PreviewSheet(Sheet):
    def __init__(self, owner):
        super().__init__(owner, '节奏预演')
        engine = owner.engine
        self.timeline = Preview(engine.channels, engine.link_mode, engine.shared_limit)
        self.stack.addWidget(self.timeline)
        bar = row(8)
        self.comparison = glass.Choice()
        self.comparison.setAccessibleName('对照节奏')
        for key, name in [('current', '当前节奏'), ('fixed', '固定对照'), ('smooth', '平滑对照')]:
            self.comparison.addItem(name, key)
        self.comparison.currentIndexChanged.connect(lambda: self.start(False))
        bar.addWidget(self.comparison, 1)
        replay = Button('重播', height=40)
        replay.clicked.connect(lambda: self.start(False))
        bar.addWidget(replay, 1)
        self.action = Button('停止预演', 'stop', 'main', 42)
        self.action.clicked.connect(self.play_pause)
        self.timeline.finished.connect(self.completed)
        bar.addWidget(self.action, 2)
        self.stack.addLayout(bar)
        self.finished.connect(self.timeline.stop)

    def start(self, resample=True):
        self.timeline.stop()
        self.action.symbol = 'stop'
        self.action.setText('停止预演')
        self.timeline.start(resample, self.comparison.currentData())

    def play_pause(self):
        if self.timeline.running:
            self.timeline.stop()
        else:
            self.start()

    def completed(self):
        self.action.symbol = 'play'
        self.action.setText('重新采样')


class ClickerApp(QWidget):
    def __init__(self, home=None, test=False):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle('DualClicker')
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        icon = QIcon()
        for size in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256):
            icon.addPixmap(logo(size))
        self.setWindowIcon(icon)
        self.test, self.home = test, home if home is not None else config_dir()
        self.hooks = self.tray = self.dialog = None
        self.is_quitting = False
        self.bg = None
        self.can_save = True
        self.bg_key = None
        self.options = {}
        self.options_error = ''
        try:
            self.options = read_json(self.home/'preferences.v2.json', {})
            if (self.options.get('schemaVersion', 2) != 2
                    or self.options.get('theme', 'system') not in tuple(appearance.THEMES)
                    or self.options.get('quality', 'auto') not in tuple(appearance.QUALITY)
                    or not all(isinstance(self.options.get(k, ''), str)
                               for k in ('target', 'suggest', 'profile'))
                    or (self.options.get('restrict') and not self.options.get('target'))):
                raise ValueError('本机偏好无法读取，已禁止输出')
        except ValueError as exc:
            self.options = {}
            self.options_error = str(exc)
        appearance.apply(self.options)
        self.mini = self.menu_open = False
        self.point = None
        self._last_editor = None
        self._layout_ready = self.resizing = self.short = False
        self.settle = QTimer(self, singleShot=True)
        self.settle.timeout.connect(self.settle_resize)
        self.normal_bounds = None
        self.profiles_error = self.current_profile = ''
        self.save_result = '本次尚未保存'
        self.recent_target = 0.
        self._snapshot = None
        self._history = []
        self._redo = []
        self._baseline = None
        self._loading = False
        self.monitor = None
        self.reload_profiles()
        if test:
            self.engine = Engine(lambda button: None)
        else:
            from pynput import mouse
            self.controller = mouse.Controller()
            self.engine = Engine(lambda name: self.controller.click(getattr(mouse.Button, name)),
                                 output_allowed=self.can_output)
        self.update_policy()
        self.hud = Hud(self.engine)
        self.hud.locked.connect(self.toggle_edit)
        self._build()
        area = QApplication.primaryScreen().availableGeometry()
        self.full_minimum = (min(area.width(), 396), min(area.height(), 160))
        self.setMinimumSize(*self.full_minimum)
        self.resize(min(area.width(), 748), min(area.height(), 432))
        self.move(area.center()-self.rect().center())
        self.message_timer = QTimer(self, singleShot=True)
        self.message_timer.timeout.connect(self.clear_notice)
        try:
            data = load_session(self.home)
            if data:
                self.apply_config(data)
                restore(self, data.get('window'))
                if data.get('pinned') is False:
                    self.pin.setChecked(False)
                    self.setWindowFlag(Qt.WindowStaysOnTopHint, False)
        except (ValueError, OSError) as exc:
            self.can_save = False
            self.notify(str(exc), True)
        self.hud.apply_preferences(self.options.get('hud'))
        self._baseline = engine_data(self.engine)
        if self.options_error:
            self.notify(self.options_error, True)
        profile = next((p for p in self.configs if p['name'] == self.options.get('profile')), None)
        if profile:
            self.current_profile = profile['name']
            self._snapshot = {k: profile[k] for k in self._baseline}
        self._layout_ready = True
        self.reflow()
        self.frame = WindowFrame(self)
        self.shadow = WindowShadow(self)
        self.hud.shadow = WindowShadow(self.hud, 'hud')
        self.quick = TrayPanel(self)
        self.history_timer = QTimer(self, singleShot=True)
        self.history_timer.timeout.connect(self.checkpoint)
        for keys, action in [('Ctrl+Z', self.undo), ('Ctrl+Shift+Z', self.redo),
                             ('Ctrl+Y', self.redo), ('Ctrl+,', self.open_settings),
                             ('Ctrl+M', self.toggle_mini)]:
            QShortcut(QKeySequence(keys), self, activated=action)
        self.refresh()
        QApplication.instance().focusChanged.connect(self.focus_changed)
        QApplication.styleHints().colorSchemeChanged.connect(self.system_changed)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(40)
        if not test:
            from inputs import Hooks
            self.hooks = Hooks(self.engine)
            self.setup_tray()
            self.install_monitor()
            self.watcher = QTimer(self)
            self.watcher.timeout.connect(self.check_target)
            self.watcher.start(200)

    def _build(self):
        self.stack = QVBoxLayout(self)
        self.stack.setContentsMargins(19, 13, 19, 14)
        self.stack.setSpacing(0)
        head = row(6)
        head.setContentsMargins(6, 0, 0, 0)
        mark = label('')
        mark.setFixedSize(35, 35)
        pix = logo(102)
        pix.setDevicePixelRatio(3)
        mark.setPixmap(pix)
        head.addWidget(mark)
        head.addSpacing(3)
        self.wordmark = label('DualClicker', 20, 600, INK, True)
        head.addWidget(self.wordmark)
        # Reserve only the flexible title-bar space for exceptional feedback.
        self.tip = label('', 14, 500, TEXT)
        self.tip.setAlignment(CENTER)
        self.tip.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        head.addWidget(self.tip, 1)
        self.status = Badge()
        self.run_controls = HotkeyControls(self)
        self.toggle, self.stop = self.run_controls.toggle, self.run_controls.stop
        head.addWidget(self.status)
        head.addWidget(self.stop)
        self.pin = tool('pin', '窗口置顶', self.toggle_pin)
        self.pin.setCheckable(True)
        self.pin.setChecked(True)
        self.settings_button = tool('settings', '设置  Ctrl+,', self.open_settings)
        self.expand_button = tool('expand', '展开主窗口', self.expand)
        self.expand_button.hide()
        head.addWidget(self.expand_button)
        head.addWidget(self.settings_button)
        head.addWidget(self.pin)
        self.min_btn = tool('minus', '最小化到任务栏', lambda: self.frame.minimize())
        head.addWidget(self.min_btn)
        head.addWidget(tool('close', '隐藏到托盘', self.close, accent=RED))
        self.stack.addLayout(head)
        self.body = QScrollArea()
        self.body.setWidgetResizable(True)
        self.body.setFocusPolicy(Qt.NoFocus)
        self.body.setFrameShape(QScrollArea.NoFrame)
        self.body.viewport().setAutoFillBackground(False)
        self.stack.addWidget(self.body, 1)
        content = QWidget()
        self.body.setWidget(content)
        content.setAutoFillBackground(False)
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 11, 0, 10)
        body.setSpacing(0)
        self.lane_tabs = LaneSelector()
        self.lane_tabs.hide()
        self.lane_tabs.currentChanged.connect(self.reflow)
        body.addWidget(self.lane_tabs)
        cards = row(8)
        self.panels = [ChannelPanel(self.engine, i) for i in (0, 1)]
        for panel in self.panels:
            panel.capture.connect(self.capture)
            panel.command.connect(self.channel_action)
            panel.editing_menu.connect(self.set_menu)
            panel.changed.connect(self.schedule_history)
            panel.notice.connect(lambda text: self.notify(text, True))
            cards.addWidget(panel, 1)
        body.addLayout(cards, 1)
        self.narrow = False
        self.compact_body = QWidget()
        self.compact_body.hide()
        compact = QVBoxLayout(self.compact_body)
        compact.setContentsMargins(4, 6, 4, 6)
        compact.setSpacing(5)
        self.compact_lanes = []
        for i, name in enumerate(('通道一', '通道二')):
            line = row(8)
            line.addWidget(label(name, 14, 600, INK))
            pace = Button(style='flat', height=39, accent=glass.ACCENTS[i], tip=name+'任务设置')
            pace.clicked.connect(lambda checked=False, n=i: self.open_settings(channel=n))
            key = Button(style='bind', height=39, accent=glass.ACCENTS[i], tip=name+'触发键')
            key.clicked.connect(lambda checked=False, n=i: self.capture(n))
            line.addWidget(pace, 1)
            line.addWidget(key, 1)
            compact.addLayout(line)
            self.compact_lanes.append((pace, key))
        self.stack.addWidget(self.compact_body, 1)
        self.mini_summary = label('', 14, 500, TEXT)
        self.mini_summary.setAlignment(CENTER)
        self.mini_summary.hide()
        self.stack.addWidget(self.mini_summary)
        self._build_footer()
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.more_menu)

    def _build_footer(self):
        footer = row(0)
        left, right = row(3), row(3)
        self.profiles = Button('方案', 'folder', 'flat', 38, tip='配置方案')
        self.profiles.clicked.connect(self.open_profiles)
        self.preview = Button('预演', 'play', 'flat', 38, tip='预演两路节奏，不发送点击')
        self.preview.clicked.connect(self.open_preview)
        left.addWidget(self.profiles)
        left.addWidget(self.preview)
        left.addStretch()
        right.addStretch()
        self.master = Button('快捷键', 'key', 'flat', 38, tip='设置开关快捷键')
        self.master.clicked.connect(lambda: self.capture(2))
        right.addWidget(self.master)
        self.switch = Button('悬浮窗', 'monitor', 'flat', 38, tip='显示悬浮窗')
        self.switch.setCheckable(True)
        self.switch.clicked.connect(self.toggle_hud)
        self.hud_edit = tool('move', '调整悬浮窗位置和大小', self.toggle_edit, 34)
        right.addWidget(self.hud_edit)
        right.addWidget(self.switch)
        footer.addLayout(left, 1)
        footer.addWidget(self.run_controls)
        footer.addLayout(right, 1)
        self.stack.addLayout(footer)

    def _fit_footer(self):
        # Give the two tool groups equal space so the switch never moves when
        # the HUD editor appears. The mini window only needs the switch.
        width = self.width()
        compact = width < 640
        tiny = width < 514
        shortcut_width = 36 if tiny else 76
        hud_width = 36 if compact else 91
        side = shortcut_width+hud_width+self.hud_edit.width()+6
        main = max(130, min(272, width-38-2*side))
        self.run_controls.setFixedWidth(min(216, width-130) if self.mini else main)
        for button, text, full in ((self.profiles, '方案', 76), (self.preview, '预演', 76),
                                   (self.switch, '悬浮窗', hud_width)):
            button.setVisible(not self.mini)
            button.setFixedWidth(36 if compact else full)
            button.setText('' if compact else text)
        self.master.setVisible(not self.mini)
        self.master.setFixedWidth(shortcut_width)
        self.hud_edit.setVisible(self.hud.isVisible() and (not self.mini or self.hud.editing))
        self._sync_master()

    def _fit_status(self, running):
        live = self.status.state[0] not in ('待命', '未绑定', '已关闭')
        self.status.setVisible(live and (not running or self.width() >= 450))
        self.wordmark.setVisible(self.width() >= (570 if running else 462))

    def _sync_master(self):
        key = self.engine.master
        name = key['label'] if key else '快捷键'
        title = '' if self.width() < 514 else self.master.fontMetrics().elidedText(
            name, Qt.ElideRight, self.master.width()-30)
        hint = '开关快捷键 · '+name if key else '设置开关快捷键'
        if self.master.text() != title or self.master.toolTip() != hint:
            self.master.setText(title)
            self.master.setToolTip(hint)
            self.master.setAccessibleName(hint)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, '_layout_ready', False):
            if self.isVisible() and not self.isMinimized():
                self.resizing = True
                self.settle.start(108)
            self.reflow()

    def settle_resize(self):
        self.resizing = False
        self.update()

    def reflow(self, *_):
        # The thresholds never constrain the native resize loop. Keep both
        # channels alive while reusing the same editors at every window size.
        if not self._layout_ready or self.isMinimized():
            return
        width, height = self.width(), self.height()
        mini = height < (238 if self.mini else 224)
        compact = width < (680 if self.narrow else 662)
        short = not mini and height < (394 if self.short else 378)
        if (mini, short) != (self.mini, self.short):
            if mini:
                self.normal_bounds = self._last_editor
            self.mini, self.short = mini, short
            self.body.setVisible(not mini and not short)
            self.compact_body.setVisible(short)
            self.expand_button.setVisible(mini or short)
            self.mini_summary.setVisible(mini)
            self.pin.setVisible(not (mini or short))
            self.refresh()
        self._fit_footer()
        self._fit_status(not self.stop.isHidden())
        if mini or short:
            return
        if not self.isMaximized() and height >= 424:
            self._last_editor = geometry_data(self)
        if compact != self.narrow:
            self.narrow = compact
            self.lane_tabs.setVisible(compact)
            for panel in self.panels:
                panel.title.setText(('左键', '右键', '中键')[glass.BUTTONS.index(panel.ch.button)]
                                    if compact else ('通道一', '通道二')[panel.i])
        for i, panel in enumerate(self.panels):
            panel.setVisible(not compact or self.lane_tabs.currentIndex() == i)

    def install_monitor(self):
        if self.monitor:
            self.monitor.close()
        change = self.foreground_changed if self.target or self.point or self.options.get('suggest') else None
        self.monitor = targets.SafetyMonitor(self.safety_stop, change, self.point_focus if self.point else None)
        self.register_monitor()

    def register_monitor(self):
        if self.monitor and not self.monitor.register(int(self.winId())):
            self.notify('部分系统通知不可用', True)

    def nativeEvent(self, event_type, message):
        monitor = getattr(self, 'monitor', None)
        if monitor and not self.is_quitting:
            monitor.native_event(message)
        frame = getattr(self, 'frame', None)
        result = frame.native_event(event_type, message) if frame else None
        return result if result is not None else super().nativeEvent(event_type, message)

    def safety_stop(self, reason):
        with self.engine.lock:
            self.engine.enabled = False
            self.engine.stop_all(reason)
            self.engine.cancel_capture()
            self.engine.held.clear()
        if getattr(self.dialog, 'capturing', False):
            self.dialog.reject()
        self.notify(reason+'，已停用', True)
        self.refresh()

    def update_policy(self):
        self.recent_target = 0.
        self.target = self.options.get('target', '') if self.options.get('restrict') else ''
        if self.monitor:
            self.install_monitor()
        self.engine.output_block_reason = (self.options_error or
                                           ('定点已失效或鼠标已移开，已停止' if self.point else '') or
                                           ('目标应用已改变，已停止' if self.target else '指针在连点器内，已停止'))

    def can_output(self):
        if self.options_error:
            return False
        point = self.point
        if point is not None:
            with self.engine.lock:
                runs = tuple(c.run for c in self.engine.channels if c.run)
            return point.allows(runs, self.target)
        return targets.allowed(self.target)

    def check_target(self):
        if self.target or self.options.get('suggest'):
            self.foreground_changed(targets.foreground_path())
        elif self.point and any(c.run for c in self.engine.channels):
            self.point_focus(targets._win.foreground() if targets._win else None)

    def point_focus(self, hwnd):
        # Use the event's original HWND even if focus has already returned.
        if not self.is_quitting and self.point and hwnd != self.point.target[0]:
            self.engine.stop_all('前台已切换')

    def foreground_changed(self, active):
        if self.is_quitting:
            return
        if self.point and any(c.run for c in self.engine.channels):
            if not targets._win or targets._win.foreground() != self.point.target[0]:
                self.engine.stop_all('前台已切换')
        if not self.options.get('target'):
            return
        if targets.matches(active, self.options['target']):
            self.recent_target = monotonic()
        elif self.target and any(c.run for c in self.engine.channels):
            self.engine.stop_all('前台已切换')
            self.notify('目标已切换，已停止', True)

    def recommendation(self):
        name = self.options.get('suggest')
        if name and self.recent_target and monotonic()-self.recent_target < 5:
            return next((p for p in self.configs if p['name'] == name), None)
        return None

    def system_changed(self, *_):
        if not self.is_quitting and self.options.get('theme', 'system') == 'system':
            appearance.apply(self.options)

    def set_appearance(self, **changes):
        self.options.update(changes)
        appearance.apply(self.options)
        if not self.dialog:
            self.save_options()

    def save_options(self):
        if self.options_error:
            return
        data = dict(self.options, schemaVersion=2, profile=self.current_profile,
                    hud=self.hud.preferences())
        try:
            atomic_save(self.home/'preferences.v2.json', data)
        except (ValueError, OSError) as exc:
            self.save_result = '本机偏好保存失败'
            self.notify(self.save_result+' · '+str(exc), True)

    def reload_profiles(self):
        try:
            self.configs = load_profiles(self.home)
            self.profiles_error = ''
        except (ValueError, OSError) as exc:
            self.configs, self.profiles_error = [], str(exc)

    def set_current_profile(self, name):
        self.current_profile = name
        saved = next((p for p in self.configs if p['name'] == name), None)
        if name:
            current = engine_data(self.engine)
            self._snapshot = {key: saved[key] for key in current} if saved else current
        else:
            self._snapshot = None

    def profile_dirty(self):
        return bool(self.current_profile and self._snapshot != engine_data(self.engine))

    def set_menu(self, opened):
        self.menu_open = opened
        self.focus_changed(None, self.focusWidget())

    def focus_changed(self, old, new):
        if self.is_quitting:
            return
        reason = ''
        if self.dialog:
            reason = ('绑定中' if getattr(self.dialog, 'capturing', False)
                      else '预演中' if isinstance(self.dialog, PreviewSheet) else '设置中')
        elif self.hud.editing:
            reason = '编辑悬浮窗'
        elif self.menu_open:
            reason = '菜单已打开'
        elif isinstance(new, QDoubleSpinBox) or (isinstance(new, Range) and new.keyboard_focus):
            reason = '调速中'
        self.engine.suspend(bool(reason), reason)

    def schedule_history(self):
        if not self._loading and self._baseline is not None:
            self.history_timer.start(260)

    def checkpoint(self):
        if self._baseline is None or self._loading:
            return
        if any(p.slider.drag for p in self.panels):
            self.schedule_history()
            return
        self.history_timer.stop()
        current = engine_data(self.engine)
        if current != self._baseline:
            self._history.append(self._baseline)
            self._history = self._history[-20:]
            self._baseline = current
            self._redo.clear()

    def history_step(self, source, destination):
        if self.dialog or isinstance(self.focusWidget(), (QLineEdit, QDoubleSpinBox)):
            return
        self.checkpoint()
        if source and not any(p.slider.drag for p in self.panels):
            destination.append(self._baseline)
            self._baseline = source.pop()
            self.apply_config(self._baseline, history=False)

    def undo(self):
        self.history_step(self._history, self._redo)

    def redo(self):
        self.history_step(self._redo, self._history)

    def more_menu(self, pos):
        self.set_menu(True)
        self.checkpoint()
        menu = QMenu(self)
        menu.addAction('撤销参数更改  Ctrl+Z', self.undo).setEnabled(bool(self._history))
        menu.addAction('重做  Ctrl+Y', self.redo).setEnabled(bool(self._redo))
        menu.addSeparator()
        menu.addAction('展开主窗口' if self.mini else '迷你窗口  Ctrl+M', self.toggle_mini)
        menu.addAction('设置  Ctrl+,', self.open_settings)
        menu.exec(self.mapToGlobal(pos))
        self.set_menu(False)
        menu.deleteLater()

    def channel_action(self, index, action):
        if action == 'task':
            self.open_settings(channel=index)
        elif action == 'reset':
            self.engine.clear_counts(index)
        else:
            data = engine_data(self.engine)
            a, b = data['channels'][index], data['channels'][1-index]
            if action == 'copy':
                for key in ('cps_low', 'cps_high', 'mode'):
                    a[key] = b[key]
                for key in ('smoothness', 'ramp_ms'):
                    a['task'].pop(key, None)
                    if key in b['task']:
                        a['task'][key] = b['task'][key]
            elif action == 'swap':
                data['channels'].reverse()
            try:
                self.apply_config(data)
            except ValueError as exc:
                self.notify(str(exc), True)

    def toggle_mini(self):
        self.expand() if self.mini else self.show_mini()

    def show_mini(self):
        if not self.mini:
            self.showNormal()
            self._last_editor = geometry_data(self)
            self.resize(464, 164)
            self.reflow()
        self.show_window()

    def expand(self):
        if self.mini or self.short:
            saved = self.normal_bounds if self.mini else self._last_editor
            if saved and saved.get('h', 0) > 260:
                restore(self, saved)
            else:
                area = self.screen().availableGeometry()
                self.resize(min(748, area.width()), min(432, area.height()))
            self.reflow()
        self.show_window()

    def notify(self, text, error=False):
        room = max(160, self.tip.width()-4)
        self.tip.setText(self.tip.fontMetrics().elidedText(text, Qt.ElideRight, room))
        self.tip.setToolTip(text)
        self.tip.setProperty('baseInk', RED if error else TEXT)
        self.tip.setStyleSheet('color:'+glass.tone(RED if error else TEXT))
        self.message_timer.start(4000 if error else 2200)

    def clear_notice(self):
        self.tip.setProperty('baseInk', TEXT)
        self.tip.setStyleSheet('color:'+glass.tone(TEXT))
        self.tip.clear()
        self.tip.setToolTip('')

    def has_trigger(self):
        e = self.engine
        return bool(e.channels[0].trigger or (e.link_mode != 'alternate' and e.channels[1].trigger))

    def primary_action(self):
        if not self.has_trigger():
            if self.engine.enabled:
                self.engine.toggle()
            if self.quick.isVisible():
                self.quick.hide()
                self.show_window()
            self.capture(self.lane_tabs.currentIndex() if self.narrow and self.engine.link_mode != 'alternate' else 0)
            return
        self.toggle_enabled()

    def toggle_enabled(self):
        self.engine.toggle()
        self.refresh()

    def stop_all(self):
        self.engine.stop_all()
        self.clear_notice()
        self.refresh()

    def toggle_pin(self, checked):
        self.setWindowFlag(Qt.WindowStaysOnTopHint, checked)
        self.show()
        self.frame.refresh()
        self.register_monitor()
        if self.hud.isVisible():
            self.hud.raise_()

    def toggle_hud(self, checked):
        self.hud.edit(False)
        self.hud.setVisible(checked)
        self.update_hud_controls()

    def toggle_edit(self):
        self.hud.edit(not self.hud.editing)
        self.hud.show()
        self.hud.raise_()
        self.update_hud_controls()

    def update_hud_controls(self):
        self.switch.setChecked(self.hud.isVisible())
        for button, tip in ((self.switch, '隐藏悬浮窗' if self.hud.isVisible() else '显示悬浮窗'),
                            (self.hud_edit, '完成编辑' if self.hud.editing else '调整悬浮窗位置和大小')):
            button.setToolTip(tip)
            button.setAccessibleName(tip)
        self.hud_edit.symbol = 'check' if self.hud.editing else 'move'
        self._fit_footer()
        self.hud_edit.update()
        self.focus_changed(None, self.focusWidget())
        self.message_timer.stop()
        self.clear_notice()
        self.refresh()

    def popup(self, dlg):
        self.checkpoint()
        self.dialog = dlg
        self.focus_changed(None, self.focusWidget())
        self.message_timer.stop()
        self.clear_notice()
        dlg.finished.connect(self.popup_closed)
        dlg.open()

    def popup_closed(self):
        self.engine.cancel_capture()
        self.dialog.deleteLater()
        self.dialog = None
        self.checkpoint()
        self.focus_changed(None, self.focusWidget())
        self.refresh()

    def open_preview(self):
        if self.dialog:
            return
        self.engine.suspend(True)
        dlg = PreviewSheet(self)
        self.popup(dlg)
        dlg.play_pause()
        self.refresh()

    def open_profiles(self):
        if not self.dialog:
            self.engine.suspend(True, '设置中')
            self.reload_profiles()
            self.popup(Profiles(self))

    def open_settings(self, checked=False, *, channel=None, page=None):
        if not self.dialog:
            from options import Options
            self.engine.suspend(True, '设置中')
            self.reload_profiles()
            if page is None and channel is not None:
                page = 0
            self.popup(Options(self, channel or 0, page))

    def capture(self, target):
        title = ['通道一触发键', '通道二触发键', '开关快捷键'][target]
        dlg = Sheet(self, '绑定'+title)
        dlg.capturing = True
        prompt = label('请按下键盘键或鼠标键', 17, 500, BLUE)
        prompt.setAlignment(CENTER)
        prompt.setMinimumHeight(58)
        prompt.setToolTip('绑定鼠标左键、中键或右键时，请在窗口外点击')
        dlg.prompt = prompt
        dlg.stack.addWidget(prompt)
        actions = row()
        cancel = Button('取消')
        cancel.clicked.connect(dlg.reject)
        bound = self.engine.master if target == 2 else self.engine.channels[target].trigger
        if bound:
            clear = Button('解除绑定', accent=RED)
            clear.clicked.connect(lambda: self.clear_trigger(target))
            actions.addWidget(clear)
        dlg.exchange = Button('交换绑定', style='main')
        dlg.exchange.hide()
        dlg.exchange.clicked.connect(self.exchange)
        actions.addWidget(dlg.exchange)
        actions.addWidget(cancel)
        dlg.stack.addLayout(actions)
        self.popup(dlg)
        self.engine.begin_capture(target)

    def exchange(self):
        conflict = self.engine.binding_conflict
        if conflict:
            error = self.engine.swap_binding(*conflict)
            if error:
                self.dialog.prompt.setText(error)
            else:
                self.dialog.accept()

    def clear_trigger(self, target):
        self.engine.bind(target, None)
        if not self.has_trigger() and self.engine.enabled:
            self.engine.toggle()
        self.dialog.accept()

    def current_config(self):
        return dict(engine_data(self.engine), hud=dict(geometry_data(self.hud), visible=self.hud.isVisible()))

    def apply_config(self, data, history=True):
        if history:
            self.checkpoint()
        load_engine(self.engine, data)
        self._loading = True
        for c in self.panels:
            c.reload()
        self._loading = False
        if history:
            self.checkpoint()
        hud = data.get('hud')
        if isinstance(hud, dict):
            self.hud.edit(False)
            restore(self.hud, hud)
            self.hud.setVisible(bool(hud.get('visible')))
            self.update_hud_controls()
        self.refresh()

    def save_session(self):
        if self.can_save:
            data = dict(self.current_config(), window=self.normal_bounds if self.mini else geometry_data(self),
                        pinned=self.pin.isChecked())
            try:
                save_session(self.home, data)
                self.save_result = '已保存'
            except (OSError, ValueError) as exc:
                self.save_result = '保存失败'
                self.notify('保存失败 · '+str(exc), True)
        else:
            self.save_result = '原会话异常，已保留'
        self.save_options()

    def refresh(self):
        while not self.engine.events.empty():
            kind, text = self.engine.events.get_nowait()
            if getattr(self.dialog, 'capturing', False) and self.engine.capture is None:
                if kind == 'error' and self.engine.binding_conflict:
                    self.dialog.capturing = False
                    self.dialog.prompt.setText(text)
                    self.dialog.exchange.show()
                    continue
                self.dialog.accept()
            if kind == 'error':
                self.notify(text, True)
            elif kind == 'stop':
                self.clear_notice()
        for panel in self.panels:
            panel.refresh()
            if self.narrow:
                panel.title.setText(glass.NAMES[glass.BUTTONS.index(panel.ch.button)])
        self.hud.refresh()
        self._sync_master()
        active = [ch for ch in self.engine.channels if ch.run]
        enabled = self.engine.enabled
        bound = self.has_trigger()
        self.run_controls.sync(enabled if bound else None, bool(active))
        if self.short:
            for i, (pace, key) in enumerate(self.compact_lanes):
                ch = self.engine.channels[i]
                follow = i == 1 and self.engine.link_mode == 'alternate'
                low, high = self.engine.channels[0 if follow else i].rates
                speed = f'{low:g}' if low == high else f'{low:g}–{high:g}'
                pace.setText(speed + ' CPS')
                key.setEnabled(not follow)
                mode = '切换 ' if ch.task.get('trigger_mode') == 'toggle' else '按住 '
                key.setText('跟随通道一' if follow else mode+ch.trigger['label'] if ch.trigger else '绑定触发键')
        if self.mini:
            self.mini_summary.setText('      '.join(
                ('通道一  ', '通道二  ')[i] + ('交替' if i and self.engine.link_mode == 'alternate'
                                              else (ch.trigger or {}).get('label', '未绑定'))
                for i, ch in enumerate(self.engine.channels)))
        if active:
            if all(ch.delaying for ch in active):
                self.status.put('倒计时', BLUE)
            elif all(ch.resting for ch in active):
                self.status.put('休息中', BLUE)
            else:
                self.status.put('点击中', TEAL)
        elif enabled and self.engine.blocked:
            self.status.put('已暂停', '#896019')
        elif not bound:
            self.status.put('未绑定', MUTED)
        elif enabled and self.engine.waiting_release:
            self.status.put('请松键', '#896019')
        elif enabled:
            self.status.put('待命', glass.GREEN)
        else:
            self.status.put('已关闭', RED)

        # Idle state already lives on the primary button.
        self._fit_status(bool(active))
        self.status.setToolTip(self.engine.pause_reason or self.status.state[0])
        if not self.message_timer.isActive():
            reason = self.engine.pause_reason if enabled else ''
            mode = {'exclusive': '互斥', 'alternate': '交替'}.get(self.engine.link_mode, '')
            summary = ' · '.join(x for x in (mode, '定点' if self.point else '') if x)
            self.tip.setText(reason or summary)
        if self.tray:
            self.tray.setToolTip('DualClicker · '+self.status.state[0]+'\\n'+'  ·  '.join(
                f'通道{i+1}  {ch.count:,} 次' for i, ch in enumerate(self.engine.channels)))
        if hasattr(self, 'quick'):
            self.quick.refresh()

    def setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip('DualClicker')
        self.tray.activated.connect(self.tray_action)
        self.tray.show()

    def recover_hud(self):
        self.hud.recover(self.screen())
        self.toggle_hud(True)

    def tray_action(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            self.quick.hide()
            self.expand()
        elif reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.Context):
            self.quick.show_at()

    def show_window(self):
        self.frame.restore()
        target = self.dialog or self
        target.raise_()
        target.activateWindow()

    def closeEvent(self, e):
        if self.is_quitting:
            return
        if self.tray:
            if self.hud.editing:
                self.toggle_edit()
            self.setFocus()
            if not self.options.get('tray_seen'):
                self.tray.showMessage('DualClicker', '程序仍在托盘运行，点击图标即可控制或退出。')
                self.options['tray_seen'] = True
            self.save_session()
            self.hide()
            e.ignore()
        else:
            self.quit_app()

    def quit_app(self):
        if self.is_quitting:
            return
        self.is_quitting = True
        self.timer.stop()
        self.history_timer.stop()
        if self.monitor:
            self.monitor.close()
            self.watcher.stop()
        self.quick.hide()
        self.engine.shutdown()
        if self.hooks:
            self.hooks.stop()
        self.save_session()
        self.hud.hide()
        if self.tray:
            self.tray.hide()
        QApplication.quit()

    def paintEvent(self, event):
        scale = self.devicePixelRatioF()
        lenses = ()
        if (glass.QUALITY == 'fine' and not glass.SOLID and not self.resizing
                and self.body.isVisible() and not self.body.verticalScrollBar().maximum()):
            lenses = tuple(panel.lens_rect().translated(panel.mapTo(self, QPointF()))
                           for panel in self.panels if panel.isVisible())
        key = self.size(), scale, lenses
        if self.bg_key != key:
            self.bg_key = key
            self.bg = QPixmap(self.size()*scale)
            self.bg.setDevicePixelRatio(scale)
            self.bg.fill(Qt.transparent)
            p = painter(self.bg)
            backdrop(p, QRectF(self.rect()).adjusted(1, 1, -1, -1))
            p.end()
            if lenses:
                # Share this single refracted base with all foreground layers.
                original = QPixmap(self.bg)
                p = painter(self.bg)
                p.setRenderHint(p.RenderHint.SmoothPixmapTransform)
                for lens in lenses:
                    p.drawImage(lens, glass.refract(original, lens, 25, 'panel', glass.DARK, scale))
                p.end()
        p = painter(self)
        p.drawPixmap(0, 0, self.bg)
        p.end()

    def edges(self, pos):
        flags = Qt.Edges()
        if pos.x() < 9:
            flags |= Qt.LeftEdge
        if pos.x() > self.width()-9:
            flags |= Qt.RightEdge
        if pos.y() < 9:
            flags |= Qt.TopEdge
        if pos.y() > self.height()-9:
            flags |= Qt.BottomEdge
        return flags

    def mouseMoveEvent(self, e):
        edges = self.edges(e.position())
        shape = {Qt.LeftEdge: Qt.SizeHorCursor, Qt.RightEdge: Qt.SizeHorCursor,
                 Qt.TopEdge: Qt.SizeVerCursor, Qt.BottomEdge: Qt.SizeVerCursor,
                 Qt.TopEdge | Qt.LeftEdge: Qt.SizeFDiagCursor, Qt.BottomEdge | Qt.RightEdge: Qt.SizeFDiagCursor,
                 Qt.TopEdge | Qt.RightEdge: Qt.SizeBDiagCursor, Qt.BottomEdge | Qt.LeftEdge: Qt.SizeBDiagCursor}
        self.setCursor(shape.get(edges, Qt.ArrowCursor))

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        edges = self.edges(e.position())
        if edges:
            self.windowHandle().startSystemResize(edges)
        elif e.position().y() < 64:
            self.windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, e):
        if e.position().y() < 64 and e.button() == Qt.LeftButton:
            self.showNormal() if self.isMaximized() else self.showMaximized()


def application():
    app = QApplication(sys.argv)
    app.setApplicationName('DualClicker')
    app.setStyle('Fusion')
    app.setQuitOnLastWindowClosed(False)
    app.setFont(font(14))
    appearance.apply({})
    return app


if __name__ == '__main__':
    from instance import InstanceGuard
    test = os.environ.get('CLICKER_SELFTEST') == '1'
    app = application()
    if test:
        from uuid import uuid4
        guard = InstanceGuard('DualClicker.test.'+uuid4().hex)
    else:
        guard = InstanceGuard()
    try:
        if not guard.acquire():
            sys.exit(0)
    except OSError:
        if not test:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(None, 'DualClicker', '无法确认已有实例，请退出旧版后重试。')
        sys.exit(1)
    app.aboutToQuit.connect(guard.close)
    if test:
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import inputs  # Also verify the packaged Windows input backends.
        temp = TemporaryDirectory()
        win = ClickerApp(Path(temp.name).resolve(), test=True)
        win.show()
        win.toggle_hud(True)
        QTimer.singleShot(100, win.open_preview)
        QTimer.singleShot(360, lambda: win.dialog.reject() if win.dialog else None)
        QTimer.singleShot(420, win.open_settings)
        QTimer.singleShot(650, lambda: win.dialog.reject() if win.dialog else None)
        QTimer.singleShot(760, win.quick.show_at)
        QTimer.singleShot(890, lambda: win.quick.theme('dark'))
        QTimer.singleShot(1100, win.quit_app)
    else:
        win = ClickerApp()
        win.show()
    guard.requested.connect(win.show_window)
    sys.exit(app.exec())
