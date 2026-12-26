"""Embedded HUD controls. Preview data and backgrounds are fully synthetic."""
from PySide6.QtCore import QRectF, QSize, Qt, QSignalBlocker
from PySide6.QtGui import QColor, QPainterPath
from PySide6.QtWidgets import (QApplication, QComboBox, QSlider, QSpinBox, QVBoxLayout, QWidget)

from glass import Button, label, linear, painter, row
from hud import ANCHORS, DEFAULT, DEFAULT_SHADE, MIN_SHADE, SIZES, Lane, _layout, screen_key


class HudSample(QWidget):
    def __init__(self, hud):
        super().__init__()
        self.hud = hud
        self.pattern = 0
        self.setFixedHeight(94)
        self.setAccessibleName('悬浮窗预览')

    def set_pattern(self, pattern):
        self.pattern = pattern
        self.update()

    def paintEvent(self, event):
        p = painter(self)
        try:
            rect = QRectF(self.rect())
            clip = QPainterPath()
            clip.addRoundedRect(rect, 14, 14)
            p.setClipPath(clip)
            if self.pattern == 2:
                p.fillRect(rect, QColor('#f4f8ff'))
                for y in range(0, self.height(), 9):
                    for x in range(9 if y % 18 else 0, self.width(), 18):
                        p.fillRect(x, y, 9, 9, QColor('#6f87a3'))
            else:
                stops = ([(0, '#d3e8ff'), (.46, '#fcfdff'), (.84, '#d6e9ff'), (1, '#b7e9e8')]
                         if self.pattern == 0 else
                         [(0, '#101832'), (.46, '#050814'), (.84, '#16304c'), (1, '#0b2333')])
                p.fillRect(rect, linear(rect, stops, True))
                # A soft bend behind the lens makes transmission visible even
                # without switching to the high-frequency checkerboard.
                w, h = rect.width(), rect.height()
                fold = QPainterPath()
                fold.moveTo(w*.12, h)
                fold.cubicTo(w*.38, h*.77, w*.28, h*.24, w*.55, 0)
                fold.lineTo(w*.84, 0)
                fold.cubicTo(w*.56, h*.32, w*.73, h*.81, w*.42, h)
                fold.closeSubpath()
                tones = ([(0, '#93a9ceff'), (1, '#66aedfd9')] if self.pattern == 0 else
                         [(0, '#915272cb'), (1, '#754ba3b3')])
                p.fillPath(fold, linear(rect, tones, True))
            w, h = SIZES[self.hud.density]
            w = min(w, max(160, self.width()-24))
            p.translate((self.width()-w)/2, (self.height()-h)/2)
            sample = (Lane('left', True, '10.6', True),
                      Lane('right', self.hud.density != 'single', '6.0'))
            self.hud.draw(p, QSize(w, h), ('run', sample, '点击中'), preview=True)
        finally:
            p.end()


