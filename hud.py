"""A click-through HUD with an independent, locally painted glass surface."""
from dataclasses import dataclass
import hashlib
import math
import time

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QFontMetricsF, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import QApplication, QWidget

import glass
from glass import BUTTONS, NAMES, _surface, animation, box, color, font, linear, painter


ACCENTS = ('#abd3ff', '#89e6db')
STATUS = {
    'off': ('未启用', '#cad5e3'),
    'ready': ('待命', '#b9d5ff'),
    'run': ('运行中', '#85e9c7'),
    'pause': ('暂停', '#ffce89'),
    'edit': ('编辑中', '#adeaff'),
    'error': ('失败', '#ffb9b6'),
    'done': ('已完成', '#93edce'),
    'wait': ('请松键', '#ffcc90'),
    'guard': ('窗口', '#ffcc90'),
}
LIMITS = {'次数到限', '时间到限', '共享到限', '分段完成'}
REASONS = {'次数到限': '已满', '时间到限': '到时', '共享到限': '合计', '分段完成': '完成',
           '输出失败': '失败', '互斥停止': '互斥', '窗口保护': '窗口', '休息': '休息'}
SIZES = {'dual': (378, 56), 'compact': (225, 46), 'single': (235, 52)}
ANCHORS = ('tl', 'tr', 'bl', 'br')


def _number(n, low, high, fallback):
    if type(n) not in (int, float) or isinstance(n, float) and not math.isfinite(n):
        return fallback
    return max(low, min(int(n), high))


def screen_key(screen):
    """Keep a local, opaque display key. No serial numbers in saved settings."""
    parts = (screen.manufacturer(), screen.model(), screen.serialNumber() or screen.name())
    return hashlib.sha256('\0'.join(parts).encode('utf-8')).hexdigest()[:16]


def _layout(geom, area):
    left, right = geom.left()-area.left(), area.right()-geom.right()
    top, bottom = geom.top()-area.top(), area.bottom()-geom.bottom()
    return dict(anchor=('t' if top <= bottom else 'b')+('l' if left <= right else 'r'),
                dx=max(0, min(left, right)), dy=max(0, min(top, bottom)),
                w=geom.width(), h=geom.height())


def _geometry(record, area):
    # QScreen.availableGeometry is in logical units, including on mixed-DPI systems.
    w = min(max(160, area.width()), record['w'])
    h = min(max(40, area.height()), record['h'])
    x = min(max(0, area.width()-w), record['dx'])
    y = min(max(0, area.height()-h), record['dy'])
    if record['anchor'][1] == 'r':
        x = max(0, area.width()-w-x)
    if record['anchor'][0] == 'b':
        y = max(0, area.height()-h-y)
    return QRect(area.x()+x, area.y()+y, w, h)


def _clean_layout(record):
    if not isinstance(record, dict) or record.get('anchor') not in ANCHORS:
        return None
    return dict(anchor=record['anchor'], dx=_number(record.get('dx'), 0, 65535, 28),
                dy=_number(record.get('dy'), 0, 65535, 28),
                w=_number(record.get('w'), 160, 900, 378), h=_number(record.get('h'), 40, 200, 56))


@dataclass(frozen=True)
class Lane:
    button: str
    running: bool
    rate: str
    bound: bool = False
    reason: str = ''
    remaining: str = ''
    progress: float | None = None


def _short_count(n):
    return str(n) if n < 10000 else f'{n//1000}k'


