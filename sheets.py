"""Shared sheet window for secondary actions."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout
from glass import INK, RED, animation, backdrop, box, color, label, painter, row, tint, tool


class Sheet(QDialog):
    def __init__(self, owner, title, width=432):
        super().__init__(owner, Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setFixedWidth(width)
        self.entry = animation(self, self._enter, 155)
        self.entry.setStartValue(0.)
        self.entry.setEndValue(1.)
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

    def _enter(self, value):
        if self.isVisible() and hasattr(self, '_origin'):
            self.move(self._origin.x(), self._origin.y()+round((1-value)*6))
            self.setWindowOpacity(.86+.14*value)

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
