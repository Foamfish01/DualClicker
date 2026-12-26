"""Task validation and timing shared by live holds and output-free previews."""
import heapq
import math
import random


MAX_COUNT = 1_000_000
MAX_MS = 86_400_000
TASK_BOUNDS = dict(max_clicks=MAX_COUNT, max_ms=MAX_MS, ramp_ms=60_000, delay_ms=60_000,
                   burst=MAX_COUNT, rest_ms=MAX_MS, rounds=MAX_COUNT)
LINK_MODES = ('independent', 'exclusive', 'alternate')
_CORRELATION = {'slow': .93, 'normal': .8, 'fast': .55}


def normalize_task(task):
    """Copy validated fields. Never turn an unrecognised limit into an unlimited hold."""
    if task is None:
        return {}
    if not isinstance(task, dict) or task.keys() - TASK_BOUNDS.keys() - {'smoothness', 'trigger_mode'}:
        raise ValueError('无法识别任务设置')
    result = {}
    for key, upper in TASK_BOUNDS.items():
        value = task.get(key)
        if value is None:
            continue
        if type(value) is not int or not 0 <= value <= upper:
            raise ValueError(f'任务参数 {key} 必须是 0 到 {upper} 的整数')
        if value:
            result[key] = value
    trigger_mode = task.get('trigger_mode', 'hold')
    if trigger_mode not in ('hold', 'toggle'):
        raise ValueError('触发方式无效')
    if trigger_mode == 'toggle':
        result['trigger_mode'] = trigger_mode
    smoothness = task.get('smoothness')
    if smoothness is not None:
        if not isinstance(smoothness, str) or smoothness not in _CORRELATION:
            raise ValueError('平滑程度无效')
        if smoothness != 'normal':
            result['smoothness'] = smoothness
    if 'burst' not in result and ('rounds' in result or 'rest_ms' in result):
        raise ValueError('请设置每轮点击次数')
    if result.get('rounds', 1) > 1 and not result.get('rest_ms'):
        raise ValueError('多轮任务需要设置休息时间')
    return result


def validate_tasks(tasks, link_mode='independent', shared_limit=0):
    if not isinstance(tasks, (list, tuple)) or len(tasks) != 2:
        raise ValueError('请提供两路任务设置')
    if link_mode not in LINK_MODES:
        raise ValueError('不支持的双路模式')
    if type(shared_limit) is not int or not 0 <= shared_limit <= MAX_COUNT:
        raise ValueError(f'共享上限必须是 0 到 {MAX_COUNT} 的整数')
    return [normalize_task(task) for task in tasks]


class Rhythm:
    """One independent random stream per hold, correlated in click index."""
    def __init__(self, rng=None, smoothness='normal'):
        self.rng = rng if rng is not None else random.Random()
        self.z = self.rng.gauss(0, 1)
        self.rho = _CORRELATION[smoothness]
        self.noise = .6 if smoothness == 'normal' else math.sqrt(1 - self.rho**2)

    def sample(self, low, high, mode='smooth'):
        if low == high:
            return low
        if mode == 'uniform':
            return self.rng.uniform(low, high)
        self.z = self.rho * self.z + self.noise * self.rng.gauss(0, 1)
        u = .5 * (1 + math.erf(self.z / math.sqrt(2)))
        # Weight per-click samples by rate so slow samples' longer waits cancel out.
        return math.sqrt(low * low + u * (high * high - low * low))


class TaskClock:
    """Advance only after an accepted event. All timestamps use monotonic seconds."""
    def __init__(self, task, start=0., rng=None):
        task = normalize_task(task)
        self.stream = Rhythm(rng, task.get('smoothness', 'normal'))
        self.duration = task.get('max_ms', math.inf) / 1000
        self.delaying = bool(task.get('delay_ms'))
        self.start = self.deadline = start + task.get('delay_ms', 0) / 1000
        self.cutoff = self.start + self.duration
        self.limit = task.get('max_clicks', 0)
        self.ramp = task.get('ramp_ms', 0) / 1000
        self.burst = task.get('burst', 0)
        self.total = self.burst * task.get('rounds', 1)
        self.rest = task.get('rest_ms', 0) / 1000
        self.count = 0
        self.resting = False

    def begin(self, first):
        """Anchor duration and ramp at the first output, excluding startup delay."""
        self.start = self.deadline = first
        self.cutoff = first + self.duration
        self.delaying = False

    def reason(self, now):
        if now >= self.cutoff:
            return '时间到限'
        if self.limit and self.count >= self.limit:
            return '次数到限'
        if self.total and self.count >= self.total:
            return '分段完成'
        return ''

    def advance(self, rates, mode, at, completed):
        """Return a stop reason or set the next deadline, never replaying missed ticks."""
        if self.delaying:
            self.begin(at)
        self.count += 1
        reason = self.reason(completed)
        self.resting = False
        if reason:
            return reason
        low, high = rates
        speed = self.stream.sample(low, high, mode)
        if self.ramp and at - self.start < self.ramp:
            t = max(0., (at - self.start) / self.ramp)
            speed = low + (speed - low) * t*t*(3 - 2*t)
        step = 1 / speed
        # Compensate only small scheduler errors. Never catch up in a burst.
        self.deadline = max(self.deadline, at - min(.001, step * .05)) + step
        if completed >= self.deadline:
            self.deadline = completed + step
        if self.burst and self.count % self.burst == 0:
            self.resting = True
            # Even short breaks must respect the underlying CPS limit.
            self.deadline = max(self.deadline, completed + self.rest)
        return ''


def schedule(rates, mode, task=None, seconds=5., rng=None):
    """Ideal timestamps for one track. The right edge is excluded."""
    if not math.isfinite(seconds) or not 0 <= seconds <= 60:
        raise ValueError('预演时长应在 0 至 60 秒之间')
    if not 1 <= rates[0] <= rates[1] <= 100:
        raise ValueError('速度范围应在 1 至 100 CPS 之间')
    clock = TaskClock(task, rng=rng)
    end = min(clock.cutoff, seconds)
    times = []
    while clock.deadline < end - 1e-9:
        at = clock.deadline
        times.append(at)
        if clock.advance(rates, mode, at, at):
            break
    return tuple(times)


def preview_schedule(tracks, link_mode='independent', shared_limit=0, seconds=5., seed=None):
    """Two simultaneous simulated holds, using (rates, mode, task) triples.

    Ties in independent mode go to channel one. In exclusive mode the second
    key takes over before the first output. Alternate mode uses task one only.
    """
    tasks = validate_tasks([t[2] for t in tracks], link_mode, shared_limit)
    source = random.Random(seed)

    def take(i):
        rates, mode, _ = tracks[i]
        return schedule(rates, mode, tasks[i], seconds, random.Random(source.getrandbits(64)))

    if link_mode == 'alternate':
        times = take(0)[:shared_limit or None]
        return times[::2], times[1::2]
    if link_mode == 'exclusive':
        return (), take(1)[:shared_limit or None]
    left, right = take(0), take(1)
    if not shared_limit:
        return left, right
    lanes = ([], [])
    merged = heapq.merge(((t, 0) for t in left), ((t, 1) for t in right))
    for n, (at, i) in enumerate(merged):
        if n == shared_limit:
            break
        lanes[i].append(at)
    return tuple(lanes[0]), tuple(lanes[1])
