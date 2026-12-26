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


ACCENTS = ('#d4eaff', '#befcef')
STATUS = {
    'unbound': ('未绑定', '#dee6f2'),
    'off': ('已关闭', '#dee6f2'),
    'ready': ('待命', '#cae4ff'),
    'run': ('点击中', '#90f6d1'),
    'delay': ('倒计时', '#cae4ff'),
    'rest': ('休息中', '#cae4ff'),
    'pause': ('已暂停', '#ffe5b8'),
    'edit': ('编辑中', '#adeaff'),
    'error': ('已失败', '#ffdddc'),
    'done': ('已完成', '#93edce'),
    'wait': ('请松键', '#ffe5b8'),
    'guard': ('已拦截', '#ffe5b8'),
}
LIMITS = {'次数到限', '时间到限', '共享到限', '分段完成'}
REASONS = {'次数到限': '已满', '时间到限': '到时', '共享到限': '合计', '分段完成': '完成',
           '输出失败': '失败', '互斥停止': '互斥', '窗口保护': '窗口', '休息': '休息',
           '倒计时': '等待'}
SIZES = {'dual': (378, 56), 'compact': (246, 40), 'single': (184, 40)}
DEFAULT = 'compact'
MIN_SHADE, DEFAULT_SHADE = 61, 67
_ORIGINAL = dict(anchor='tr', dx=28, dy=28, w=378, h=56)
_IDLE = ('off', 'ready', 'unbound')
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
                w=_number(record.get('w'), 160, 900, SIZES[DEFAULT][0]),
                h=_number(record.get('h'), 40, 200, SIZES[DEFAULT][1]))


@dataclass(frozen=True)
class Lane:
    button: str
    running: bool
    rate: str
    bound: bool = False
    reason: str = ''
    remaining: str = ''
    progress: float | None = None
    key: str = ''


def _short_count(n):
    return str(n) if n < 10000 else f'{n//1000}k'


def _trigger_label(trigger):
    if not trigger:
        return ''
    key = trigger.get('label') or str(trigger.get('key') or trigger.get('char') or '').upper()
    return {'Backspace': '退格', 'Enter': '回车', 'Space': '空格', 'PageDown': '下翻页',
            'PageUp': '上翻页'}.get(key, key.removeprefix('鼠标'))


def _lane(ch, owner, count, shared_limit, shared_count, now):
    task = getattr(owner, 'task', {}) or {}
    running = ch.run is not None
    reason = getattr(ch, 'stop_reason', '')
    if running:
        reason = ('倒计时' if getattr(ch, 'delaying', False) else
                  '休息' if getattr(ch, 'resting', False) else '')
    elif reason not in LIMITS and reason not in ('窗口保护', '输出失败', '互斥停止'):
        reason = ''
    progress = []
    parts = []
    clicks = task.get('max_clicks') or 0
    milliseconds = task.get('max_ms') or 0
    start = getattr(ch, 'started_at', 0.)
    if running and reason != '倒计时':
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
    return Lane(ch.button, running, _readout(ch.cps), bool(owner.trigger), reason,
                ' · '.join(parts), min(1., round(max(progress), 3)) if progress else None,
                _trigger_label(owner.trigger))


