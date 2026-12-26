"""Secondary controls. Only committed tasks can reach the live engine."""
from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import Qt, QRectF
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox,
                               QFileDialog, QFormLayout, QGridLayout, QScrollArea,
                               QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)
import appearance
from glass import (BLUE, INK, MUTED, RED, Button, Choice, Number, Seconds, box,
                   color, font, icon, label, linear, painter, row, tool)
from hud_options import HudOptions
from profiles import profile_summary
from settings import (backup_path, engine_data, preview_backup, restore_backup,
                      validate_config)
from sheets import PageStack, Sheet
from point import pick
from timing import TASK_BOUNDS, MAX_COUNT

LINKS = {'independent': '各自触发', 'exclusive': '后按优先', 'alternate': '交替点击'}


def combo(choices, value, name):
    box = Choice()
    box.setAccessibleName(name)
    for key, title in choices.items():
        box.addItem(title, key)
    box.setCurrentIndex(max(0, box.findData(value)))
    return box


def number(name, value, upper, off='不限', seconds=False):
    field = Seconds() if seconds else Number()
    field.setAccessibleName(name)
    field.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    field.setMinimumWidth(112)
    field.setKeyboardTracking(False)
    field.setSpecialValueText(off)
    if seconds:
        field.setObjectName('seconds')
        field.setDecimals(3)
        field.setSuffix(' 秒')
        field.setRange(0, upper/1000)
        field.setSingleStep(.1)
        field.setValue(value/1000)
    else:
        field.setRange(0, upper)
        field.setValue(value)
    return field


def column(parent):
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(2, 4, 8, 2)
    layout.setSpacing(13)
    return layout


def form():
    result = QFormLayout()
    result.setSpacing(14)
    result.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    return result


