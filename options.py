"""Secondary controls. Only committed tasks can reach the live engine."""
from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import Qt, QRectF
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QGridLayout, QScrollArea,
                               QSizePolicy, QSpinBox, QStackedWidget, QTabBar, QVBoxLayout, QWidget)
import appearance
from glass import BLUE, INK, MUTED, RED, Button, box, color, font, label, linear, painter, row
from hud_options import HudOptions
from profiles import profile_summary
from settings import (backup_path, engine_data, preview_backup, restore_backup,
                      validate_config)
from sheets import Sheet
from timing import TASK_BOUNDS, MAX_COUNT

LINKS = {'independent': '各自触发', 'exclusive': '后按优先', 'alternate': '交替点击'}


def combo(choices, value, name):
    box = QComboBox()
    box.setAccessibleName(name)
    for key, title in choices.items():
        box.addItem(title, key)
    box.setCurrentIndex(max(0, box.findData(value)))
    return box


def number(name, value, upper, off='不限', seconds=False):
    field = QDoubleSpinBox() if seconds else QSpinBox()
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


class Tasks(QWidget):
    def __init__(self, engine, channel, narrow=False):
        super().__init__()
        stack = column(self)
        top = row(12)
        self.link = combo(LINKS, engine.link_mode, '两路配合')
        self.shared = number('合计上限', engine.shared_limit, MAX_COUNT)
        for name, field in [('两路配合', self.link), ('合计上限', self.shared)]:
            if narrow and field is self.shared:
                stack.addLayout(top)
                top = row(12)
            top.addWidget(label(name))
            top.addWidget(field, 1)
        stack.addLayout(top)
        self.channel = combo({0: '通道一', 1: '通道二'}, channel, '设置通道')
        self.hint = label('', 14, 400, MUTED)
        self.hint.setWordWrap(True)
        line = row(14)
        line.addWidget(self.channel)
        line.addWidget(self.hint, 1)
        stack.addLayout(line)
        self.pages = QStackedWidget()
        self.fields = []
        for lane in engine.channels:
            fields = {}
            page = QWidget()
            layout = QGridLayout(page)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setHorizontalSpacing(14)
            layout.setVerticalSpacing(9)
            for i, (key, title, empty) in enumerate([
                    ('max_clicks', '最多点击', '不限'), ('max_ms', '最长时长', '不限'),
                    ('smoothness', '相邻波动', ''), ('ramp_ms', '渐入时长', '关闭'),
                    ('burst', '每轮次数', '关闭'), ('rounds', '轮数', '默认 1 轮'),
                    ('rest_ms', '轮间休息', '关闭')]):
                if key == 'smoothness':
                    field = combo({'slow': '较小', 'normal': '适中', 'fast': '较大'},
                                  lane.task.get(key, 'normal'), title)
                    field.setToolTip('仅平滑随机生效')
                else:
                    field = number(title, lane.task.get(key, 0), TASK_BOUNDS[key], empty, key.endswith('_ms'))
                fields[key] = field
                y, x = (i, 0) if narrow else (i//2, i%2*2)
                layout.addWidget(label(title), y, x)
                layout.addWidget(field, y, x+1)
            reset = Button('重置本路任务', height=35)
            reset.clicked.connect(lambda checked=False, f=fields: self.reset(f))
            layout.addWidget(reset, 7 if narrow else 3, 0 if narrow else 2, 1, 2)
            layout.setColumnStretch(1, 1)
            if not narrow:
                layout.setColumnStretch(3, 1)
            self.fields.append(fields)
            self.pages.addWidget(page)
        self.channel.currentIndexChanged.connect(self.pages.setCurrentIndex)
        self.pages.setCurrentIndex(channel)
        stack.addWidget(self.pages)
        stack.addStretch()
        self.link.currentIndexChanged.connect(self.link_changed)
        self.link_changed()

    def link_changed(self):
        mode = self.link.currentData()
        self.channel.setEnabled(mode != 'alternate')
        if mode == 'alternate':
            self.channel.setCurrentIndex(0)
        self.hint.setText({'alternate': '通道一控制触发和节奏，两路轮流点击。',
                           'exclusive': '按下另一路时，当前任务停止。',
                           'independent': '按住运行，次数和时长以先到者为准。'}[mode])

    @staticmethod
    def reset(fields):
        for key, widget in fields.items():
            if key == 'smoothness':
                widget.setCurrentIndex(1)
            else:
                widget.setValue(0)

    def read(self):
        result = []
        for fields in self.fields:
            task = {}
            for key, widget in fields.items():
                if key == 'smoothness':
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
    def __init__(self, owner, channel=0, page=0):
        super().__init__(owner, '设置', min(544, owner.screen().availableGeometry().width()))
        self.owner = owner
        self.setFixedHeight(min(510, owner.screen().availableGeometry().height()))
        self.stack.setContentsMargins(24, 16, 24, 20)
        self.stack.setSpacing(11)
        self.previous = deepcopy(owner.options)
        self.previous_hud = deepcopy(owner.hud.preferences())
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(True)
        self.tabs.setAccessibleName('设置分类')
        self.stack.addWidget(self.tabs)
        self.pages = QStackedWidget()
        self.stack.addWidget(self.pages, 1)
        self.tasks = Tasks(owner.engine, channel, self.width() < 512)
        self.add('任务', self.tasks)
        self.add('外观', self.appearance_page())
        self.add('悬浮窗', HudOptions(owner.hud))
        self.add('应用', self.application_page())
        from diagnostics import Diagnostics
        self.add('诊断', Diagnostics(owner))
        self.tabs.currentChanged.connect(self.pages.setCurrentIndex)
        self.tabs.setCurrentIndex(page)
        self.error = label('', 14, 500, RED)
        self.error.setWordWrap(True)
        self.error.hide()
        self.stack.addWidget(self.error)
        foot = row()
        self.mini = Button('迷你窗口', 'expand', 'flat')
        self.mini.clicked.connect(self.minimize)
        foot.addWidget(self.mini)
        foot.addStretch()
        done = Button('完成', 'check', 'main', 42)
        done.setFixedWidth(130)
        done.clicked.connect(self.commit)
        foot.addWidget(done)
        self.stack.addLayout(foot)
        self.rejected.connect(self.rollback)

    def add(self, name, widget):
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        area.setWidget(widget)
        self.tabs.addTab(name)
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
            self.tabs.setCurrentIndex(3)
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
            self.tabs.setCurrentIndex(0)
            self.fail(str(exc))
            return False
        self.owner.options.update(target=self.path, restrict=self.restrict.isChecked(),
                                  suggest=self.suggest.currentData())
        self.owner.update_policy()
        self.accept()
        self.owner.save_session()
        return True
