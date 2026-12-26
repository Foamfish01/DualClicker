"""Shared sheet window for secondary actions."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtWidgets import (QApplication, QDialog, QGraphicsOpacityEffect,
                               QStackedWidget, QVBoxLayout)
from glass import INK, RED, animation, backdrop, box, color, label, painter, row, tint, tool


class Sheet(QDialog):
    def __init__(self, owner, title, width=432):
        super().__init__(owner, Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setFixedWidth(width)
        self.entry = animation(self, self._enter, 188)
        self.entry.setStartValue(0.)
        self.entry.setEndValue(1.)
        self.stack = QVBoxLayout(self)
        self.stack.setContentsMargins(27, 24, 27, 26)
        self.stack.setSpacing(13)
        self.heading = top = row()
        self.title = label(title, 19, 700, INK)
        top.addWidget(self.title)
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

    def _enter(self, value):
        if self.isVisible() and hasattr(self, '_origin'):
            self.move(self._origin.x(), self._origin.y()+round((1-value)*9))
            self.setWindowOpacity(.68+.32*value)

    def showEvent(self, e):
        super().showEvent(e)
        self._origin = self.parentWidget().geometry().center()-self.rect().center()
        bounds = self.parentWidget().screen().availableGeometry()
        self._origin.setX(max(bounds.left(), min(self._origin.x(), bounds.right()-self.width()+1)))
        self._origin.setY(max(bounds.top(), min(self._origin.y(), bounds.bottom()-self.height()+1)))
        self.move(self._origin)
        if self.entry.duration() and QApplication.platformName() != 'offscreen':
            self._enter(0.)
            self.entry.start()


class PageStack(QStackedWidget):
    """Slide only the entering page, without rasterizing or scaling its text."""
    def __init__(self):
        super().__init__()
        self.active = None
        self.slide = animation(self, self._step, 184)
        self.slide.setStartValue(0.)
        self.slide.setEndValue(1.)
        self.slide.finished.connect(self._finish)

    def setCurrentIndex(self, index):
        previous = self.currentIndex()
        if index == previous:
            return
        self._finish()
        super().setCurrentIndex(index)
        if self.isVisible() and self.slide.duration() and self.currentWidget():
            self.active = self.currentWidget()
            self.fade = QGraphicsOpacityEffect(self.active)
            self.active.setGraphicsEffect(self.fade)
            self.direction = -1 if index == self.count()-1 else 1
            self._step(0.)
            self.slide.start()

    def _step(self, t):
        if self.active:
            self.active.move(round(self.direction*14*(1-t)), 0)
            self.fade.setOpacity(.25+.75*t)

    def _finish(self):
        self.slide.stop()
        if self.active:
            self.active.move(0, 0)
            self.active.setGraphicsEffect(None)
            self.active = None
            self.fade = None
