"""Defocus a modal's owner once, without sampling the desktop or another app."""
from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QPainterPath, QPixmap, QRegion
from PySide6.QtWidgets import QWidget

import glass
from shadows import paint_shadow

try:
    from PIL import Image, ImageFilter
except ImportError:
    Image = ImageFilter = None


def diffuse(image, sigma):
    """Blur opaque RGB pixels. The input already has an edge-safe backing."""
    if image.isNull():
        return QImage()
    if Image is not None:
        try:
            src = image.convertToFormat(QImage.Format_RGBA8888)
            size = (src.width(), src.height())
            frame = Image.frombytes('RGBA', size, bytes(src.constBits()))
            data = frame.filter(ImageFilter.GaussianBlur(sigma)).tobytes()
            return QImage(data, *size, QImage.Format_RGBA8888).copy()
        except (ValueError, MemoryError, OSError):
            pass
    # A small smooth mip also keeps an unbundled checkout usable without Pillow.
    divisor = max(2, round(sigma*1.6))
    low = image.scaled(max(1, image.width()//divisor), max(1, image.height()//divisor),
                       Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return low.scaled(image.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def capture(owner):
    # The perceived radius is in DIPs and stays the same across display scales.
    # Rendering at a bounded resolution also limits memory when maximized at 4K.
    scale = min(.66 if glass.QUALITY == 'fine' else .46,
                920/max(1, owner.width()), 720/max(1, owner.height()))
    image = QImage(owner.size()*scale, QImage.Format_ARGB32_Premultiplied)
    image.fill(glass.color('#152036' if glass.DARK else '#e2ecf8'))
    p = QPainter(image)
    try:
        p.scale(scale, scale)
        owner.render(p, QPoint(), QRegion(), QWidget.DrawWindowBackground | QWidget.DrawChildren)
    finally:
        p.end()
    return diffuse(image, max(2., scale*8.4))


class Frost(QWidget):
    """One reusable child per owner, including secondary sheets in nested flows."""
    def __init__(self, owner):
        super().__init__(owner)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self.hide()
        self.subject = None
        self.level = 0.
        self.departing = None
        self.image = self.texture = QImage()
        self.revision = 0
        self.fade = glass.animation(self, self._step, 175)
        self.fade.finished.connect(self._settled)
        self.pending = QTimer(self, singleShot=True)
        self.pending.timeout.connect(self.resample)
        owner.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Resize, QEvent.DevicePixelRatioChange):
            if self.subject is not None:
                self.setGeometry(obj.rect())
                self.invalidate()
            elif self.isVisible():
                # The old dialog frame no longer fits after switching to Mini.
                self.fade.stop()
                self._settled()
        return False

    def invalidate(self):
        if self.subject is not None:
            self.pending.start(0)

    def resample(self):
        if self.subject is None:
            return
        self.pending.stop()
        owner = self.parentWidget()
        self.setGeometry(owner.rect())
        self.hide()  # Never include the last blur in the next sample.
        if glass.SOLID or glass.QUALITY == 'flat':
            self.image = self.texture = QImage()
        else:
            self.image = capture(owner)
            # The pane itself diffuses light over a wider area. Keep lettering
            # and strong button silhouettes out of the foreground controls.
            low = self.image.scaledToWidth(max(1, self.image.width()//3), Qt.SmoothTransformation)
            self.texture = diffuse(low, max(1.5, 21*low.width()/max(1, self.width())))
        self.revision += 1
        self.show()
        self.raise_()
        self.update()
        self.subject.update()

    def present(self, subject):
        self.fade.stop()
        self.departing = None
        self.subject = subject
        self.resample()
        self._animate(1.)

    def dismiss(self, subject):
        if self.subject is subject:
            # Release the real modal immediately. For a fully contained
            # sheet, let its last frame leave with the blur without delaying
            # Escape, focus restoration, or a new dialog.
            rect = subject.geometry().translated(-self.parentWidget().geometry().topLeft())
            if (self.fade.duration() and self.isVisible() and self.level > .05
                    and self.rect().contains(rect) and not self.parentWidget().isMinimized()):
                self.departing = rect, subject.grab(), subject.windowOpacity(), self.level
            self.subject = None
            self.pending.stop()
            self._animate(0.)

    def _animate(self, target):
        self.fade.stop()
        if self.fade.duration() and self.isVisible() and abs(self.level-target) > .005:
            start = self.level
            self.fade.setCurrentTime(0)
            self.fade.setDuration(175 if target else 135)
            self.fade.setStartValue(start)
            self.fade.setEndValue(target)
            self.fade.start()
        else:
            self._step(target)
            self._settled()

    def _step(self, level):
        self.level = level
        self.update()

    def _settled(self):
        if self.subject is None:
            self.hide()
            self.image = self.texture = QImage()
            self.level = 0.
            self.departing = None

    def paintEvent(self, event):
        if not self.level:
            return
        p = glass.painter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        if hasattr(self.parentWidget(), 'veil'):
            r.adjust(1, 1, -1, -2)
            path.addRoundedRect(r, 26, 26)
        else:
            path.addRoundedRect(r, 23, 23)
        p.setClipPath(path)
        # Defocus first on entry and recover focus last on exit. This keeps
        # the two sets of text from competing midway through the transition.
        p.setOpacity(1.-(1.-self.level)**3)
        if not self.image.isNull():
            p.drawImage(QRectF(self.rect()), self.image)
            p.fillRect(r, glass.color('#030a18' if glass.DARK else '#233b5b',
                                     85 if glass.DARK else 42))
        else:
            p.fillRect(r, glass.color('#050914' if glass.DARK else '#25344c', 116))
        if self.departing:
            rect, frame, opacity, initial = self.departing
            t = min(1., self.level/initial)
            p.setOpacity(t*t*opacity)
            drift = min(self.height()-rect.bottom()-1, round(4*(1-t)))
            p.translate(rect.x(), rect.y()+drift)
            paint_shadow(p, QRectF(rect.translated(-rect.topLeft())).adjusted(2, 2, -2, -3),
                         26, 'dialog')
            p.drawPixmap(0, 0, frame)
        p.end()

    def sample(self, offset, size):
        """A diffuse, spatially aligned texture for the window above this veil."""
        if self.texture.isNull():
            return QPixmap()
        # Extend the edge colors when a sheet reaches past a small parent.
        tex = QPixmap(size)
        tex.fill(Qt.transparent)
        p = QPainter(tex)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        def sections(start, span, extent, pixels):
            a, b = max(0, min(span, -start)), max(0, min(span, extent-start))
            k = pixels / max(1, extent)
            return ((0, a, 0, 1), (a, b-a, (a+start)*k, (b-a)*k),
                    (b, span-b, pixels-1, 1))
        for x, w, sx, sw in sections(offset.x(), size.width(), self.width(), self.texture.width()):
            for y, h, sy, sh in sections(offset.y(), size.height(), self.height(), self.texture.height()):
                if w and h:
                    p.drawImage(QRectF(x, y, w, h), self.texture, QRectF(sx, sy, sw, sh))
        p.end()
        return tex


def present(subject):
    owner = subject.parentWidget()
    if owner is None:
        return None
    veil = getattr(owner, '_frost', None)
    if veil is None:
        owner._frost = veil = Frost(owner)
    veil.present(subject)
    return veil