class HudOptions(QWidget):
    """Update the existing HUD, without showing it or acquiring input."""

    def __init__(self, hud):
        super().__init__()
        self.hud = hud
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(13)
        self.sample = HudSample(hud)
        layout.addWidget(self.sample)

        self.density = self._combo('布局', ['宽版', '紧凑', '单路优先'])
        self.pattern = self._combo('预览背景', ['浅色', '深色', '格纹'])
        self.pattern.currentIndexChanged.connect(self.sample.set_pattern)
        line = row(10)
        line.addWidget(label('布局'))
        line.addWidget(self.density, 1)
        line.addSpacing(12)
        line.addWidget(label('预览背景'))
        line.addWidget(self.pattern, 1)
        layout.addLayout(line)

        self.shade = QSlider(Qt.Horizontal)
        self.shade.setRange(MIN_SHADE, 100)
        self.shade.setAccessibleName('底色深浅')
        self.idle = Button(style='switch', height=36, tip='空闲淡化')
        self.idle.setFixedWidth(49)
        self.idle.setCheckable(True)
        line = row(10)
        line.addWidget(label('底色深浅'))
        line.addWidget(self.shade, 1)
        line.addSpacing(12)
        line.addWidget(label('空闲淡化'))
        line.addWidget(self.idle)
        layout.addLayout(line)

        self.display = self._combo('显示器', [])
        self.anchor = self._combo('靠边位置', ['自由', '左上', '右上', '左下', '右下'])
        self.margin = QSpinBox()
        self.margin.setRange(0, 160)
        self.margin.setAccessibleName('边距')
        self.margin.setMinimumHeight(32)
        self.margin.setMinimumWidth(68)
        self.margin.setKeyboardTracking(False)
        line = row(9)
        line.addWidget(label('位置'))
        line.addWidget(self.display, 1)
        line.addWidget(self.anchor, 1)
        line.addWidget(label('边距'))
        line.addWidget(self.margin)
        layout.addLayout(line)

        self.find = Button('找回位置', 'move', height=37)
        self.reset = Button('恢复默认', height=37)
        line = row()
        line.addWidget(self.find, 1)
        line.addWidget(self.reset, 1)
        layout.addLayout(line)
        layout.addStretch()
        self.density.currentIndexChanged.connect(self._density)
        self.shade.valueChanged.connect(self._shade)
        self.idle.toggled.connect(self._idle)
        self.display.currentIndexChanged.connect(self._display)
        self.anchor.activated.connect(self._anchor)
        self.margin.valueChanged.connect(self._margin)
        self.find.clicked.connect(self._find)
        self.reset.clicked.connect(self._reset)
        self.hud.options_changed.connect(self.sync)
        self.sync()

    @staticmethod
    def _combo(name, items):
        combo = QComboBox()
        combo.addItems(items)
        combo.setAccessibleName(name)
        combo.setMinimumHeight(32)
        return combo

    def sync(self):
        hud = self.hud
        screen = hud.target_screen()
        current = _layout(hud.geometry(), screen.availableGeometry())
        with (QSignalBlocker(self.density), QSignalBlocker(self.shade), QSignalBlocker(self.idle),
              QSignalBlocker(self.display), QSignalBlocker(self.anchor), QSignalBlocker(self.margin)):
            self.density.setCurrentIndex(tuple(SIZES).index(hud.density))
            self.shade.setValue(hud.shade)
            self.idle.setChecked(hud.idle_fade)
            self.display.clear()
            for i, item in enumerate(QApplication.screens()):
                self.display.addItem(f'屏幕 {i+1}', screen_key(item))
                self.display.setItemData(i, item.name(), Qt.ToolTipRole)
            self.display.setCurrentIndex(self.display.findData(screen_key(screen)))
            self.display.setEnabled(self.display.count() > 1)
            docked = current['dx'] == current['dy'] and current['dx'] <= self.margin.maximum()
            self.anchor.setCurrentIndex(1+ANCHORS.index(current['anchor']) if docked else 0)
            self.margin.setValue(current['dx'] if docked else hud.margin)
        self.sample.update()

    def _density(self, index):
        self.hud.set_density(tuple(SIZES)[index])

    def _shade(self, value):
        self.hud.shade = value
        self.hud.update()
        self.sample.update()

    def _idle(self, enabled):
        self.hud.apply_preferences(dict(idle_fade=enabled))

    def _display(self, index):
        for screen in QApplication.screens():
            if screen_key(screen) == self.display.itemData(index):
                self.hud.switch_screen(screen)
                break

    def _anchor(self, index):
        if index > 0:
            self.hud.place(ANCHORS[index-1], self.margin.value())
        else:
            self._find()

    def _margin(self, value):
        self.hud.place(margin=value)

    def _find(self):
        self.hud.recover(self.screen())

    def _reset(self):
        self.hud.apply_preferences(dict(density=DEFAULT, shade=DEFAULT_SHADE, margin=28, idle_fade=False))
        self.hud.resize(*SIZES[DEFAULT])
        self.hud.place('tr', 28)
