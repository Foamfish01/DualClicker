"""Local diagnostics. The benchmark has its own engine and no system input adapter."""
from math import ceil
from pathlib import Path
from queue import Empty, SimpleQueue
from tempfile import NamedTemporaryFile
import threading
from time import perf_counter

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (QFileDialog, QGridLayout, QMenu, QPlainTextEdit, QSizePolicy,
                               QVBoxLayout, QWidget)

import glass
from click_engine import Engine
from glass import BLUE, INK, MUTED, RED, TEXT, Button, Range, label, row
from sheets import Sheet


def _p95(samples):
    return sorted(samples)[ceil(len(samples) * .95) - 1] if samples else None


def _ms(value):
    return '—' if value is None else f'{value:.3f} ms'


class _Trial:
    """Worker owns all timing threads. No worker ever calls a Qt or owner method."""

    def __init__(self, seconds=1.15):
        self.seconds = seconds
        self.cancel = threading.Event()
        self.draw = threading.Event()
        self.results = SimpleQueue()

    def start(self):
        threading.Thread(target=self._run, daemon=True, name='local-timing-check').start()

    def _measure(self):
        marks = {'left': [], 'right': []}
        sim = Engine(lambda key: marks[key].append(perf_counter()))
        try:
            for index, name in enumerate(('x1', 'x2')):
                sim.channels[index].rates = (50., 50.)
                sim.bind(index, dict(kind='mouse', button=name, label=name))
            sim.toggle()
            for lane in sim.channels:
                sim.input(lane.trigger, True)
            self.cancel.wait(self.seconds)
            start = perf_counter()
            sim.stop_all()
            stop_ms = 1000 * (perf_counter() - start)
        finally:
            sim.shutdown()
        errors = [abs((b - a) * 1000 - 20) for series in marks.values()
                  for a, b in zip(series, series[1:])]
        if not errors or not sim.events.empty():
            raise RuntimeError('模拟输出不足')
        return _p95(errors), stop_ms

    def _run(self):
        try:
            idle = self._measure()
            if self.cancel.is_set():
                return
            self.draw.set()
            loaded = self._measure()
            self.results.put((idle, loaded))
        except Exception:
            self.results.put(None)
        finally:
            self.draw.clear()


def _save_text(path, text):
    path = Path(path)
    if path.suffix.lower() != '.txt':
        raise ValueError('请使用 .txt 文件名')
    temp = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                prefix='diagnostics-', suffix='.tmp', delete=False) as f:
            temp = Path(f.name)
            f.write(text)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