def _lane(ch, task, count, shared_limit, shared_count, now):
    running = ch.run is not None
    reason = getattr(ch, 'stop_reason', '')
    if running:
        reason = '休息' if getattr(ch, 'resting', False) else ''
    elif reason not in LIMITS and reason not in ('窗口保护', '输出失败', '互斥停止'):
        reason = ''
    progress = []
    parts = []
    clicks = task.get('max_clicks') or 0
    milliseconds = task.get('max_ms') or 0
    start = getattr(ch, 'started_at', 0.)
    if running:
        counts = []
        if clicks:
            counts.append(clicks-count)
            progress.append(count/clicks)
        if shared_limit:
            counts.append(shared_limit-shared_count)
            progress.append(shared_count/shared_limit)
        if counts:
            parts.append('余'+_short_count(max(0, min(counts)))+'次')
        if milliseconds and start:
            elapsed = max(0., (now-start)*1000)
            left = max(0, math.ceil((milliseconds-elapsed)/100))
            parts.append((f'{left/10:.1f}秒' if left < 1000 else f'{math.ceil(left/10)}秒'))
            progress.append(elapsed/milliseconds)
    elif reason in LIMITS:
        progress.append(1.)
        parts.append(_short_count(shared_count if reason == '共享到限' else count)+'次')
    return Lane(ch.button, running, _readout(ch.cps), bool(ch.trigger), reason,
                ' · '.join(parts), min(1., round(max(progress), 3)) if progress else None)


def _snapshot(engine, editing, now):
    with engine.lock:
        enabled, blocked = engine.enabled, engine.blocked
        pause = getattr(engine, 'pause_reason', '')
        waiting = getattr(engine, 'waiting_release', False)
        shared = getattr(engine, 'shared_count', 0)
        limit = getattr(engine, 'shared_limit', 0)
        alternate = getattr(engine, 'link_mode', '') == 'alternate'
        channels = tuple(_lane(c, getattr(engine.channels[0] if alternate else c, 'task', {}) or {},
                               shared if alternate else getattr(c, 'run_count', 0), limit, shared, now)
                         for c in engine.channels)
    reasons = {c.reason for c in channels}
    if editing:
        mode = 'edit'
    elif '输出失败' in reasons and not any(c.running for c in channels):
        mode = 'error'
    elif blocked and (enabled or '预演' in pause):
        mode = 'pause'
    elif not enabled:
        mode = 'off'
    elif any(c.running for c in channels):
        mode = 'run'
    elif '窗口保护' in reasons:
        mode = 'guard'
    elif reasons & LIMITS:
        mode = 'done'
    elif waiting:
        mode = 'wait'
    else:
        mode = 'ready'
    if mode == 'pause' and pause:
        title = next((s for s in ('预演', '录键', '设置', '调速', '方案', '编辑') if s in pause), '暂停')
    else:
        title = STATUS[mode][0]
    return mode, channels, title


def _visible_lanes(channels, density):
    if density == 'single':
        required = [i for i, c in enumerate(channels) if c.bound or c.running or c.reason]
        if len(required) < 2:
            return required or [0]
    return [0, 1]


def _readout(cps):
    if cps is None or not math.isfinite(cps) or cps <= 0:
        return '—'
    if cps >= 999.95:
        return '999+'
    return f'{cps:.1f}'


