"""Session-only pick point. Moving the mouse overrides a fixed-position run."""
from ctypes import byref, wintypes as wt
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QDialog

import targets


def cursor():
    p = wt.POINT()
    if targets._win and targets._win.cursor(byref(p)):
        return (p.x, p.y)
    return None


def window_at(point):
    win = targets._win
    if not win or point is None:
        return None
    handle = win.at_point(wt.POINT(*point))
    pid = targets._pid(handle)
    if not pid:
        return None
    root = win.root(handle, 2)  # GA_ROOT
    bounds = wt.RECT()
    if not root or not win.rect(root, byref(bounds)):
        return None
    return (root, pid, handle, bounds.left, bounds.top, bounds.right, bounds.bottom)


class FixedPoint:
    def __init__(self, xy, target):
        if not xy or not target:
            raise ValueError('请选择其他应用中的位置')
        self.xy = xy
        self.target = target
        self._runs = ()

    def allows(self, runs, app):
        """The caller serialises checks before output. Reposition only at start."""
        if not runs or not targets._win or window_at(self.xy) != self.target:
            return False
        root, pid = self.target[:2]
        current = cursor()
        origin = window_at(current)
        if (not origin or origin[:2] != (root, pid) or targets._win.foreground() != root
                or not targets.allowed(app)):
            return False
        if current != self.xy:
            if any(run in self._runs for run in runs):
                return False
            if (targets._win.foreground() != root or window_at(self.xy) != self.target
                    or cursor() != current or not targets._win.move(*self.xy)):
                return False
        self._runs = runs
        return (targets.allowed(app) and window_at(self.xy) == self.target
                and targets._win.foreground() == root and cursor() == self.xy)


class Picker(QDialog):
    """A full-screen modal surface consumes the selection click, including release."""
    def __init__(self, owner):
        super().__init__(owner, Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setWindowTitle('选择点击位置')
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.CrossCursor)
        self.setGeometry(QApplication.primaryScreen().virtualGeometry())
        self.xy = None

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(12, 26, 46, 38))
        p.end()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.xy = cursor()
            self.accept()
        else:
            self.reject()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.reject()


def pick(owner):
    overlay = Picker(owner)
    try:
        if not overlay.exec() or not overlay.xy:
            return None
        overlay.hide()
        return FixedPoint(overlay.xy, window_at(overlay.xy))
    finally:
        overlay.deleteLater()
