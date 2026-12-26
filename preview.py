"""A five-second rhythm preview. No input hooks, engine references or click sink."""
from bisect import bisect_right
from random import SystemRandom
from time import perf_counter

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainterPath, QPen
from PySide6.QtWidgets import QWidget

import glass
from click_engine import limits
from glass import ACCENTS, BUTTONS, INK, LEFT, MUTED, NAMES, box, color, font, icon, painter
from timing import preview_schedule, schedule as _schedule, validate_tasks


SECONDS = 5
RIGHT = Qt.AlignVCenter | Qt.AlignRight


class Preview(QWidget):
    finished = Signal()

    def __init__(self, channels, link_mode='independent', shared_limit=0):
        super().__init__()
        self.setFixedHeight(182)
        self.setMinimumWidth(320)
        self.setAccessibleName('双通道节奏预演，时长五秒')
        self._link_mode = link_mode
        self._shared_limit = shared_limit
        self._tasks = validate_tasks([ch.task for ch in channels], link_mode, shared_limit)
        self._tracks = tuple((ch.button, limits(*ch.rates), ch.mode) for ch in channels)
        self._seed = None
        self._times = ((), ())
        self._paths = None
        self._elapsed = 0.
        self._motion = False
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._advance)

    @property
    def running(self):
        return self._timer.isActive()

    def start(self, resample=True, comparison='current'):
        if comparison not in ('current', 'fixed', 'smooth'):
            raise ValueError('未知的预演节奏')
        if resample or self._seed is None:
            self._seed = SystemRandom().getrandbits(64)
        tracks = []
        for (_, rates, mode), task in zip(self._tracks, self._tasks):
            if comparison == 'fixed':
                midpoint = round(sum(rates) / 2, 2)
                rates = (midpoint, midpoint)
            elif comparison == 'smooth':
                mode = 'smooth'
            tracks.append((rates, mode, task))
        self._times = preview_schedule(tracks, self._link_mode, self._shared_limit,
                                       SECONDS, self._seed)
        self._paths = None
        self._elapsed = 0.
        self._motion = glass.motion_enabled()
        self._start = perf_counter()
        self._timer.start(16 if self._motion else 250)
        self.setAccessibleDescription('预演中')
        self.update()

    def _advance(self):
        if self.running:
            self._elapsed = min(SECONDS, perf_counter() - self._start)
            if self._elapsed >= SECONDS:
                self.stop()
            else:
                self.update()

    def _stats(self, i):
        times = self._times[i]
        n = bisect_right(times, self._elapsed)
        rate = f'{(n - 1) / (times[n - 1] - times[0]):.1f}' if n > 1 else '—'
        return f'{n} 次', f'{rate} CPS'

    def stop(self):
        if not self.running:
            return
        self._timer.stop()
        self._elapsed = min(SECONDS, perf_counter() - self._start)
        self.setAccessibleDescription('，'.join(
            f'通道{i+1} {NAMES[BUTTONS.index(button)]} {" ".join(self._stats(i))}'
            for i, (button, _, _) in enumerate(self._tracks)))
        self.update()
        self.finished.emit()

    def hideEvent(self, event):
        self.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        self._paths = None
        super().resizeEvent(event)

    def _pulses(self, times, width):
        # Build once per take and width. Only the reveal clip moves as time passes.
        path = QPainterPath()
        for t in times:
            x = t * width / SECONDS
            path.moveTo(x, -10)
            path.lineTo(x, 10)
        return path

    def paintEvent(self, event):
        p = painter(self)
        width = self.width() - 24
        if self._paths is None:
            self._paths = tuple(self._pulses(t, width) for t in self._times)
        x = self._elapsed * width / SECONDS
        for i, (button, _, _) in enumerate(self._tracks):
            ink = ACCENTS[i]
            count, rate = self._stats(i)
            p.save()
            p.translate(0, i * 78)
            icon(p, button, 12, 14, 19, ink)
            p.setFont(font(14, 600))
            p.setPen(color(INK))
            name = NAMES[BUTTONS.index(button)]
            p.drawText(QRectF(29, 0, 125, 28), LEFT, ('通道一', '通道二')[i] + ' · ' + name)
            p.setFont(font(14, 500))
            p.setPen(color(MUTED))
            p.drawText(QRectF(width-141, 0, 68, 28), RIGHT, count)
            p.setFont(font(16, 600, True))
            p.setPen(color(ink))
            p.drawText(QRectF(width-69, 0, 92, 28), RIGHT, rate)

            box(p, QRectF(0, 33, self.width(), 36), 11, color(ink, 14))
            p.translate(12, 51)
            pulse = QPen(color(ink), min(1.7, width / max(1, len(self._times[i])) * .55),
                         Qt.SolidLine, Qt.RoundCap)
            p.setOpacity(.22)
            p.strokePath(self._paths[i], pulse)
            p.setOpacity(1)
            p.setClipRect(QRectF(-2, -16, x+3, 32))
            p.strokePath(self._paths[i], pulse)
            p.setClipping(False)
            if self.running and self._motion:
                p.setPen(QPen(color(INK, 185), 1.35))
                p.drawLine(QPointF(x, -14), QPointF(x, 14))
            p.restore()

        p.setFont(font(13, 500, True))
        p.setPen(color(MUTED))
        for second in range(SECONDS+1):
            pos = 12 + width * second / SECONDS
            label = f'{second} s' if second in (0, SECONDS) else str(second)
            p.drawText(QRectF(pos-12, 152, 24, 24), Qt.AlignCenter, label)
        p.end()