def _snapshot(engine, editing, now):
    with engine.lock:
        enabled, blocked = engine.enabled, engine.blocked
        pause = getattr(engine, 'pause_reason', '')
        waiting = getattr(engine, 'waiting_release', False)
        shared = getattr(engine, 'shared_count', 0)
        limit = getattr(engine, 'shared_limit', 0)
        alternate = getattr(engine, 'link_mode', '') == 'alternate'
        channels = tuple(_lane(c, engine.channels[0] if alternate else c,
                               shared if alternate else getattr(c, 'run_count', 0), limit, shared, now)
                         for c in engine.channels)
    reasons = {c.reason for c in channels if c.reason}
    live = [c for c in channels if c.running]
    if editing:
        mode = 'edit'
    elif '输出失败' in reasons and not live:
        mode = 'error'
    elif blocked and (enabled or '预演' in pause):
        mode = 'pause'
    elif not live and not reasons and not waiting and not any(c.bound for c in channels):
        mode = 'unbound'
    elif not enabled:
        mode = 'off'
    elif live:
        mode = ('run' if any(not c.reason for c in live) else
                'delay' if any(c.reason == '倒计时' for c in live) else 'rest')
    elif '窗口保护' in reasons:
        mode = 'guard'
    elif reasons & LIMITS:
        mode = 'done'
    elif waiting:
        mode = 'wait'
    else:
        mode = 'ready'
    title = '预演中' if mode == 'pause' and '预演' in pause else STATUS[mode][0]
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
        self.resize(*SIZES[DEFAULT])
        area = QApplication.primaryScreen().availableGeometry()
        self.move(area.right()+1-self.width()-28, area.top()+28)
        self.engine = engine
        self.editing = False
        self.drag = None
        self._glint = self._aim = .35
        self._follow = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self._follow.timeout.connect(self._track_light)
        self._surface_key = None
        self.density = DEFAULT
        self.shade = DEFAULT_SHADE
        self.idle_fade = False
        self.margin = 28
        self._layouts = {}
        self._last_screen = screen_key(QApplication.primaryScreen())
        self._idle = QTimer(self, singleShot=True, interval=1500)
        self._idle.timeout.connect(self._dim)
        self._fade = animation(self, self._fade_frame, 210)
        self._dimmed = 0.
        self._light = self._target = (0., 0., 0.)
        self._transition = animation(self, self._frame, 190)
        self._revealed = 1.
        self._entrance = animation(self, self._show_frame, 165)
        self._changing_flags = False
        self._pause_reason = ''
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
        return dict(layout_version=3, density=self.density, shade=self.shade, idle_fade=self.idle_fade,
                    margin=self.margin, screen=self._last_screen,
                    layouts={key: dict(layout) for key, layout in self._layouts.items()})

    def apply_preferences(self, data):
        if data is None:
            data = {}
        if not isinstance(data, dict):
            return
        if data.get('density') in tuple(SIZES):
            self.density = data['density']
        self.margin = _number(data.get('margin'), 0, 160, self.margin)
        # Older full records always included the previous factory shade. Keep
        # explicit slider edits, including a newly selected 89, on round trips.
        shade = data.get('shade')
        if shade == 89 and 'layouts' in data and data.get('layout_version', 1) in (1, 2):
            shade = DEFAULT_SHADE
        self.shade = _number(shade, MIN_SHADE, 100, self.shade)
        if isinstance(data.get('idle_fade'), bool):
            self.idle_fade = data['idle_fade']
        layouts = data.get('layouts')
        # Only migrate an untouched old default. A moved/resized HUD, including
        # one with the old size, remains exactly where the user left it.
        legacy = ('layout_version' not in data and data.get('density', 'dual') == 'dual'
                  and self.margin == 28)
        if isinstance(layouts, dict):
            self._layouts = {key: clean for key, record in list(layouts.items())[:32]
                             if isinstance(key, str) and len(key) == 16
                             and all(c in '0123456789abcdef' for c in key)
                             and (clean := _clean_layout(record))}
            screens = {screen_key(s): s for s in QApplication.screens()}
            key = data.get('screen')
            target = screens.get(key) if isinstance(key, str) else None
            if self._layouts:
                if legacy and all(r == _ORIGINAL for r in self._layouts.values()):
                    self.density = DEFAULT
                    for record in self._layouts.values():
                        record['w'], record['h'] = SIZES[DEFAULT]
                self.switch_screen(target or QApplication.primaryScreen(), remember=False)
        elif legacy and not data:
            area = self.target_screen().availableGeometry()
            if _layout(self.geometry(), area) == _ORIGINAL:
                self.density = DEFAULT
                w, h = SIZES[DEFAULT]
                self.setGeometry(_geometry(dict(_ORIGINAL, w=w, h=h), area))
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
        self._changing_flags = True
        try:
            self.setWindowFlag(Qt.WindowTransparentForInput, not enabled)
            self.setGeometry(geom)
            self.setCursor(Qt.SizeAllCursor if enabled else Qt.ArrowCursor)
            if visible:
                self.show()
        finally:
            self._changing_flags = False
        self.refresh()

    def _frame(self, progress):
        self._light = tuple(a + (b-a)*progress for a, b in zip(self._start, self._target))
        self.update()

    def _track_light(self):
        delta = self._aim-self._glint
        if abs(delta) < .001 or not self._transition.duration() or not self.editing:
            self._follow.stop()
            self._glint = self._aim
        else:
            self._glint += delta*.34
        self.update()

    def _fade_frame(self, value):
        self._dimmed = value
        self.update()

    def _show_frame(self, value):
        self._revealed = value
        self.update()

    def _dim(self):
        if self.idle_fade and self.isVisible() and self.previous[0] in _IDLE:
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
        if self.idle_fade and self.isVisible() and self.previous[0] in _IDLE:
            self._idle.start()

    def refresh(self):
        state = _snapshot(self.engine, self.editing, time.perf_counter())
        mode, channels, title = state
        reason = getattr(self.engine, 'pause_reason', '') if mode == 'pause' else ''
        if self.previous == state and reason == self._pause_reason:
            return
        changed = (self.previous is None or self.previous[0] != mode or self.previous[2] != title
                   or reason != self._pause_reason)
        self.previous = state
        self._pause_reason = reason
        if changed:
            self.setAccessibleName('悬浮窗 · '+title+(' · '+reason if reason and reason != title else ''))
            self._sync_idle()
        target = (float(self.editing), *(float(c.running and not c.reason and mode == 'run')
                                         for c in channels))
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
        if not self._changing_flags and self._entrance.duration() and not glass.SOLID:
            self._revealed = .38
            self._entrance.setStartValue(self._revealed)
            self._entrance.setEndValue(1.)
            self._entrance.start()

    def hideEvent(self, event):
        self._transition.stop()
        self._follow.stop()
        self._entrance.stop()
        self._revealed = 1.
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
        p.fillRect(rect, linear(r, [(0, '#091627'), (.38, '#070e19'),
                                   (.66, '#060e17'), (1, '#061720')], True))
        # Refract only our synthetic, diffuse environment. The actual background
        # comes through the alpha channel without sampling the desktop.
        w, h = r.width(), r.height()
        glass.halo(p, .16*w, -.38*h, h, '#97baff', 26)
        glass.halo(p, .88*w, 1.35*h, h, '#69e8dd', 25)
        for x, tint in ((.11, '#c3dbff'), (.76, '#a2ede6')):
            arc = QPainterPath(QPointF(w*(x-.20), h*1.32))
            arc.cubicTo(w*x, h*.8, w*(x-.02), h*.2, w*(x+.24), -h*.22)
            reflection = linear(r, [(0, color(tint, 44)), (.27, color(tint, 0)),
                                    (.72, color(tint, 0)), (1, color(tint, 29))])
            p.strokePath(arc, QPen(reflection, max(1., h*.10)))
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
        # A thin, clearer perimeter and a consistent smoke density behind text.
        alpha = 255*self.shade/100
        edge = min(.17, 6/h)
        mask = linear(r, [(0, color('white', alpha*.55)), (edge*.4, color('white', alpha*.88)),
                          (edge, color('white', alpha)), (1-edge, color('white', alpha)),
                          (1-edge*.4, color('white', alpha*.91)), (1, color('white', alpha*.64))])
        p.fillRect(rect, mask)
        p.restore()
        rim = linear(r, [(0, '#86e2efff'), (.25, '#47aac6ef'), (.58, '#2795acbc'),
                         (1, '#71aff0e5')], True)
        box(p, r, radius, Qt.NoBrush, rim, .8)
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
        elif mode in ('pause', 'guard', 'rest'):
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
        elif mode in ('off', 'unbound'):
            p.drawRoundedRect(QRectF(-4, -4, 8, 8), 2., 2.)
        elif mode in ('ready', 'delay'):
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(ink, 1.6))
            p.drawEllipse(QPointF(), 4.1, 4.1)
            if mode == 'delay':
                p.drawPolyline([QPointF(0, -2.2), QPointF(), QPointF(2.2, .4)])
        else:
            p.drawEllipse(QPointF(), 4.5, 4.5)
        p.restore()

    def paintEvent(self, event):
        p = painter(self)
        try:
            if not glass.SOLID:
                p.setOpacity(self._revealed)
            self.draw(p, self.size(), self.previous)
        finally:
            p.end()

    def draw(self, p, size, state, preview=False):
        w, h = size.width(), size.height()
        r = QRectF(1., 1., w-2, h-2)
        radius = min(h*.405, w*.12, 54.)
        dim = 0. if preview else self._dimmed
        fade = min(.15, max(.03, (self.shade-62)/100))
        transmission = 1-dim*fade
        # A lighter tint at the clear end of the slider keeps small text
        # distinct over a white page. No knowledge of the desktop is needed.
        lift = 0. if glass.SOLID else min(.88, max(0., (DEFAULT_SHADE-self.shade*transmission)*.135))

        def ink(tint):
            return glass.blend(tint, '#ffffff', lift) if lift else QColor(tint)

        p.save()
        if glass.SOLID:
            # Keep the whole interior opaque even at idle. The shade slider
            # controls luminance and idle mode softens the ink instead.
            base = QColor('#101827').lighter(100+2*(100-self.shade))
            box(p, r, radius, base, QColor('#657b94'))
        else:
            p.setOpacity(p.opacity()*transmission)
            if glass.QUALITY == 'fine':
                p.drawPixmap(0, 0, self._glass(r, radius, size, p.device().devicePixelRatioF(), preview))
            else:
                box(p, r, radius, color('#08131f', 255*self.shade/100), color('#c4dcef', 77), .8)
        p.restore()
        p.save()
        if glass.SOLID:
            p.setOpacity(p.opacity()*(1-dim*.16))
        mode, channels, caption = state
        visible = _visible_lanes(channels, self.density)
        single = len(visible) == 1
        # Scale continuously. Available lane width determines what fits, even
        # while dragging a preset through a much smaller or larger size.
        scale = max(1., min(w/(230 if single else 364), h/52))
        mid = h*.5
        narrow = not single and w < 198
        left = (48 if narrow else 68)*scale
        if (mode == 'pause' and self._pause_reason and caption != self._pause_reason
                and w >= 340*scale and not preview):
            full = caption+' · '+self._pause_reason
            advance = QFontMetricsF(font(round(13*scale))).horizontalAdvance(full)
            if advance <= 119*scale:
                left, caption = advance+32*scale, full
        span = (w-left-4*scale)/len(visible)
        tiny = span < 78*scale
        units = span >= 132*scale
        start = (3 if narrow else 19)*scale
        if not narrow:
            self._indicator(p, mode, 13*scale, mid, scale*.82)
        p.setFont(font(round((12 if narrow else 13)*scale), 500))
        p.setPen(ink(STATUS[mode][1] if mode in ('pause', 'error', 'guard', 'wait') else '#f2f7ff'))
        p.drawText(QRectF(start, 0, left-start-3*scale, h), Qt.AlignCenter, caption)

        same = not single and channels[0].button == channels[1].button
        label_font = font(round((12 if tiny else 13 if not units else 14)*scale), 500)
        details = any(c.remaining for c in channels) and mode in ('run', 'rest', 'done', 'wait')
        rate_size = 14 if tiny else 16 if not units else 18
        if details and h < 49:
            rate_size = min(14, rate_size)
        value_font = font(round(rate_size*scale), 600, True)
        unit_font = font(round(12*scale), 500, True)
        gap = (3 if tiny else 6)*scale
        value_ideal = QFontMetricsF(value_font).horizontalAdvance('100.0')+2
        for column, i in enumerate(visible):
            lane = channels[i]
            edge = left+column*span
            p.setPen(QPen(color('white', 39), 1.))
            p.drawLine(QPointF(edge, mid-8*scale), QPointF(edge, mid+8*scale))
            accent = ACCENTS[i]
            strength = float(lane.running and not lane.reason) if preview else self._light[i+1]
            name = NAMES[BUTTONS.index(lane.button)]
            label = f'{i+1}{name[0]}' if same else name[0] if tiny else name
            label_width = QFontMetricsF(label_font).horizontalAdvance(label)+1
            more = lane.remaining if details else ''
            show_reason = lane.reason and mode not in ('edit', 'pause', 'off', 'unbound')
            if show_reason and lane.reason in LIMITS and span > 115*scale:
                more = ''
            active = lane.running and mode == 'run' and not show_reason
            show_unit = active and units and lane.rate != '—'
            unit_width = QFontMetricsF(unit_font).horizontalAdvance('CPS')+2 if show_unit else 0
            suffix = unit_width+gap if show_unit else 0
            room = span-label_width-gap-suffix-(7 if tiny else 11)*scale
            value_width = min(value_ideal, room)
            if show_reason or not active and lane.key:
                value_width = min(room, max(value_ideal, 68*scale))
            group = label_width+gap+value_width+suffix
            x = edge+(span-group)*.5
            offset = (8 if h >= 48 else 7)*scale if more else 0.
            p.setFont(label_font)
            p.setPen(ink(glass.blend(accent, '#f8fcff', strength*.24)))
            p.drawText(QRectF(x, -offset, label_width, h), Qt.AlignCenter, label)
            x += label_width+gap
            if show_reason:
                short = REASONS[lane.reason]
                text = short+' '+lane.remaining if lane.reason in LIMITS and not more else lane.reason
                if QFontMetricsF(label_font).horizontalAdvance(text) > value_width:
                    text = short
                p.setPen(ink('#ffdddc' if lane.reason == '输出失败' else '#f2f8ff'))
                face = label_font
            else:
                text = lane.rate if active else lane.key or '—'
                face = value_font if active else label_font
                p.setPen(ink('white' if active else '#edf4fc' if lane.key else '#cad8e7'))
            metrics = QFontMetricsF(face)
            if active and text.endswith('.0') and metrics.horizontalAdvance(text) > value_width:
                text = text[:-2]
            if metrics.horizontalAdvance(text) > value_width:
                fitted = max(11, int(face.pixelSize()*value_width/metrics.horizontalAdvance(text)))
                face = font(fitted, 600 if active else 500)
                if active:
                    width = QFontMetricsF(face).horizontalAdvance(text)
                    if width > value_width:
                        face.setStretch(max(60, int(value_width/width*100)))
                elif not show_reason:
                    text = QFontMetricsF(face).elidedText(text, Qt.ElideMiddle, int(value_width))
            p.setFont(face)
            p.drawText(QRectF(x, -offset, value_width, h), Qt.AlignCenter, text)
            if show_unit:
                p.setFont(unit_font)
                p.setPen(ink('#e2edf9'))
                p.drawText(QRectF(x+value_width+gap, -offset, unit_width, h), Qt.AlignCenter, 'CPS')
            if more:
                detail_font = font(round((11 if h < 48 else 12)*scale), 500)
                mf = QFontMetricsF(detail_font)
                if mf.horizontalAdvance(more) > span-6*scale:
                    more = more.split(' · ')[0]
                p.setFont(detail_font)
                p.setPen(ink('#edf5ff'))
                if mf.horizontalAdvance(more) <= span-4*scale:
                    p.drawText(QRectF(edge, (10 if h >= 48 else 8)*scale, span, h), Qt.AlignCenter, more)
            if lane.progress is not None and details:
                track = QRectF(edge+span*.17, h-5*scale, span*.66, 1.6*scale)
                box(p, track, scale*.8, color(accent, 52))
                if lane.progress:
                    track.setWidth(track.width()*lane.progress)
                    box(p, track, scale*.8, QColor(accent))

        if not preview and self._light[0] and not glass.SOLID and glass.QUALITY == 'fine':
            gleam = QLinearGradient((self._glint-.28)*w, 0, (self._glint+.28)*w, 0)
            for pos, tint, alpha in ((0, '#89d9ff', 36), (.5, '#e1fbff', 138),
                                     (1, '#89d9ff', 36)):
                gleam.setColorAt(pos, color(tint, alpha*self._light[0]))
            box(p, r, radius, Qt.NoBrush, QBrush(gleam), 1.15)
        if not preview and self.editing:
            inset = min(15, radius*.37+5)
            p.setPen(QPen(QColor('#c0e6ff'), 1.7, Qt.SolidLine, Qt.RoundCap))
            for x, side in ((inset, 1), (w-inset, -1)):
                p.drawLine(QPointF(x-2.5*side, h-inset+1), QPointF(x+2.5*side, h-inset+6))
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
            self.drag = self._edge(event.position()), event.globalPosition().toPoint(), self.geometry()

    @staticmethod
    def _snap_axis(coord, first, last):
        # Ease into the last few pixels without a jump when entering or leaving.
        side = -1 if abs(coord-first) <= abs(coord-last) else 1
        target = first if side == -1 else last
        distance = abs(coord-target)
        if last >= first and distance <= 20:
            t = max(0., (distance-6)/14)
            return target+round((coord-target)*t*t*(3-2*t))
        return coord

    def mouseMoveEvent(self, event):
        if not self.editing:
            return
        pointer = event.globalPosition().toPoint()
        screen = QApplication.screenAt(pointer)
        if self._transition.duration() and not glass.SOLID and glass.QUALITY == 'fine':
            if self.drag and screen:
                area = screen.availableGeometry()
                aim = (pointer.x()-area.left())/max(1, area.width())
            else:
                aim = event.position().x()/self.width()
            self._aim = min(1., max(0., aim))
            if not self._follow.isActive() and abs(self._aim-self._glint) >= .001:
                self._follow.start()
        if self.drag is None:
            self.setCursor({0: Qt.SizeAllCursor, -1: Qt.SizeBDiagCursor,
                            1: Qt.SizeFDiagCursor}[self._edge(event.position())])
            return
        side, start, geom = self.drag
        delta = pointer-start
        if side:
            w = max(self.minimumWidth(), min(self.maximumWidth(), geom.width()+delta.x()*side))
            h = max(self.minimumHeight(), min(self.maximumHeight(), geom.height()+delta.y()))
            if w != self.width():
                self.density = 'single' if w < 198 else 'compact' if w < 336 else 'dual'
            self.setGeometry(geom.x()+(geom.width()-w if side < 0 else 0), geom.y(), w, h)
            return
        pos = geom.topLeft()+delta
        if screen and not event.modifiers() & Qt.ShiftModifier:
            area = screen.availableGeometry()
            pos = QPoint(self._snap_axis(pos.x(), area.left(), area.right()+1-self.width()),
                         self._snap_axis(pos.y(), area.top(), area.bottom()+1-self.height()))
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
