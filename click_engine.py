"""Click timing and input state. No window system or input hooks required for tests."""
from collections import deque
from dataclasses import dataclass, field
import math
import queue
import sys
import threading
import time

from timing import Rhythm, TaskClock, validate_tasks


def limits(a, b):
    def bound(value, fallback):
        try:
            x = float(value)
            if math.isfinite(x):
                return min(100., max(1., round(x, 2)))
        except (TypeError, ValueError, OverflowError):
            pass
        return fallback
    return tuple(sorted((bound(a, 20.), bound(b, 30.))))


if sys.platform == 'win32':
    import ctypes as ct
    import _winapi
    from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR

    def _api(name, result, *types):
        fn = getattr(ct.windll.kernel32, name)
        fn.argtypes, fn.restype = types, result
        return fn

    _timer = _api('CreateWaitableTimerExW', HANDLE, ct.c_void_p, LPCWSTR, DWORD, DWORD)
    _arm = _api('SetWaitableTimer', BOOL, HANDLE, ct.POINTER(ct.c_longlong),
                ct.c_long, ct.c_void_p, ct.c_void_p, BOOL)
    _event = _api('CreateEventW', HANDLE, ct.c_void_p, BOOL, BOOL, LPCWSTR)
    _signal = _api('SetEvent', BOOL, HANDLE)


class Deadline:
    """One-shot cancellation. Never recycle a stop flag on a rapid re-press."""
    def __init__(self):
        self.stop = threading.Event()
        self.timer = self.wake = None
        if sys.platform == 'win32':
            # High-resolution waitable timer, no system-wide timeBeginPeriod.
            self.timer = _timer(None, None, 2, 0x1F0003)
            if self.timer:
                self.wake = _event(None, True, False, None)

    def cancel(self):
        self.stop.set()
        if self.wake:
            _signal(self.wake)

    def wait_until(self, deadline):
        remaining = deadline - time.perf_counter()
        if remaining <= 0 or self.stop.is_set():
            return not self.stop.is_set()
        if self.wake:
            due = ct.c_longlong(-max(1, round(remaining * 10_000_000)))
            if _arm(self.timer, ct.byref(due), 0, None, None, False):
                return _winapi.WaitForMultipleObjects([self.wake, self.timer], False,
                                                       _winapi.INFINITE) == 1
        return not self.stop.wait(remaining)

    def close(self):
        for handle in (self.timer, self.wake):
            if handle:
                _winapi.CloseHandle(handle)
        self.timer = self.wake = None


class _Hold(Deadline):
    """Each trigger press owns its cancellation handles, schedule and output order."""
    def __init__(self, task, owner, alternate, group):
        self.clock = TaskClock(task, time.perf_counter())
        self.toggle = task.get('trigger_mode') == 'toggle'
        self.order = (0, 1) if alternate else (owner,)
        self.group = group
        super().__init__()


@dataclass
class Channel:
    button: str
    trigger: dict | None = None
    rates: tuple = (20., 30.)
    mode: str = 'smooth'
    count: int = 0
    cps: float | None = None
    run: _Hold | None = None
    task: dict = field(default_factory=dict)
    run_count: int = 0
    stop_reason: str = ''
    started_at: float = 0.
    resting: bool = False
    delaying: bool = False


def identity(trigger):
    if not trigger:
        return None
    if trigger['kind'] == 'mouse':
        return 'mouse', trigger['button']
    if 'key' in trigger:
        return 'key', trigger['key']
    if 'vk' in trigger:
        return 'vk', trigger['vk']
    return 'char', trigger['char'].casefold()