class Category(Button):
    def __init__(self, text, symbol, on_click):
        super().__init__(text, symbol, style='flat', height=54)
        self.detail = ''
        self.clicked.connect(on_click)

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        amount = 22*self.level + 19*self.pressure
        box(p, r, 12, color(BLUE, amount),
            color(BLUE, 154) if self.hasFocus() and self.keyboard_focus else None)
        y = r.center().y()
        icon(p, self.symbol, 19, y, 21, BLUE)
        p.setPen(color(INK))
        p.setFont(font(15))
        p.drawText(r.adjusted(41, 0, -36, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        p.setPen(color(MUTED))
        p.setFont(font(14))
        text = p.fontMetrics().elidedText(self.detail, Qt.ElideMiddle, max(0, self.width()-176))
        p.drawText(r.adjusted(130, 0, -36, 0), Qt.AlignVCenter | Qt.AlignRight, text)
        icon(p, 'next', self.width()-18+2*self.level, y, 15, MUTED)
        p.end()


class Tasks(QWidget):
    def __init__(self, owner, channel, narrow=False):
        super().__init__()
        engine = owner.engine
        self.point = owner.point
        stack = column(self)
        stack.setSpacing(6)
        self.channel = combo({0:'通道一', 1:'通道二'}, channel, '设置通道')
        self.link = combo(LINKS, engine.link_mode, '两路配合')
        self.shared = number('合计上限', engine.shared_limit, MAX_COUNT)
        top = row(10)
        top.addWidget(self.channel, 2)
        top.addStretch()
        top.addWidget(label('两路配合'))
        top.addWidget(self.link, 3)
        stack.addLayout(top)
        self.hint = label('通道一控制触发和节奏，两路轮流点击。', 14, 400, MUTED)
        self.hint.setWordWrap(True)
        stack.addWidget(self.hint)
        self.pages = QStackedWidget()
        self.fields = []
        self.advanced = []
        for lane in engine.channels:
            fields = {}
            page = QWidget()
            layout = QVBoxLayout(page)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(9)
            primary, extra = form(), form()
            primary.setSpacing(8)
            extra.setSpacing(10)
            for key, title, empty in [
                    ('trigger_mode', '触发方式', ''), ('delay_ms', '启动延时', '立即'),
                    ('max_clicks', '点击次数', '不限'), ('max_ms', '运行时长', '不限'),
                    ('smoothness', '相邻波动', ''), ('ramp_ms', '渐入时长', '关闭'),
                    ('burst', '每轮次数', '关闭'), ('rounds', '轮数', '默认 1 轮'),
                    ('rest_ms', '轮间休息', '关闭')]:
                if key == 'trigger_mode':
                    field = combo({'hold':'按住运行，松开停止', 'toggle':'按一次开始，再按停止'},
                                  lane.task.get(key, 'hold'), title)
                elif key == 'smoothness':
                    field = combo({'slow': '较小', 'normal': '适中', 'fast': '较大'},
                                  lane.task.get(key, 'normal'), title)
                    field.setToolTip('仅平滑随机生效')
                else:
                    field = number(title, lane.task.get(key, 0), TASK_BOUNDS[key], empty, key.endswith('_ms'))
                fields[key] = field
                (primary if len(fields) <= 4 else extra).addRow(label(title), field)
            layout.addLayout(primary)
            disclosure = Button('更多节奏选项', 'down', 'flat', 34)
            disclosure.setCheckable(True)
            layout.addWidget(disclosure)
            detail = QWidget()
            detail.setLayout(extra)
            detail.hide()
            disclosure.toggled.connect(detail.setVisible)
            disclosure.toggled.connect(lambda opened, b=disclosure: b.setText('收起节奏选项' if opened else '更多节奏选项'))
            self.advanced.append(disclosure)
            layout.addWidget(detail)
            reset = Button('重置本路任务', height=35)
            reset.clicked.connect(lambda checked=False, f=fields: self.reset(f))
            extra.addRow(reset)
            if any(k in lane.task for k in list(fields)[4:]):
                disclosure.setChecked(True)
            self.fields.append(fields)
            self.pages.addWidget(page)
        self.channel.currentIndexChanged.connect(self.pages.setCurrentIndex)
        self.pages.setCurrentIndex(channel)
        stack.addWidget(self.pages)
        common = form()
        common.setSpacing(8)
        common.addRow(label('合计上限'), self.shared)
        pick_row = row(6)
        self.location = Button(symbol='move', style='bind', height=36)
        self.location.clicked.connect(self.choose_point)
        pick_row.addWidget(self.location, 1)
        self.clear = tool('close', '恢复跟随鼠标', lambda: self.set_point(None))
        pick_row.addWidget(self.clear)
        self.set_point(self.point)
        common.addRow(label('点击位置'), pick_row)
        stack.addLayout(common)
        self.protection = label('定点仅本次有效。先将鼠标移入目标窗口，触发后移开即停。', 14, 400, MUTED)
        self.protection.setVisible(bool(self.point))
        self.protection.setWordWrap(True)
        stack.addWidget(self.protection)
        stack.addStretch()
        self.link.currentIndexChanged.connect(self.link_changed)
        self.link_changed()

    def set_point(self, point):
        self.point = point
        self.location.setText(f'定点   {point.xy[0]}, {point.xy[1]}' if point else '跟随鼠标')
        self.location.setToolTip('点击选择屏幕位置，按 Esc 取消')
        self.clear.setVisible(point is not None)
        if hasattr(self, 'protection'):
            self.protection.setVisible(bool(point))

    def choose_point(self):
        try:
            chosen = pick(self.window())
            if chosen:
                self.set_point(chosen)
                self.window().error.hide()
        except (OSError, ValueError) as exc:
            self.window().fail(str(exc))

    def link_changed(self):
        alternate = self.link.currentData() == 'alternate'
        self.channel.setEnabled(not alternate)
        if alternate:
            self.channel.setCurrentIndex(0)
        self.hint.setVisible(alternate)

    @staticmethod
    def reset(fields):
        for key, widget in fields.items():
            if isinstance(widget, QComboBox):
                widget.setCurrentIndex(1 if key == 'smoothness' else 0)
            else:
                widget.setValue(0)

    def read(self):
        result = []
        for fields in self.fields:
            task = {}
            for key, widget in fields.items():
                if isinstance(widget, QComboBox):
                    task[key] = widget.currentData()
                else:
                    task[key] = round(widget.value() * (1000 if key.endswith('_ms') else 1))
            result.append(task)
        return result, self.link.currentData(), self.shared.value()


class ThemeSample(Button):
    def __init__(self, key, title):
        super().__init__(title, style='flat', height=116)
        self.key = key
        self.setCheckable(True)
        self.setAccessibleName(title)

    def paintEvent(self, event):
        p = painter(self)
        bounds = QRectF(self.rect()).adjusted(2, 2, -2, -31)
        x, y = bounds.x(), bounds.y()+self.pressure
        width = bounds.width()
        for dark in (False, True):
            if self.key != 'system' and (self.key == 'dark') != dark:
                continue
            p.save()
            if self.key == 'system':
                p.setClipRect(QRectF(x+width*.5 if dark else x, y, width*.5, bounds.height()))
            colors = ('#0f203e', '#10373e') if dark else ('#c4d9ff', '#a2ebe8')
            box(p, bounds, 13, linear(bounds, [(0, colors[0]), (1, colors[1])], True))
            for j in range(2):
                left = x+10+j*(width-14)*.5
                w = (width-26)*.5
                surface = color('#2d4159' if dark else '#ffffff', 194)
                box(p, QRectF(left, y+11, w, 41), 7, surface, color('white', 30 if dark else 154))
                box(p, QRectF(left+7, y+20, w*.46, 4), 2, color('#b9d2eb' if dark else '#456183'))
                box(p, QRectF(left+7, y+35, w-14, 3), 1.5, color('#688aa6', 94))
                accent = ('#4882ef', '#1cb69f')[j]
                box(p, QRectF(left+7, y+35, (w-14)*.6, 3), 1.5, color(accent))
                box(p, QRectF(left+4+(w-14)*.6, y+33, 7, 7), 3.5, color(accent), color('white', 198))
            box(p, QRectF(x+10, y+59, (width-26)*.65, 15), 6, color('#2663da'))
            box(p, QRectF(x+16+(width-26)*.65, y+59, (width-26)*.35, 15), 6, surface)
            p.restore()
        if self.isChecked() or self.level > 0 or self.keyboard_focus and self.hasFocus():
            box(p, bounds, 13, Qt.NoBrush,
                color(BLUE, 242 if self.isChecked() or self.hasFocus() else 134*self.level), 2.)
        p.setPen(color(BLUE if self.isChecked() else INK))
        p.setFont(font(14, 600 if self.isChecked() else 400))
        p.drawText(QRectF(0, 89, self.width(), 26), Qt.AlignCenter, self.text())
        p.end()


class Options(Sheet):
    HOME = 5

    def __init__(self, owner, channel=0, page=None):
        super().__init__(owner, '设置', min(500, owner.screen().availableGeometry().width()))
        self.owner = owner
        self.setFixedHeight(min(492, owner.screen().availableGeometry().height()))
        self.stack.setContentsMargins(24, 16, 24, 20)
        self.stack.setSpacing(11)
        self.previous = deepcopy(owner.options)
        self.previous_hud = deepcopy(owner.hud.preferences())
        self.previous_point = owner.point
        self.back = tool('back', '返回设置', lambda: self.pages.setCurrentIndex(self.HOME))
        self.heading.insertWidget(0, self.back)
        self.pages = PageStack()
        self.stack.addWidget(self.pages, 1)
        self.tasks = Tasks(owner, channel, self.width() < 512)
        self.add(self.tasks)
        self.add(self.appearance_page())
        self.hud_options = HudOptions(owner.hud)
        self.add(self.hud_options)
        self.add(self.application_page())
        from diagnostics import Diagnostics
        self.add(Diagnostics(owner))
        menu = QWidget()
        group = column(menu)
        group.setSpacing(4)
        self.entries = []
        for index, (name, symbol) in enumerate([('连点任务', 'mouse'), ('外观', 'theme'),
                                                 ('悬浮窗', 'monitor'), ('应用保护', 'shield'),
                                                 ('诊断与统计', 'wave')]):
            entry = Category(name, symbol, lambda checked=False, i=index: self.pages.setCurrentIndex(i))
            group.addWidget(entry)
            self.entries.append(entry)
        group.addStretch()
        self.add(menu)
        self.error = label('', 14, 500, RED)
        self.error.setWordWrap(True)
        self.error.hide()
        self.stack.addWidget(self.error)
        foot = row()
        self.mini = Button('迷你窗口', 'expand', 'flat')
        self.mini.clicked.connect(self.minimize)
        foot.addWidget(self.mini)
        foot.addStretch()
        self.apply_button = Button('完成', 'check', 'main', 42)
        self.apply_button.setFixedWidth(118)
        self.apply_button.clicked.connect(self.commit)
        foot.addWidget(self.apply_button)
        self.stack.addLayout(foot)
        self.pages.currentChanged.connect(self.navigated)
        self.pages.setCurrentIndex(self.HOME if page is None else page)
        self.navigated(self.pages.currentIndex())
        self.rejected.connect(self.rollback)

    def navigated(self, page):
        home = page == self.HOME
        self.title.setText('设置' if home else self.entries[page].text())
        self.setWindowTitle(self.title.text())
        self.back.setVisible(not home)
        self.mini.setVisible(home and not self.owner.mini)
        self.error.hide()
        if home:
            summaries = [self.tasks.link.currentText(), self.theme.currentText(),
                         self.hud_options.density.currentText(),
                         '已限制' if self.restrict.isChecked() else '未限制', '']
            for entry, value in zip(self.entries, summaries):
                entry.detail = value
                entry.setAccessibleName(entry.text()+' '+value)
                entry.update()

    def add(self, widget):
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        area.setWidget(widget)
        self.pages.addWidget(area)

    def appearance_page(self):
        page = QWidget()
        stack = column(page)
        settings = form()
        for name, key, values, default in [('主题', 'theme', appearance.THEMES, 'system'),
                                           ('玻璃效果', 'quality', appearance.QUALITY, 'auto')]:
            control = combo(values, self.owner.options.get(key, default), name)
            setattr(self, key, control)
            if key == 'theme':
                self.samples = []
                samples = row(11)
                for index, (key_name, title) in enumerate(values.items()):
                    sample = ThemeSample(key_name, title)
                    sample.clicked.connect(lambda checked=False, i=index: self.choose_theme(i))
                    samples.addWidget(sample, 1)
                    self.samples.append(sample)
                stack.addLayout(samples)
                self.choose_theme(control.currentIndex())
                control.currentIndexChanged.connect(self.choose_theme)
            else:
                settings.addRow(label(name), control)
            control.currentIndexChanged.connect(
                lambda _, k=key, c=control: self.owner.set_appearance(**{k: c.currentData()}))
        for key, name in [('reduced', '减少动态效果'), ('solid', '高对比实色背景')]:
            check = QCheckBox(name)
            check.setChecked(bool(self.owner.options.get(key)))
            check.toggled.connect(lambda state, k=key: self.owner.set_appearance(**{k: state}))
            settings.addRow(check)
        stack.addLayout(settings)
        stack.addStretch()
        return page

    def choose_theme(self, index):
        self.theme.setCurrentIndex(index)
        for i, sample in enumerate(self.samples):
            sample.setChecked(index == i)

    def application_page(self):
        page = QWidget()
        stack = column(page)
        self.path = self.owner.options.get('target', '')
        line = row()
        browse = Button('选择应用', 'folder')
        browse.setFixedWidth(116)
        browse.clicked.connect(self.browse)
        self.file = label(Path(self.path).name or '未选择应用', 15, 600, INK)
        self.file.setMinimumWidth(0)
        self.file.setToolTip(self.path)
        line.addWidget(self.file, 1)
        line.addWidget(browse)
        clear = Button('清除', style='flat', accent=RED)
        clear.setFixedWidth(60)
        clear.clicked.connect(lambda: self.set_path(''))
        line.addWidget(clear)
        stack.addLayout(line)
        self.restrict = QCheckBox('只允许点击此应用，切到后台时停止')
        self.restrict.setChecked(bool(self.owner.options.get('restrict')))
        stack.addWidget(self.restrict)
        settings = form()
        options = {'': '不推荐', **{cfg['name']: cfg['name'] for cfg in self.owner.configs}}
        self.suggest = combo(options, self.owner.options.get('suggest', ''), '托盘推荐方案')
        settings.addRow(label('托盘推荐方案'), self.suggest)
        stack.addLayout(settings)
        stack.addStretch()
        restore = Button('预览上次会话备份', 'folder')
        restore.setEnabled(backup_path(self.owner.home, 'session').exists())
        restore.clicked.connect(self.recover)
        stack.addWidget(restore)
        return page

    def set_path(self, path):
        self.path = path
        self.file.setText(self.file.fontMetrics().elidedText(Path(path).name or '未选择应用',
                                                          Qt.ElideMiddle, 235))
        self.file.setToolTip(path)
        if not path:
            self.restrict.setChecked(False)
            self.suggest.setCurrentIndex(0)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, '选择应用', '', 'Windows 应用 (*.exe)')
        if path:
            self.set_path(path)

    def recover(self):
        try:
            data = preview_backup(self.owner.home, 'session')
            summary = profile_summary(data)
        except (ValueError, OSError) as exc:
            return self.fail(str(exc))
        prompt = Sheet(self, '恢复上次会话')
        details = label(summary)
        details.setWordWrap(True)
        prompt.stack.addWidget(details)
        confirm = Button('恢复并停用两路', 'check', 'main')
        prompt.stack.addWidget(confirm)
        confirm.clicked.connect(prompt.accept)
        if prompt.exec():
            try:
                self.owner.apply_config(restore_backup(self.owner.home, 'session'))
                self.owner.can_save = True
                self.owner.set_current_profile('')
                self.reject()
            except (ValueError, OSError) as exc:
                self.fail(str(exc))

    def fail(self, message):
        self.error.setText(message)
        self.error.show()

    def rollback(self):
        self.owner.hud.apply_preferences(self.previous_hud)
        self.owner.options = self.previous
        self.owner.set_appearance()

    def minimize(self):
        if self.commit():
            self.owner.show_mini()

    def commit(self):
        if (self.restrict.isChecked() or self.suggest.currentData()) and not self.path:
            self.pages.setCurrentIndex(3)
            self.fail('请先选择应用')
            return False
        data = engine_data(self.owner.engine)
        tasks, data['link_mode'], data['shared_limit'] = self.tasks.read()
        for lane, task in zip(data['channels'], tasks):
            lane['task'] = task
        try:
            data = validate_config(data)
            if data != engine_data(self.owner.engine):
                self.owner.apply_config(data)
        except ValueError as exc:
            self.pages.setCurrentIndex(0)
            self.fail(str(exc))
            return False
        if self.tasks.point is not self.previous_point:
            with self.owner.engine.lock:
                self.owner.engine.enabled = False
                self.owner.engine.stop_all('已更改点击位置')
                self.owner.point = self.tasks.point
        self.owner.options.update(target=self.path, restrict=self.restrict.isChecked(),
                                  suggest=self.suggest.currentData())
        self.owner.update_policy()
        self.accept()
        self.owner.save_session()
        return True
