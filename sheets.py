"""Shared sheet window for secondary actions."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QDialog, QGraphicsOpacityEffect,
                               QStackedWidget, QVBoxLayout)

import frost
import glass
from shadows import WindowShadow
from glass import INK, RED, animation, backdrop, box, label, painter, row, tint, tool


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
        self.veil = self._film = self._film_key = None
        self.shadow = WindowShadow(self, 'dialog')

    def _material(self):
        scale = self.devicePixelRatioF()
        offset = self._origin - self.parentWidget().geometry().topLeft() if self.veil else None
        key = (self.size(), scale, glass.QUALITY, glass.DARK, glass.SOLID,
               self.veil.revision if self.veil else None, offset)
        if key == self._film_key:
            return self._film
        self._film_key = key
        film = self._film = QPixmap(self.size()*scale)
        film.setDevicePixelRatio(scale)
        film.fill(Qt.transparent)
        p = painter(film)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -3)
        texture = self.veil.sample(offset, self.size()) if self.veil else QPixmap()
        if texture.isNull() or glass.SOLID or glass.QUALITY == 'flat':
            backdrop(p, r, 26)
        else:
            if glass.QUALITY == 'fine':
                glass._surface(p, texture, QPointF(), r, 26)
            else:
                box(p, r, 26, QBrush(texture))
            # Apply alpha once to the completed lens. The individual
            # refraction bands overlap by a pixel at fractional scales.
            p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            p.fillRect(self.rect(), glass.color('white', 207))
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        tint(p, r, 26, 1.37)
        p.end()
        return film

    def paintEvent(self, event):
        p = painter(self)
        p.drawPixmap(0, 0, self._material())
        p.end()

    def hideEvent(self, e):
        self.entry.stop()
        if self.veil:
            self.veil.dismiss(self)
        self.veil = self._film = self._film_key = None
        super().hideEvent(e)

    def _enter(self, value):
        if self.isVisible() and hasattr(self, '_origin'):
            self.move(self._origin.x(), self._origin.y()+round((1-value)*9))
            self.setWindowOpacity(.04+.96*value**1.35)

    def showEvent(self, e):
        super().showEvent(e)
        self._origin = self.parentWidget().geometry().center()-self.rect().center()
        bounds = self.parentWidget().screen().availableGeometry()
        self._origin.setX(max(bounds.left(), min(self._origin.x(), bounds.right()-self.width()+1)))
        self._origin.setY(max(bounds.top(), min(self._origin.y(), bounds.bottom()-self.height()+1)))
        self.move(self._origin)
        if self.parentWidget().isVisible():
            self.veil = frost.present(self)
        if self.entry.duration() and QApplication.platformName() != 'offscreen':
            self._enter(0.)
            self.entry.start()
        else:
            self.setWindowOpacity(1.)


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
