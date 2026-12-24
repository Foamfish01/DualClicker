# -*- coding: utf-8 -*-
"""DualClicker · 双通道连点器 by Foamfish01"""
import os
import sys

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QDialog, QDoubleSpinBox, QLineEdit,
                               QListWidget, QMenu, QSystemTrayIcon, QVBoxLayout, QWidget)
from click_engine import Engine
from glass import (BLUE, CENTER, INK, MUTED, RED, TEAL, TEXT, Button, Panel, backdrop,
                   box, color, font, label, logo, painter, row, tint, tool)
from panels import Badge, ChannelPanel, Hud
from settings import atomic_save, config_dir, engine_data, load_engine, read_json


STYLE = """
QToolTip, QMenu {
    background: #f6faff; color: #253b59; border: 1px solid #c7dbee;
    padding: 5px; border-radius: 8px; font-size: 13px;
}
QMenu::item { padding: 8px 22px; border-radius: 6px; }
QMenu::item:selected { background: #dfecff; color: #144fa9; }
QListWidget, QLineEdit#config {
    background: rgba(255,255,255,181); border: 1px solid #c1d6ec; border-radius: 12px;
    color: #152946; padding: 6px; outline: none; selection-background-color: #2467ed;
}
QListWidget:focus, QLineEdit#config:focus {border: 1px solid #236af0;}
QListWidget::item {padding: 9px 10px; border-radius: 8px;}
QListWidget::item:selected {background: #d3e5ff; color: #104cbd;}
QListWidget::item:hover:!selected {background: #eaf3ff;}
QListWidget QScrollBar:vertical {width: 8px; background: transparent;}
QListWidget QScrollBar::handle:vertical {background: #9eb6d3; border-radius: 4px; min-height: 20px;}
QListWidget QScrollBar::add-line:vertical, QListWidget QScrollBar::sub-line:vertical {height: 0;}
QListWidget QScrollBar::add-page:vertical, QListWidget QScrollBar::sub-page:vertical {background: none;}
"""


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


class Sheet(QDialog):
    def __init__(self, owner, title):
        super().__init__(owner, Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setFixedWidth(424)
        self.stack = QVBoxLayout(self)
        self.stack.setContentsMargins(27, 24, 27, 26)
        self.stack.setSpacing(13)
        top = row()
        top.addWidget(label(title, 19, 700, INK))
        top.addStretch()
        top.addWidget(tool('close', '关闭', self.reject, accent=RED))
        self.stack.addLayout(top)

    def paintEvent(self, event):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -3)
        backdrop(p, r)
        tint(p, r, 26, 1.12)
        box(p, r, 26, Qt.NoBrush, color('#4b74ac', 103))
        p.end()

    def showEvent(self, e):
        super().showEvent(e)
        self.move(self.parentWidget().geometry().center()-self.rect().center())


class Profiles(Sheet):
    def __init__(self, owner):
        super().__init__(owner, '配置方案')
        self.owner = owner
        self.confirm = None
        self.items = QListWidget()
        self.items.setFixedHeight(182)
        self.items.setAccessibleName('已保存的配置')
        self.stack.addWidget(self.items)
        self.name = QLineEdit()
        self.name.setObjectName('config')
        self.name.setAccessibleName('配置名称')
        self.name.setMaxLength(80)
        self.name.setPlaceholderText('输入新名称，另存为配置')
        self.name.setFixedHeight(42)
        self.stack.addWidget(self.name)
        self.help = label('', 13, 400, MUTED)
        self.help.setWordWrap(True)
        self.stack.addWidget(self.help)
        actions = row()
        self.delete = Button('删除', 'trash', accent=RED)
        self.load = Button('载入', 'folder')
        self.save = Button('保存当前', 'save', 'main', 43)
        for b, fn, weight in [(self.delete, self.remove, 9), (self.load, self.apply, 9),
                              (self.save, self.store, 13)]:
            b.clicked.connect(fn)
            actions.addWidget(b, weight)
        self.stack.addLayout(actions)
        self.items.currentRowChanged.connect(self.selection)
        self.items.itemDoubleClicked.connect(self.apply)
        self.name.textEdited.connect(self.reset_prompt)
        self.name.returnPressed.connect(self.store)
        self.populate()
        self.name.setFocus()

    def reset_prompt(self):
        self.confirm = None
        self.help.setStyleSheet('color:'+MUTED)
        self.help.setText('双击载入。使用已保存的名称可覆盖原配置。' if self.items.count()
                          else '还没有配置。保存当前设置后就能随时载入。')

    def populate(self):
        self.items.clear()
        self.items.addItems([c['name'] for c in self.owner.configs])
        self.delete.setEnabled(bool(self.items.count()))
        self.load.setEnabled(bool(self.items.count()))
        if self.items.count():
            self.items.setCurrentRow(0)
        self.reset_prompt()

    def selection(self, i):
        self.name.clear()
        self.reset_prompt()

    def verify(self, action, index):
        if self.confirm == (action, index):
            return True
        self.confirm = (action, index)
        self.help.setStyleSheet('color:'+RED)
        self.help.setText(f'再次点击确认{action}「{self.owner.configs[index]["name"]}」')
        return False

    def commit(self, configs):
        try:
            atomic_save(self.owner.home/'configs.json', configs)
        except (OSError, ValueError) as exc:
            self.help.setText('保存失败 · '+str(exc))
            return False
        self.owner.configs = configs
        return True

    def apply(self):
        idx = self.items.currentRow()
        if idx < 0:
            return
        cfg = self.owner.configs[idx]
        try:
            self.owner.apply_config(cfg)
        except ValueError as exc:
            self.help.setText(str(exc))
            return
        self.owner.notify('已载入「'+cfg['name']+'」')
        self.accept()

    def remove(self):
        idx = self.items.currentRow()
        if idx < 0 or not self.verify('删除', idx):
            return
        configs = self.owner.configs.copy()
        configs.pop(idx)
        if self.commit(configs):
            self.populate()
            self.help.setText('已删除配置')

    def store(self):
        configs = self.owner.configs.copy()
        names = [c['name'] for c in configs]
        name = self.name.text().strip()
        if not name:
            name = next(f'配置{i}' for i in range(1, len(names)+2) if f'配置{i}' not in names)
        data = dict(self.owner.current_config(), name=name)
        if name in names:
            i = names.index(name)
            if not self.verify('覆盖', i):
                return
            configs[i] = data
        else:
            configs.append(data)
        if self.commit(configs):
            self.owner.notify('已保存「'+name+'」')
            self.accept()


