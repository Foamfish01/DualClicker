"""Click timing and input state. No window system or input hooks required for tests."""
from collections import deque
from dataclasses import dataclass
import math
import queue
import random
import sys
import threading
import time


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


class Rhythm:
    """Each hold has an independent stream. Correlation is in click index, not time."""
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.z = self.rng.gauss(0, 1)

    def sample(self, low, high, mode='smooth'):
        if low == high:
            return low
        if mode == 'uniform':
            return self.rng.uniform(low, high)
        # A stationary normal process with lag-one correlation 0.8.
        self.z = .8 * self.z + .6 * self.rng.gauss(0, 1)
        u = .5 * (1 + math.erf(self.z / math.sqrt(2)))
        # Weight per-click samples by rate. This cancels the extra time spent
        # at slow speeds, so E[interval] = 2 / (low + high), before OS jitter.
        return math.sqrt(low * low + u * (high * high - low * low))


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


@dataclass
class Channel:
    button: str
    trigger: dict | None = None
    rates: tuple = (20., 30.)
    mode: str = 'smooth'
    count: int = 0
    cps: float | None = None
    run: Deadline | None = None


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
    def __init__(self, click):
        self.click = click
        self.channels = [Channel('left'), Channel('right')]
        self.master = None
        self.enabled = False
        self.blocked = False
        self.capture = None  # 0, 1, or 2 for master
        self.events = queue.SimpleQueue()
        self.lock = threading.RLock()
        self.held = {}  # Only bound physical keys, for auto-repeat and release.
        self._threads = set()
        self._output = threading.Lock()

    def _stop(self, ch):
        if ch.run:
            ch.run.cancel()
            ch.run = None
            ch.cps = None
        # An old held key must not retain ownership of a rebound channel.
        owner = 0 if ch is self.channels[0] else 1
        for token, index in self.held.items():
            if index == owner:
                self.held[token] = -1

    def stop_all(self):
        with self.lock:
            for ch in self.channels:
                self._stop(ch)
            # Keep held keys latched until the corresponding physical release.

    def toggle(self):
        with self.lock:
            self.enabled = not self.enabled
            self.stop_all()

    def suspend(self, blocked):
        with self.lock:
            self.blocked = blocked
            if blocked:
                self.stop_all()

    def begin_capture(self, target):
        with self.lock:
            self.stop_all()
            self.capture = target

    def cancel_capture(self):
        with self.lock:
            self.capture = None

    def bind(self, target, trigger):
        with self.lock:
            if trigger:
                for i, other in enumerate([c.trigger for c in self.channels] + [self.master]):
                    if i != target and identity(trigger) == identity(other):
                        return '这个按键已绑定' + ('总开关' if i == 2 else ('通道一', '通道二')[i])
                if target != 2 and trigger.get('button') == self.channels[target].button:
                    return '触发键和本通道的点击键不能相同'
            if target == 2:
                self.master = trigger
            else:
                self._stop(self.channels[target])
                self.channels[target].trigger = trigger
            return None

    def input(self, trigger, pressed, physical=None, over_ui=False):
        """Run on the hook threads. Never call GUI code or send input here."""
        key = identity(trigger)
        token = physical or key
        with self.lock:
            if not pressed:
                owner = self.held.pop(token, None)
                if owner in (0, 1):
                    self._stop(self.channels[owner])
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
                return
            if key == identity(self.master):
                self.held[token] = 2
                self.toggle()
                return
            for i, ch in enumerate(self.channels):
                if key != identity(ch.trigger):
                    continue
                self.held[token] = i
                if self.enabled and not ch.run:
                    ch.run = Deadline()
                    thread = threading.Thread(target=self._loop, args=(ch, ch.run), daemon=True)
                    self._threads.add(thread)
                    thread.start()
                break

    def _loop(self, ch, run):
        times = deque(maxlen=9)
        rhythm = Rhythm()
        deadline = time.perf_counter()
        try:
            while not run.stop.is_set():
                # Serialize press/release pairs. Do not hold the state lock
                # around SendInput: Windows can call the mouse hook synchronously.
                with self._output:
                    if run.stop.is_set():
                        break
                    now = time.perf_counter()
                    self.click(ch.button)
                times.append(now)
                with self.lock:
                    ch.count += 1
                    if ch.run is not run:
                        break
                    if len(times) > 1 and now > times[0]:
                        ch.cps = (len(times) - 1) / (now - times[0])
                    low, high = ch.rates
                    rate = rhythm.sample(low, high, ch.mode)
                # Compensate small scheduling errors, never replay missed clicks.
                interval = 1 / rate
                deadline = max(deadline, now - min(.001, interval * .05)) + interval
                if time.perf_counter() >= deadline:
                    deadline = time.perf_counter() + interval
                if not run.wait_until(deadline):
                    break
        except Exception as exc:
            self.events.put(('error', '点击已停止 · ' + str(exc)))
        finally:
            with self.lock:
                if ch.run is run:
                    ch.run = ch.cps = None
                run.close()
                self._threads.discard(threading.current_thread())

    def shutdown(self):
        with self.lock:
            self.enabled = False
            self.blocked = True
            self.stop_all()
            threads = list(self._threads)
        for thread in threads:
            thread.join(.3)