class Engine:
    def __init__(self, click, output_allowed=None):
        self.click = click
        self.output_allowed = output_allowed
        self.output_block_reason = '指针在连点器内，已停止'
        self.channels = [Channel('left'), Channel('right')]
        self.link_mode = 'independent'
        self.shared_limit = self.shared_count = 0
        self._participants = set()
        self._group = 0
        self._latest = [None, None]
        self.master = None
        self.enabled = False
        self.blocked = False
        self.pause_reason = ''
        self.capture = None  # 0, 1, or 2 for master
        self.binding_conflict = None
        self.events = queue.SimpleQueue()
        self.lock = threading.RLock()
        self.held = {}  # Only bound physical keys, for auto-repeat and release.
        self._threads = set()
        self._output = threading.Lock()

    @property
    def waiting_release(self):
        with self.lock:
            return -1 in self.held.values()

    def clear_counts(self, index=None):
        """Reset session totals only. In-progress limits use separate counters."""
        with self.lock:
            for ch in self.channels if index is None else [self.channels[index]]:
                ch.count = 0

    def configure_tasks(self, tasks, link_mode='independent', shared_limit=0):
        clean = validate_tasks(tasks, link_mode, shared_limit)
        with self.lock:
            self.stop_all('配置变更')
            self.link_mode, self.shared_limit = link_mode, shared_limit
            self._participants.clear()
            self._group += 1
            self.shared_count = 0
            self._latest = [None, None]
            for ch, task in zip(self.channels, clean):
                ch.task = task
                ch.run_count = 0
                ch.started_at = 0.
                ch.stop_reason = ''

    def _stop(self, ch, reason='已停止'):
        run = ch.run
        if run:
            run.cancel()
        # An alternating pair shares one run. Never detach an unrelated hold.
        for i, lane in enumerate(self.channels):
            if lane is not ch and (not run or lane.run is not run):
                continue
            if run:
                lane.run = lane.cps = None
                lane.resting = lane.delaying = False
                lane.stop_reason = reason
            # A stale key-up must not cancel a new hold after rebinding.
            for token, index in self.held.items():
                if index == i:
                    self.held[token] = -1

    def stop_all(self, reason='已停止'):
        with self.lock:
            for ch in self.channels:
                self._stop(ch, reason)
            # Keep held keys latched until the corresponding physical release.

    def toggle(self):
        with self.lock:
            self.enabled = not self.enabled
            self.stop_all('已停用' if not self.enabled else '已停止')

    def suspend(self, blocked, reason=''):
        with self.lock:
            self.blocked = blocked
            self.pause_reason = (reason or '已暂停') if blocked else ''
            if blocked:
                self.stop_all('已暂停')

    def begin_capture(self, target):
        with self.lock:
            self.stop_all('已暂停')
            self.binding_conflict = None
            self.capture = target

    def cancel_capture(self):
        with self.lock:
            self.capture = None

    def bind(self, target, trigger):
        with self.lock:
            self.binding_conflict = None
            if trigger:
                for i, other in enumerate([c.trigger for c in self.channels] + [self.master]):
                    if i != target and identity(trigger) == identity(other):
                        self.binding_conflict = (target, i, trigger.copy())
                        return '这个按键已绑定' + ('总开关' if i == 2 else ('通道一', '通道二')[i])
                if self._output_conflict(target, trigger):
                    return '触发键和本通道的点击键不能相同'
            if target == 2:
                self.master = trigger
            else:
                self._stop(self.channels[target])
                self.channels[target].trigger = trigger
            return None

    def _output_conflict(self, target, trigger):
        if target == 2 or not trigger:
            return False
        button = trigger.get('button')
        return button == self.channels[target].button or (
            target == 0 and self.link_mode == 'alternate' and button == self.channels[1].button)

    def swap_binding(self, target, existing_index, trigger):
        """Revalidate the proposed move or exchange before changing any bindings."""
        with self.lock:
            if (target not in (0, 1, 2) or existing_index not in (0, 1, 2)
                    or target == existing_index or not trigger):
                return '无法交换按键'
            keys = [c.trigger for c in self.channels] + [self.master]
            if identity(keys[existing_index]) != identity(trigger):
                return '按键已变更，请重新绑定'
            keys[target], keys[existing_index] = keys[existing_index], keys[target]
            for i in (target, existing_index):
                if self._output_conflict(i, keys[i]):
                    return '触发键和本通道的点击键不能相同'
            self.stop_all('配置变更')
            self.channels[0].trigger, self.channels[1].trigger, self.master = keys
            self.binding_conflict = None
            return None

    def input(self, trigger, pressed, physical=None, over_ui=False):
        """Run on the hook threads. Never call GUI code or send input here."""
        key = identity(trigger)
        token = physical or key
        with self.lock:
            if not pressed:
                owner = self.held.pop(token, None)
                self._participants.discard(token)
                if owner in (0, 1):
                    lane = self.channels[owner]
                    if lane.run and not lane.run.toggle:
                        self._stop(lane, '已松开')
                return
            if key == ('key', 'esc'):
                if self.capture is not None:
                    self.capture = None
                    self.events.put(('cancel', '已取消绑定'))
                elif any(c.run for c in self.channels):
                    self.stop_all()
                    self.events.put(('stop', '已停止全部通道，请松开后重新按下'))
                return
            if token in self.held:
                return
            if self.capture is not None:
                target = self.capture
                self.held[token] = -1
                error = self.bind(target, trigger)
                self.capture = None
                self.events.put(('error' if error else 'bound',
                                 error or '已绑定 ' + trigger['label']))
                return
            if self.blocked or over_ui:
                # A repeat after resuming is still part of the suppressed press.
                # Latch only shortcuts, never unrelated keys typed during edits.
                if key == identity(self.master) or any(
                        key == identity(ch.trigger) for ch in self.channels):
                    self.held[token] = -1
                return
            if key == identity(self.master):
                self.held[token] = 2
                self.toggle()
                return
            for i, ch in enumerate(self.channels):
                if key != identity(ch.trigger):
                    continue
                # A system lock or device removal can clear the pressed-key
                # table without delivering the corresponding key-up events.
                self._participants.intersection_update(self.held)
                self.held[token] = -1
                if not self.enabled or (self.link_mode == 'alternate' and i == 1):
                    return
                if ch.run and ch.run.toggle:
                    self._stop(ch)
                elif not ch.run:
                    self._start(i, token)
                break

    def _start(self, i, token):
        ch = self.channels[i]
        if self._output_conflict(i, ch.trigger):
            self.events.put(('error', '触发键与点击键冲突，请重新绑定'))
            return
        # A toggle can outlive its physical key. Preserve the shared budget as
        # long as a lane is active or a participating key is still held.
        if not self._participants and not any(lane.run for lane in self.channels):
            self.shared_count = 0
            self._group += 1
        self._participants.add(token)
        if self.shared_limit and self.shared_count >= self.shared_limit:
            ch.stop_reason = '共享到限'
            return
        if self.link_mode == 'exclusive':
            self._stop(self.channels[1-i], '互斥停止')
        run = _Hold(ch.task, i, self.link_mode == 'alternate', self._group)
        self.held[token] = i
        for index in run.order:
            lane = self.channels[index]
            self._latest[index] = lane.run = run
            lane.run_count = 0
            lane.cps = None
            lane.started_at = run.clock.start
            lane.stop_reason = ''
            lane.resting = False
            lane.delaying = run.clock.delaying
        thread = threading.Thread(target=self._loop, args=(ch, run), daemon=True)
        self._threads.add(thread)
        try:
            thread.start()
        except RuntimeError as exc:
            self._threads.discard(thread)
            self._fail(ch, run, exc)
            run.close()

    def _fail(self, ch, run, exc):
        with self.lock:
            if ch.run is run:
                self.enabled = False
                self.stop_all('输出失败')
                self.events.put(('error', '点击已停止 · ' + str(exc)))

    def _output_once(self, ch, run, history):
        # The caller holds _output through completion, reserving the final shared
        # slot for this attempt. Never hold the state lock over either callback.
        if run.stop.is_set():
            return
        if self.output_allowed is not None and not self.output_allowed():
            with self.lock:
                if ch.run is run:
                    self.stop_all('窗口保护')
                    self.events.put(('error', self.output_block_reason))
            return
        with self.lock:
            if ch.run is not run or run.stop.is_set():
                return
            clock = run.clock
            at = time.perf_counter()
            # With a countdown the initial wait (including scheduler latency)
            # consumes none of the task. Preserve the fail-closed check for an
            # immediate press whose target lookup outlasted its time budget.
            if not clock.count and (clock.delaying or at < clock.cutoff):
                clock.begin(at)
                for j in run.order:
                    self.channels[j].started_at = at
                    self.channels[j].delaying = False
            reason = clock.reason(at)
            if reason:
                self._stop(ch, reason)
                return
            if self.shared_limit and self.shared_count >= self.shared_limit:
                self.stop_all('共享到限')
                return
            index = run.order[clock.count % len(run.order)]
            lane = self.channels[index]
            button = lane.button
            if clock.resting:
                for j in run.order:
                    self.channels[j].resting = False

        self.click(button)
        with self.lock:
            # A physical release can race a completed send. Always account for
            # success, but never transfer it to a newly started hold or quota.
            lane.count += 1
            if self._latest[index] is run:
                lane.run_count += 1
            if self._group != run.group:
                return
            self.shared_count += 1
            if ch.run is run:
                times = history[index]
                times.append(at)
                if len(times) > 1 and at > times[0]:
                    lane.cps = (len(times)-1) / (at-times[0])
                reason = clock.advance(ch.rates, ch.mode, at, time.perf_counter())
                if reason:
                    self._stop(ch, reason)
                elif clock.resting:
                    for j in run.order:
                        self.channels[j].resting = True
                        self.channels[j].cps = None
                        history[j].clear()
            if self.shared_limit and self.shared_count >= self.shared_limit:
                self.stop_all('共享到限')

    def _loop(self, ch, run):
        history = {i: deque(maxlen=9) for i in run.order}
        clock = run.clock
        try:
            while not run.stop.is_set():
                wake = min(clock.deadline, clock.cutoff)
                if not run.wait_until(wake):
                    break
                now = time.perf_counter()
                if now < wake:
                    continue
                if not clock.delaying and now >= clock.cutoff:
                    with self.lock:
                        if ch.run is run:
                            self._stop(ch, '时间到限')
                    break
                with self._output:
                    try:
                        self._output_once(ch, run, history)
                    except Exception as exc:
                        # Stop the waiting lane before releasing the output lock.
                        self._fail(ch, run, exc)
                        break
        except Exception as exc:
            self._fail(ch, run, exc)
        finally:
            with self.lock:
                if ch.run is run:
                    self._stop(ch)
                run.close()
                self._threads.discard(threading.current_thread())

    def shutdown(self):
        with self.lock:
            self.enabled = False
            self.blocked = True
            self.stop_all('已停用')
            threads = list(self._threads)
        for thread in threads:
            thread.join(.3)