class ClickerApp(QWidget):
    def __init__(self, home=None, test=False):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle('双通道连点器 by Foamfish01')
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setWindowIcon(QIcon(logo(128)))
        self.test, self.home = test, home if home is not None else config_dir()
        self.hooks = self.tray = self.dialog = None
        self.is_quitting = False
        self.bg = None
        self.can_save = True
        self.bg_key = None
        self.configs = []
        if test:
            self.engine = Engine(lambda button: None)
        else:
            from pynput import mouse
            self.controller = mouse.Controller()
            self.engine = Engine(lambda name: self.controller.click(getattr(mouse.Button, name)))
        self.hud = Hud(self.engine)
        self.hud.locked.connect(self.toggle_edit)
        self._build()
        self.setMinimumSize(680, max(540, self.layout().minimumSize().height()))
        self.resize(808, 616)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(area.width(), self.width()), min(area.height(), self.height()))
        self.move(area.center()-self.rect().center())
        self.message_timer = QTimer(self, singleShot=True)
        self.message_timer.timeout.connect(self.hint)
        try:
            data = read_json(self.home/'last_session.json', {})
            if data:
                self.apply_config(data)
                restore(self, data.get('window'))
                if data.get('pinned') is False:
                    self.pin.setChecked(False)
                    self.setWindowFlag(Qt.WindowStaysOnTopHint, False)
        except ValueError as exc:
            self.can_save = False
            self.notify(str(exc), True)
        self.refresh()
        QApplication.instance().focusChanged.connect(self.focus_changed)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(40)
        if not test:
            from inputs import Hooks
            self.hooks = Hooks(self.engine)
            self.setup_tray()

    def _build(self):
        self.stack = QVBoxLayout(self)
        self.stack.setContentsMargins(21, 14, 21, 12)
        self.stack.setSpacing(0)
        head = row(7)
        head.setContentsMargins(6, 0, 0, 0)
        mark = label('')
        mark.setFixedSize(40, 40)
        pix = logo(120)
        pix.setDevicePixelRatio(3)
        mark.setPixmap(pix)
        head.addWidget(mark)
        head.addSpacing(3)
        head.addWidget(label('双通道连点器', 21, 700, INK))
        head.addWidget(label('by Foamfish01', 13, 600, MUTED, True))
        head.addStretch()
        self.status = Badge()
        head.addWidget(self.status)
        head.addSpacing(6)
        self.pin = tool('pin', '窗口置顶', self.toggle_pin)
        self.pin.setCheckable(True)
        self.pin.setChecked(True)
        head.addWidget(self.pin)
        head.addWidget(tool('minus', '最小化', self.showMinimized))
        head.addWidget(tool('close', '隐藏到托盘', self.close, accent=RED))
        self.stack.addLayout(head)
        self.stack.addSpacing(13)
        cards = row(10)
        self.panels = [ChannelPanel(self.engine, i) for i in (0, 1)]
        for panel in self.panels:
            panel.capture.connect(self.capture)
            panel.notice.connect(self.notify)
            cards.addWidget(panel, 1)
        self.stack.addLayout(cards, 1)
        self.stack.addSpacing(6)
        bar = Panel()
        bar.setFixedHeight(70)
        controls = row(6)
        bar.setLayout(controls)
        controls.setContentsMargins(14, 3, 14, 7)
        self.profiles = Button('配置方案', 'folder', 'flat', 40, tip='载入、保存或删除配置')
        self.profiles.clicked.connect(self.open_profiles)
        controls.addWidget(self.profiles, 5)
        self.master = Button(style='bind', height=40, tip='按一次切换启用或停用')
        self.master.setMinimumWidth(126)
        self.switch = Button(style='switch', height=38, tip='显示或隐藏 HUD')
        self.switch.setFixedWidth(50)
        self.switch.setCheckable(True)
        self.switch.clicked.connect(self.toggle_hud)
        self.hud_edit = Button('编辑', 'move', 'flat', 38, tip='移动或缩放 HUD')
        self.hud_edit.setFixedWidth(74)
        self.hud_edit.clicked.connect(self.toggle_edit)
        for section in ['master', 'hud']:
            controls.addStretch(1)
            line = QWidget()
            line.setFixedSize(1, 25)
            line.setStyleSheet('background:rgba(49,85,139,44)')
            controls.addWidget(line)
            controls.addStretch(1)
            if section == 'master':
                controls.addWidget(label('总开关', 14, 500))
                controls.addSpacing(3)
                self.master.clicked.connect(lambda: self.capture(2))
                controls.addWidget(self.master, 6)
            else:
                controls.addWidget(label('HUD', 15, 600, TEXT, True))
                controls.addWidget(self.switch)
                controls.addWidget(self.hud_edit)
        self.stack.addWidget(bar)
        self.stack.addSpacing(9)
        actions = row(14)
        actions.setContentsMargins(3, 0, 3, 0)
        self.toggle = Button('启用双通道', 'power', 'main', 54)
        self.toggle.clicked.connect(self.toggle_enabled)
        self.stop = Button('全部停止', 'stop', 'stop', 54)
        self.stop.clicked.connect(self.stop_all)
        actions.addWidget(self.toggle, 3)
        actions.addWidget(self.stop, 2)
        self.stack.addLayout(actions)
        self.stack.addSpacing(6)
        self.tip = label('', 13, 400, MUTED)
        self.tip.setAlignment(CENTER)
        self.tip.setFixedHeight(22)
        self.tip.setMinimumWidth(0)
        self.stack.addWidget(self.tip)

    def focus_changed(self, old, new):
        blocked = bool(self.dialog or self.hud.editing or isinstance(new, QDoubleSpinBox))
        self.engine.suspend(blocked)

    def hint(self):
        if self.hud.editing:
            text = '拖动 HUD 移动，拖动下方两角缩放，双击锁定。编辑时暂停连点。'
        elif not any(c.trigger for c in self.engine.channels):
            text = '先绑定触发键，启用后按住连点，松开即停'
        else:
            text = '按住触发键连点，松开即停    ·    Esc 停止全部通道'
        self.tip.setText(text)
        self.tip.setStyleSheet('color:'+MUTED)
        self.tip.setToolTip('')

    def notify(self, text, error=False):
        self.tip.setText(self.tip.fontMetrics().elidedText(text, Qt.ElideRight, self.width()-60))
        self.tip.setToolTip(text)
        self.tip.setStyleSheet('color:'+(RED if error else TEXT))
        self.message_timer.start(3800)

    def toggle_enabled(self):
        self.engine.toggle()
        if self.engine.enabled and not any(c.trigger for c in self.engine.channels):
            self.notify('已启用，请先为通道绑定触发键')
        self.refresh()

    def stop_all(self):
        self.engine.stop_all()
        self.notify('已停止全部通道，请松开后重新按下')
        self.refresh()

    def toggle_pin(self, checked):
        self.setWindowFlag(Qt.WindowStaysOnTopHint, checked)
        self.show()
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
        self.hud_edit.setText('完成' if self.hud.editing else '编辑')
        self.hud_edit.symbol = 'check' if self.hud.editing else 'move'
        self.hud_edit.update()
        self.focus_changed(None, self.focusWidget())
        self.message_timer.stop()
        self.hint()

    def popup(self, dlg):
        self.dialog = dlg
        self.engine.suspend(True)
        dlg.finished.connect(self.popup_closed)
        dlg.open()

    def popup_closed(self):
        self.engine.cancel_capture()
        self.dialog.deleteLater()
        self.dialog = None
        self.focus_changed(None, self.focusWidget())
        self.refresh()

    def open_profiles(self):
        try:
            self.configs = read_json(self.home/'configs.json', [])
            if not all(isinstance(c, dict) and isinstance(c.get('name'), str) for c in self.configs):
                raise ValueError('配置格式错误，请检查 configs.json')
        except ValueError as exc:
            self.notify(str(exc), True)
            return
        self.popup(Profiles(self))

    def capture(self, target):
        title = ['通道一触发键', '通道二触发键', '总开关键'][target]
        dlg = Sheet(self, '绑定'+title)
        dlg.capturing = True
        dlg.stack.addWidget(label('请按下键盘键或鼠标侧键', 17, 600, BLUE))
        dlg.stack.addWidget(label('绑定主鼠标键时请在窗口外点击，按 Esc 取消。', 13, 400, MUTED))
        actions = row()
        clear = Button('解除绑定', accent=RED)
        clear.clicked.connect(lambda: self.clear_trigger(target))
        cancel = Button('取消')
        cancel.clicked.connect(dlg.reject)
        actions.addWidget(clear)
        actions.addWidget(cancel)
        dlg.stack.addLayout(actions)
        self.popup(dlg)
        self.engine.begin_capture(target)

    def clear_trigger(self, target):
        self.engine.bind(target, None)
        self.dialog.accept()
        self.notify('已解除绑定')

    def current_config(self):
        return dict(engine_data(self.engine), hud=dict(geometry_data(self.hud), visible=self.hud.isVisible()))

    def apply_config(self, data):
        load_engine(self.engine, data)
        for c in self.panels:
            c.reload()
        hud = data.get('hud')
        if isinstance(hud, dict):
            self.hud.edit(False)
            restore(self.hud, hud)
            self.hud.setVisible(bool(hud.get('visible')))
            self.update_hud_controls()
        self.refresh()

    def save_session(self):
        if not self.can_save:
            return
        data = dict(self.current_config(), window=geometry_data(self), pinned=self.pin.isChecked())
        try:
            atomic_save(self.home/'last_session.json', data)
        except (OSError, ValueError) as exc:
            self.notify('保存失败 · '+str(exc), True)

    def refresh(self):
        while not self.engine.events.empty():
            kind, text = self.engine.events.get_nowait()
            if self.dialog and not isinstance(self.dialog, Profiles) and self.engine.capture is None:
                self.dialog.accept()
            self.notify(text, kind == 'error')
        for panel in self.panels:
            panel.refresh()
        self.hud.refresh()
        name = self.engine.master['label'] if self.engine.master else '点击绑定'
        if self.master.text() != name:
            self.master.setText(name)
        running = any(ch.run for ch in self.engine.channels)
        self.stop.setEnabled(running)
        enabled = self.engine.enabled
        title = '停用双通道' if enabled else '启用双通道'
        if self.toggle.text() != title:
            self.toggle.setText(title)
        if running:
            self.status.put('运行中', TEAL)
        elif enabled:
            self.status.put('已暂停' if self.engine.blocked else '已启用', TEAL)
        else:
            self.status.put('未启用', MUTED)
        if not self.tip.text():
            self.hint()

    def setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip('双通道连点器 · Foamfish01')
        menu = QMenu(self)
        menu.addAction('显示窗口', self.show_window)
        menu.addAction('全部停止', self.stop_all)
        menu.addSeparator()
        menu.addAction('退出程序', self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.tray_action)
        self.tray.show()

    def tray_action(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_window()

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        if self.is_quitting:
            return
        if self.tray:
            if self.hud.editing:
                self.toggle_edit()
            self.setFocus()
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
        if self.bg_key != (self.size(), scale):
            self.bg_key = (self.size(), scale)
            self.bg = QPixmap(self.size()*scale)
            self.bg.setDevicePixelRatio(scale)
            self.bg.fill(Qt.transparent)
            p = painter(self.bg)
            backdrop(p, QRectF(self.rect()).adjusted(1, 1, -1, -1))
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
    app.setQuitOnLastWindowClosed(False)
    app.setFont(font(14))
    app.setStyleSheet(STYLE)
    return app


if __name__ == '__main__':
    test = os.environ.get('CLICKER_SELFTEST') == '1'
    if test:
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import inputs  # Also verify the packaged Windows input backends.
        temp = TemporaryDirectory()
        app = application()
        win = ClickerApp(Path(temp.name).resolve(), test=True)
        win.show()
        win.toggle_hud(True)
        QTimer.singleShot(500, win.quit_app)
    else:
        app = application()
        win = ClickerApp()
        win.show()
    sys.exit(app.exec())