class Hud(QWidget):
    locked = Signal()
    options_changed = Signal()

    def __init__(self, engine):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setMinimumSize(160, 40)
        self.setMaximumSize(900, 200)
        self.resize(378, 56)
        area = QApplication.primaryScreen().availableGeometry()
        self.move(area.right()+1-self.width()-28, area.top()+28)
        self.engine = engine
        self.editing = False
        self.drag = None
        self._snap = [0, 0]
        self._glint = .35
        self._surface_key = None
        self.density = 'dual'
        self.shade = 89
        self.idle_fade = False
        self.margin = 28
        self._layouts = {}
        self._last_screen = screen_key(QApplication.primaryScreen())
        self._idle = QTimer(self, singleShot=True, interval=1500)
        self._idle.timeout.connect(self._dim)
        self._fade = animation(self, self._fade_frame, 210)
        self._dimmed = 0.
        self._light = self._target = (0., 0., 0.)
        self._transition = animation(self, self._frame)
        self.previous = None
        self.refresh()
        app = QApplication.instance()
        app.screenRemoved.connect(self._recover)
        app.screenAdded.connect(self._watch)
        for screen in app.screens():
            self._watch(screen)

    def _watch(self, screen):
        screen.availableGeometryChanged.connect(self._work_area_changed)
        self.options_changed.emit()

    def _work_area_changed(self, area):
        if self.drag is None and screen_key(self.sender()) == self._last_screen:
            current = self._layouts.get(self._last_screen)
            self.setGeometry(_geometry(current or _layout(self.geometry(), area), area))

    def target_screen(self):
        return QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()

    def _remember(self, screen=None):
        screen = screen or self.target_screen()
        self._last_screen = screen_key(screen)
        self._layouts[self._last_screen] = _layout(self.geometry(), screen.availableGeometry())

    def preferences(self):
        self._remember()
        return dict(density=self.density, shade=self.shade, idle_fade=self.idle_fade,
                    margin=self.margin, screen=self._last_screen,
                    layouts={key: dict(layout) for key, layout in self._layouts.items()})

    def apply_preferences(self, data):
        if not isinstance(data, dict):
            return
        if data.get('density') in tuple(SIZES):
            self.density = data['density']
        self.margin = _number(data.get('margin'), 0, 160, self.margin)
        self.shade = _number(data.get('shade'), 78, 100, self.shade)
        if isinstance(data.get('idle_fade'), bool):
            self.idle_fade = data['idle_fade']
        layouts = data.get('layouts')
        if isinstance(layouts, dict):
            self._layouts = {key: clean for key, record in list(layouts.items())[:32]
                             if isinstance(key, str) and len(key) == 16
                             and all(c in '0123456789abcdef' for c in key)
                             and (clean := _clean_layout(record))}
            screens = {screen_key(s): s for s in QApplication.screens()}
            key = data.get('screen')
            target = screens.get(key) if isinstance(key, str) else None
            if self._layouts:
                self.switch_screen(target or QApplication.primaryScreen(), remember=False)
        self._sync_idle()
        self.options_changed.emit()
        self.update()

    def switch_screen(self, screen, remember=True):
        if remember:
            self._remember()
        area = screen.availableGeometry()
        record = self._layouts.get(screen_key(screen))
        if not record:
            record = dict(anchor='tr', dx=self.margin, dy=self.margin,
                          w=self.width(), h=self.height())
        self.setGeometry(_geometry(record, area))
        self._remember(screen)
        self.options_changed.emit()

    def place(self, anchor=None, margin=None):
        screen = self.target_screen()
        area = screen.availableGeometry()
        record = _layout(self.geometry(), area)
        if anchor in ANCHORS:
            record['anchor'] = anchor
        self.margin = _number(margin, 0, 160, self.margin)
        record.update(dx=self.margin, dy=self.margin)
        self.setGeometry(_geometry(record, area))
        self._remember(screen)
        self.options_changed.emit()

    def recover(self, screen=None):
        screen = screen or QApplication.primaryScreen()
        area = screen.availableGeometry()
        self.resize(min(area.width(), self.width()), min(area.height(), self.height()))
        self.move(area.center()-self.rect().center())
        self._remember(screen)
        self.options_changed.emit()

    def set_density(self, density):
        if density == self.density or density not in SIZES:
            return
        screen = self.target_screen()
        area = screen.availableGeometry()
        record = _layout(self.geometry(), area)
        self.density = density
        record['w'], record['h'] = SIZES[density]
        self.setGeometry(_geometry(record, area))
        self._remember(screen)
        self.update()
        self.options_changed.emit()

    def _recover(self, removed):
        available = [s for s in QApplication.screens() if s != removed]
        if available and (self._last_screen == screen_key(removed) or not any(
                s.availableGeometry().contains(self.geometry().center()) for s in available)):
            self.drag = None
            self.switch_screen(available[0], remember=False)
        else:
            self.options_changed.emit()

    def edit(self, enabled):
        if self.editing == enabled:
            return
        self.editing, self.drag = enabled, None
        geom, visible = self.geometry(), self.isVisible()
        # Restore input transparency immediately, even while the rim is fading.
        self.setWindowFlag(Qt.WindowTransparentForInput, not enabled)
        self.setGeometry(geom)
        self.setCursor(Qt.SizeAllCursor if enabled else Qt.ArrowCursor)
        if visible:
            self.show()
        self.refresh()

    def _frame(self, progress):
        self._light = tuple(a + (b-a)*progress for a, b in zip(self._start, self._target))
        self.update()

    def _fade_frame(self, value):
        self._dimmed = value
        self.update()

    def _dim(self):
        if self.idle_fade and self.isVisible() and self.previous[0] in ('off', 'ready'):
            if self._fade.duration():
                self._fade.setStartValue(self._dimmed)
                self._fade.setEndValue(1.)
                self._fade.start()
            else:
                self._fade_frame(1.)

    def _sync_idle(self):
        self._idle.stop()
        self._fade.stop()
        self._dimmed = 0.
        if self.idle_fade and self.isVisible() and self.previous[0] in ('off', 'ready'):
            self._idle.start()

    def refresh(self):
        state = _snapshot(self.engine, self.editing, time.perf_counter())
        mode, channels, title = state
        if self.previous == state:
            return
        changed = self.previous is None or self.previous[0] != mode or self.previous[2] != title
        self.previous = state
        if changed:
            self.setAccessibleName('悬浮窗 · '+title)
            self._sync_idle()
        target = (float(self.editing), *(float(c.running and mode == 'run') for c in channels))
        if target != self._target:
            self._transition.stop()
            self._start, self._target = self._light, target
            if self.isVisible() and self._transition.duration():
                self._transition.setStartValue(0.)
                self._transition.setEndValue(1.)
                self._transition.start()
            else:
                self._light = target
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self._sync_idle()

    def hideEvent(self, event):
        self._transition.stop()
        self._idle.stop()
        self._fade.stop()
        self._light = self._target
        self.drag = None
        super().hideEvent(event)

    def _glass(self, r, radius, size, ratio, preview):
        # Cache the still layer at the screen's physical resolution. The HUD
        # composites normally over other apps without ever reading their pixels.
        key = size, ratio, self.shade
        if preview and getattr(self, '_sample_key', None) == key:
            return self._sample
        if not preview and key == self._surface_key:
            return self._surface
        source = QPixmap(size*ratio)
        source.setDevicePixelRatio(ratio)
        p = painter(source)
        rect = QRectF(0, 0, size.width(), size.height())
        p.fillRect(rect, linear(r, [(0, '#263e59'), (.36, '#14263d'),
                   (.68, '#11243b'), (1, '#1c3e4b')], True))
        # Two quiet bands of light give the curved edge something to refract.
        w, h = r.width(), r.height()
        for x, tint in ((.08, '#b6d8ff'), (.84, '#9eefef')):
            arc = QPainterPath(QPointF(w*(x-.2), h*1.25))
            arc.cubicTo(w*x, h*.78, w*(x-.03), h*.25, w*(x+.25), -h*.25)
            for width, alpha in ((h*.41, 6), (h*.18, 6), (.9, 12)):
                p.strokePath(arc, QPen(color(tint, alpha), width))
        p.end()
        film = QPixmap(source.size())
        film.setDevicePixelRatio(ratio)
        film.fill(Qt.transparent)
        p = painter(film)
        p.save()
        _surface(p, source, QPointF(), r, radius)
        # Attenuate the completed texture once. Fractional-DPI bevel samples
        # overlap, so applying opacity per band leaves a visible inner seam.
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.fillRect(rect, color('white', 255*self.shade/100))
        p.restore()
        rim = linear(r, [(0, '#a7f5fcff'), (.28, '#68b6d6ff'), (.6, '#30517593'),
                         (1, '#92bdedeb')], True)
        box(p, r, radius, Qt.NoBrush, rim, .9)
        # Both reflections share one thin curved lip. The middle stays quiet.
        inner = r.adjusted(.8, .8, -.8, -.8)
        sheen = linear(r, [(0, '#4de0efff'), (.045, '#15e0efff'), (.19, '#00e0efff'),
                           (.77, '#00b2d9ff'), (.94, '#08b2d9ff'), (1, '#2ab2d9ff')])
        box(p, inner, radius-.8, sheen)
        p.end()
        if preview:
            self._sample, self._sample_key = film, key
        else:
            self._surface, self._surface_key = film, key
        return film

    @staticmethod
    def _indicator(p, mode, cx, cy, scale):
        p.save()
        p.translate(cx, cy)
        p.scale(scale, scale)
        ink = QColor(STATUS[mode][1])
        p.setPen(Qt.NoPen)
        p.setBrush(ink)
        if mode == 'edit':
            for x in (-2.2, 2.2):
                for y in (-4, 0, 4):
                    p.drawEllipse(QPointF(x, y), 1.15, 1.15)
        elif mode in ('pause', 'guard'):
            for x in (-3.8, 1.2):
                p.drawRoundedRect(QRectF(x, -4.8, 2.6, 9.6), .9, .9)
        elif mode == 'error':
            p.drawRoundedRect(QRectF(-1.35, -5, 2.7, 6.8), 1., 1.)
            p.drawEllipse(QPointF(0, 4.4), 1.4, 1.4)
        elif mode == 'done':
            p.setPen(QPen(ink, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolyline([QPointF(-4.6, 0), QPointF(-1.3, 3.3), QPointF(5, -3.4)])
        elif mode == 'wait':
            p.setPen(QPen(ink, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(QPointF(0, 4), QPointF(0, -4))
            p.drawPolyline([QPointF(-4, 0), QPointF(0, -4), QPointF(4, 0)])
        elif mode == 'off':
            p.drawRoundedRect(QRectF(-4, -4, 8, 8), 2., 2.)
        elif mode == 'ready':
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(ink, 1.6))
            p.drawEllipse(QPointF(), 4.1, 4.1)
        else:
            p.drawEllipse(QPointF(), 4.5, 4.5)
        p.restore()

    def paintEvent(self, event):
        p = painter(self)
        try:
            self.draw(p, self.size(), self.previous)
        finally:
            p.end()

    def draw(self, p, size, state, preview=False):
        w, h = size.width(), size.height()
        r = QRectF(1., 1., w-2, h-2)
        radius = min(h*.405, w*.12, 54.)
        dim = 0. if preview else self._dimmed
        p.save()
        if glass.SOLID:
            # Keep the whole interior opaque even at idle. The shade slider
            # controls luminance and idle mode softens the ink instead.
            base = QColor('#101827').lighter(100+2*(100-self.shade))
            box(p, r, radius, base, QColor('#657b94'))
        else:
            p.setOpacity(1-dim*.15)
            if glass.QUALITY == 'fine':
                p.drawPixmap(0, 0, self._glass(r, radius, size, p.device().devicePixelRatioF(), preview))
            else:
                box(p, r, radius, color('#14263d', 255*self.shade/100), color('#b6d6ff', 115))
        p.restore()
        p.save()
        if glass.SOLID:
            p.setOpacity(1-dim*.16)
        mode, channels, caption = state
        visible = _visible_lanes(channels, self.density)
        single = len(visible) == 1
        tiny = w < 230 and not single
        title = w >= (190 if single else 294) and self.density != 'compact'
        units = w >= (222 if single else 350) and self.density != 'compact'
        reference = 364 if units else 294 if title else 223 if not tiny else 170
        if single:
            reference = 230
        scale = max(1., min(w/reference, h/51))
        mid = h*.5
        left = (79 if title else 26)*scale
        span = (w-left-7*scale)/len(visible)
        self._indicator(p, mode, (17 if title else 14)*scale, mid, scale)
        if title:
            p.setFont(font(round(13*scale), 500))
            p.setPen(QColor('#f0f6ff'))
            p.drawText(QRectF(24*scale, 0, left-30*scale, h), Qt.AlignCenter, caption)

        same = not single and channels[0].button == channels[1].button
        label_font = font(round((12 if tiny else 14)*scale), 500)
        details = any(c.remaining for c in channels) and mode in ('run', 'done', 'wait')
        rate_size = 14 if tiny else 18
        if details and h < 49:
            rate_size = min(15, rate_size)
        value_font = font(round(rate_size*scale), 600, True)
        unit_font = font(round(12*scale), 500, True)
        unit_width = QFontMetricsF(unit_font).horizontalAdvance('CPS')+2 if units else 0
        label_width = QFontMetricsF(label_font).horizontalAdvance('左' if tiny else '左键')+2
        if same:
            label_width = QFontMetricsF(label_font).horizontalAdvance('2 左')+2
        gap = (4 if tiny else 7)*scale
        metrics = QFontMetricsF(value_font)
        value_width = min(metrics.horizontalAdvance('100.0')+2,
                          span-label_width-unit_width-gap*(2+int(units)))
        group = label_width+gap+value_width+(unit_width+gap if units else 0)
        for column, i in enumerate(visible):
            lane = channels[i]
            edge = left+column*span
            p.setPen(QPen(color('white', 43), 1.))
            p.drawLine(QPointF(edge, mid-10*scale), QPointF(edge, mid+10*scale))
            x = edge+(span-group)*.5
            accent = ACCENTS[i]
            strength = 1. if preview else self._light[i+1]
            if strength and not glass.SOLID and glass.QUALITY == 'fine':
                start = edge+span*.13*(1-strength)
                shine = QLinearGradient(start, 0, min(w-radius, edge+span), 0)
                for pos, opacity in ((0, 0), (.48, 154), (1, 0)):
                    shine.setColorAt(pos, color(accent, opacity*strength))
                p.fillRect(QRectF(edge, 1, span, 1.25), QBrush(shine))
            name = NAMES[BUTTONS.index(lane.button)]
            label = f'{i+1} {name[0]}' if same else name[0] if tiny else name
            more = lane.remaining if details else ''
            show_reason = lane.reason and mode not in ('edit', 'pause', 'off')
            if show_reason and lane.reason in LIMITS and span > 115*scale:
                more = ''
            offset = (8 if h >= 48 else 7)*scale if more else 0.
            p.setFont(label_font)
            p.setPen(QColor(accent))
            p.drawText(QRectF(x, -offset, label_width, h), Qt.AlignCenter, label)
            x += label_width+gap
            if show_reason:
                short = REASONS[lane.reason]
                reason = (short+' '+lane.remaining if lane.reason in LIMITS and not more
                          else lane.reason)
                width = edge+span-x-gap*.5
                if QFontMetricsF(label_font).horizontalAdvance(reason) > width:
                    reason = short
                p.setPen(QColor('#ffb8b3' if lane.reason == '输出失败' else '#f2f8ff'))
                p.drawText(QRectF(x, -offset, width, h), Qt.AlignCenter, reason)
            else:
                number = lane.rate if lane.running and mode == 'run' else '—'
                p.setFont(value_font)
                if '.' in number and metrics.horizontalAdvance(number) > value_width:
                    number = f'{float(number):.0f}'
                if metrics.horizontalAdvance(number) > value_width:
                    fitted = max(10, int(value_font.pixelSize()*value_width/metrics.horizontalAdvance(number)))
                    p.setFont(font(fitted, 600, True))
                p.setPen(QColor('white' if number != '—' else '#bcc9d8'))
                p.drawText(QRectF(x, -offset, value_width, h), Qt.AlignCenter, number)
            if units and not show_reason:
                p.setFont(unit_font)
                p.setPen(QColor('#c1d1e3'))
                p.drawText(QRectF(x+value_width+gap, -offset, unit_width, h), Qt.AlignCenter, 'CPS')
            if more:
                detail_font = font(round((11 if h < 48 else 12)*scale), 500)
                mf = QFontMetricsF(detail_font)
                if mf.horizontalAdvance(more) > span-6*scale:
                    more = more.split(' · ')[0]
                p.setFont(detail_font)
                p.setPen(QColor('#dce8f7'))
                p.drawText(QRectF(edge, (10 if h >= 48 else 7)*scale, span, h), Qt.AlignCenter, more)
            if lane.progress is not None and details:
                track = QRectF(edge+span*.17, h-5*scale, span*.66, 1.6*scale)
                box(p, track, scale*.8, color(accent, 52))
                if lane.progress:
                    track.setWidth(track.width()*lane.progress)
                    box(p, track, scale*.8, QColor(accent))

        if not preview and self._light[0] and not glass.SOLID and glass.QUALITY == 'fine':
            gleam = QLinearGradient((self._glint-.28)*w, 0, (self._glint+.28)*w, 0)
            for pos, tint, alpha in ((0, '#89d9ff', 148), (.5, '#e1fbff', 249),
                                     (1, '#89d9ff', 148)):
                gleam.setColorAt(pos, color(tint, alpha*self._light[0]))
            box(p, r, radius, Qt.NoBrush, QBrush(gleam), 1.5)
        if not preview and self.editing:
            # Grips stay visible from the first frame. Only the rim animates.
            inset = min(17, radius*.32+5)
            p.setPen(QPen(QColor('#325776'), 1))
            p.setBrush(QColor('#dff8ff'))
            for x in (inset, w-inset):
                p.drawEllipse(QPointF(x, h-inset*.72), 3.6, 3.6)
        p.restore()

    def _edge(self, pos):
        if pos.y() >= self.height()-min(25, self.height()*.45):
            if pos.x() <= 25:
                return -1
            if pos.x() >= self.width()-25:
                return 1
        return 0

    def mousePressEvent(self, event):
        if self.editing and event.button() == Qt.LeftButton:
            self._remember()
            self._snap = [0, 0]
            self.drag = self._edge(event.position()), event.globalPosition().toPoint(), self.geometry()

    def _snap_axis(self, axis, coord, first, last):
        # Hysteresis prevents a one-pixel oscillation along a work area edge.
        side = -1 if abs(coord-first) <= abs(coord-last) else 1
        target = first if side == -1 else last
        if last >= first and abs(coord-target) <= (20 if self._snap[axis] == side else 12):
            self._snap[axis] = side
            return target
        self._snap[axis] = 0
        return coord

    def mouseMoveEvent(self, event):
        if not self.editing:
            return
        pointer = event.globalPosition().toPoint()
        screen = QApplication.screenAt(pointer)
        if self._transition.duration():
            if self.drag and screen:
                area = screen.availableGeometry()
                self._glint = (pointer.x()-area.left())/max(1, area.width())
            else:
                self._glint = event.position().x()/self.width()
            self.update()
        if self.drag is None:
            self.setCursor({0: Qt.SizeAllCursor, -1: Qt.SizeBDiagCursor,
                            1: Qt.SizeFDiagCursor}[self._edge(event.position())])
            return
        side, start, geom = self.drag
        delta = pointer-start
        if side:
            w = max(self.minimumWidth(), min(self.maximumWidth(), geom.width()+delta.x()*side))
            h = max(self.minimumHeight(), min(self.maximumHeight(), geom.height()+delta.y()))
            self.setGeometry(geom.x()+(geom.width()-w if side < 0 else 0), geom.y(), w, h)
            return
        pos = geom.topLeft()+delta
        if screen and not event.modifiers() & Qt.ShiftModifier:
            area = screen.availableGeometry()
            pos = QPoint(self._snap_axis(0, pos.x(), area.left(), area.right()+1-self.width()),
                         self._snap_axis(1, pos.y(), area.top(), area.bottom()+1-self.height()))
        else:
            self._snap = [0, 0]
        self.move(pos)

    def mouseDoubleClickEvent(self, event):
        if self.editing and event.button() == Qt.LeftButton:
            self.locked.emit()

    def mouseReleaseEvent(self, event):
        if self.drag:
            screen = QApplication.screenAt(event.globalPosition().toPoint()) or self.target_screen()
            area = screen.availableGeometry()
            pos = self.geometry()
            # Keep a resized HUD reachable, including hosts where a very small
            # virtual display is narrower than the requested widget.
            self.move(max(area.left(), min(pos.x(), area.right()+1-pos.width())),
                      max(area.top(), min(pos.y(), area.bottom()+1-pos.height())))
            self._remember(screen)
            self.options_changed.emit()
        self.drag = None