class Diagnostics(QWidget):
    """An embeddable settings page. Only the explicit report allowlist leaves this view."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self._trial = None
        self._elapsed = []
        self._result = None
        self._timer = QTimer(self, interval=16)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._poll)
        self._sample = Range(glass.BRIGHTS[0])
        self._sample.setParent(self)
        self._sample.hide()
        self._sample.resize(300, 34)
        stack = QVBoxLayout(self)
        stack.setContentsMargins(2, 2, 2, 2)
        stack.setSpacing(11)
        bar = row()
        self.stats = label('', 15, 600, INK)
        bar.addWidget(self.stats, 1)
        self.clear = Button('清零', style='mode', height=32)
        self.clear.setFixedWidth(64)
        self.clear.clicked.connect(self._clear_menu)
        bar.addWidget(self.clear)
        stack.addLayout(bar)
        meta = QGridLayout()
        meta.setHorizontalSpacing(15)
        meta.setVerticalSpacing(8)
        self.info = []
        for i, title in enumerate(('绘制', '输入', '配置', '保存')):
            meta.addWidget(label(title, 14, 500, MUTED), i, 0)
            text = label('', 14, 500, TEXT)
            text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            text.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
            meta.addWidget(text, i, 1)
            self.info.append(text)
        meta.setColumnStretch(1, 1)
        stack.addLayout(meta)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(5)
        for j, heading in enumerate(('双路各 50 CPS', '空载', '绘制滑杆时')):
            self.grid.addWidget(label(heading, 14, 600, INK), 0, j)
        self.cells = []
        for i, title in enumerate(('间隔误差 P95', '停止调用', '离屏绘制 P95'), 1):
            self.grid.addWidget(label(title, 14, 500, MUTED), i, 0)
            for j in (1, 2):
                cell = label('—', 14, 500, TEXT, True)
                self.grid.addWidget(cell, i, j)
                self.cells.append(cell)
        for i in range(3):
            self.grid.setColumnStretch(i, 1)
        stack.addLayout(self.grid)
        self.error = label('', 14, 500, RED)
        self.error.hide()
        stack.addWidget(self.error)
        actions = row()
        self.run = Button('模拟对照', 'play', 'main', 40)
        self.run.clicked.connect(self.toggle)
        self.export = Button('预览与导出', 'save')
        self.export.clicked.connect(self.preview)
        actions.addWidget(self.run, 1)
        actions.addWidget(self.export, 1)
        stack.addLayout(actions)
        stack.addStretch()
        self.refresh()

    def _details(self):
        level = {'fine': '精细', 'balanced': '均衡', 'flat': '兼容'}[glass.QUALITY]
        theme = '深色' if glass.DARK else '浅色'
        motion = '低动态' if glass.REDUCED or not glass.motion_enabled() else '标准动效'
        hooks = getattr(self.owner, 'hooks', None)
        adapter = '模拟输入' if getattr(self.owner, 'test', False) else '未连接'
        if hooks:
            ready = all(getattr(getattr(hooks, key, None), 'is_alive', lambda: False)()
                        for key in ('keyboard', 'mouse'))
            adapter = 'pynput · 键盘与鼠标已连接' if ready else 'pynput · 监听异常'
        return f'QPainter · {level} · {theme} · {motion}', adapter

    def refresh(self):
        with self.owner.engine.lock:
            a, b = (c.count for c in self.owner.engine.channels)
        self.stats.setText(f'通道一　{a:,} 次　　 通道二　{b:,} 次')
        self.clear.setEnabled(bool(a or b))
        data = (*self._details(), str(self.owner.home),
                str(getattr(self.owner, 'save_result', '') or '本次尚未保存'))
        for i, (field, text) in enumerate(zip(self.info, data)):
            field.setText(field.fontMetrics().elidedText(
                text, Qt.ElideMiddle if i == 2 else Qt.ElideRight, max(120, self.width() - 67)))
            field.setToolTip(text)
            field.setAccessibleName(text)

    def _clear_menu(self):
        menu = QMenu(self)
        for name, index in [('仅通道一', 0), ('仅通道二', 1), ('全部清零', None)]:
            menu.addAction(name, lambda _=False, i=index: self.clear_count(i))
        menu.exec(self.clear.mapToGlobal(self.clear.rect().bottomLeft()))
        menu.deleteLater()

    def clear_count(self, index):
        self.owner.engine.clear_counts(index)
        self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.refresh()

    def hideEvent(self, e):
        self.stop()
        super().hideEvent(e)

    def toggle(self):
        if self._trial:
            self.stop()
        else:
            self.start()

    def start(self, seconds=1.15):
        if self._trial:
            return
        self.error.hide()
        self._elapsed = []
        self._result = None
        self._tested = self._details()[0]
        for cell in self.cells:
            cell.setText('—')
        self.run.symbol = 'stop'
        self.run.setText('停止模拟')
        self.export.setEnabled(False)
        scale = self.devicePixelRatioF()
        self._image = QImage(self._sample.size() * scale, QImage.Format_ARGB32_Premultiplied)
        self._image.setDevicePixelRatio(scale)
        self._image.fill(Qt.transparent)
        self._sample.render(self._image)  # Warm the remap cache before timing.
        self._trial = _Trial(seconds)
        self._trial.start()
        self._timer.start()

    def stop(self):
        if self._trial is not None:
            self._trial.cancel.set()
            self._trial = None
        self._timer.stop()
        self.run.symbol = 'play'
        self.run.setText('模拟对照')
        self.export.setEnabled(True)

    def _poll(self):
        trial = self._trial
        if trial is None:
            return
        try:
            values = trial.results.get_nowait()
        except Empty:
            if trial.draw.is_set():
                i = len(self._elapsed) % 64
                start = perf_counter()
                self._sample.values = (5 + i, 10 + i)
                self._sample.render(self._image)
                self._elapsed.append(1000 * (perf_counter() - start))
            return
        self.stop()
        if not values or not self._elapsed:
            self.error.setText('未取得足够样本，请重试')
            self.error.show()
            return
        idle, loaded = values
        self._result = (idle[0], loaded[0], idle[1], loaded[1], None, _p95(self._elapsed))
        for cell, duration in zip(self.cells, self._result):
            cell.setText(_ms(duration))

    def report(self):
        # Construct a fresh allowlist. Paths, status strings, counts, names, key
        # bindings and host identifiers never come from a serialized user model.
        renderer, adapter = self._details()
        lines = ['DualClicker 本地诊断', renderer, adapter]
        if self._result:
            i, j, s, t, _, draw = map(_ms, self._result)
            lines += ['', '模拟双路各 50 CPS，空载 / 离屏绘制滑杆',
                      self._tested, f'间隔绝对误差 P95　{i} / {j}',
                      f'停止调用耗时　{s} / {t}', f'滑杆离屏绘制 P95　{draw}',
                      f'绘制样本　{len(self._elapsed)} 帧']
        return '\n'.join(lines)

    def preview(self):
        dlg = Sheet(self.window(), '导出预览', 456)
        editor = QPlainTextEdit(self.report())
        editor.setAccessibleName('可编辑的诊断报告')
        editor.setMinimumHeight(240)
        dlg.stack.addWidget(editor)
        error = label('', 14, 500, RED)
        error.setWordWrap(True)
        error.hide()
        dlg.stack.addWidget(error)
        save = Button('另存为文本', 'save', 'main')
        dlg.stack.addWidget(save)

        def save_text():
            target, _ = QFileDialog.getSaveFileName(dlg, '另存为文本', 'DualClicker-report.txt',
                                                     '文本文件 (*.txt)')
            if target:
                try:
                    _save_text(target, editor.toPlainText())
                except (OSError, ValueError) as exc:
                    error.setText(str(exc))
                    error.show()
                    dlg.adjustSize()
                    return
                dlg.accept()

        editor.textChanged.connect(lambda: save.setEnabled(bool(editor.toPlainText().strip())))
        save.clicked.connect(save_text)
        dlg.exec()
