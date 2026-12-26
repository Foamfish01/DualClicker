"""Run with python -m unittest discover -s tests. No real input is sent."""
import random
import statistics
import threading
import time
import unittest
from unittest.mock import patch

from click_engine import Engine, Rhythm, limits
from settings import engine_data, load_engine


X1 = dict(kind='mouse', button='x1', label='鼠标侧键1')
X2 = dict(kind='mouse', button='x2', label='鼠标侧键2')
ESC = dict(kind='key', key='esc', label='Esc')
KEY = dict(kind='key', char='a', label='A')
MASTER = dict(kind='key', key='left', label='←')


class RateTests(unittest.TestCase):
    def test_range(self):
        self.assertEqual(limits(1000, -3), (1., 100.))
        self.assertEqual(limits('nan', None), (20., 30.))
        self.assertEqual(limits(24.25, 20.25), (20.25, 24.25))
        sampler = Rhythm(random.Random(19))
        for lo, hi in [(1, 100), (1, 1), (100, 100), (22.2, 22.2)]:
            self.assertTrue(all(lo <= sampler.sample(lo, hi) <= hi for _ in range(1000)))

    def test_smoothness_and_rate(self):
        for low, high in [(1, 100), (20, 24), (21, 24)]:
            results = {}
            for mode in ['smooth', 'uniform']:
                sampler = Rhythm(random.Random(308))
                seq = [sampler.sample(low, high, mode) for _ in range(100000)]
                mean_rate = statistics.harmonic_mean(seq)
                delta = statistics.fmean(abs(a-b) for a,b in zip(seq, seq[1:]))
                results[mode] = mean_rate, delta
            self.assertAlmostEqual(results['smooth'][0], (low+high)/2, delta=(high-low)*.01)
            self.assertLess(results['smooth'][1], results['uniform'][1]*.6)


class InputTests(unittest.TestCase):
    def setUp(self):
        self.times = []
        self.clicked = threading.Event()
        def click(button):
            self.times.append((button, time.perf_counter()))
            self.clicked.set()
        self.engine = e = Engine(click)
        self.addCleanup(e.shutdown)
        e.bind(0, X1)
        e.bind(1, X2)
        e.bind(2, MASTER)
        e.toggle()
        self.left, self.right = e.channels

    def test_instant_start_release_and_repress(self):
        self.left.rates = (1, 1)
        e = self.engine
        for i in range(15):
            self.clicked.clear()
            e.input(X1, True)
            self.assertTrue(self.clicked.wait(.3))
            e.input(X1, False)
        e.shutdown()
        self.assertFalse(e._threads)
        self.assertEqual(len(self.times), 15)
        self.assertIsNone(self.left.cps)

    def test_repeat_escape_and_two_channels(self):
        e = self.engine
        e.input(X1, True)
        e.input(X2, True)
        time.sleep(.18)
        self.assertEqual({b for b, _ in self.times}, {'left','right'})
        self.assertGreater(self.left.cps, 0)
        e.input(ESC, True)
        e.input(ESC, False)
        e.input(X1, True)
        self.assertIsNone(self.left.run)
        self.assertIsNone(self.right.run)
        e.input(X1, False)
        e.input(X1, True)
        self.assertIsNotNone(self.left.run)
        e.stop_all()
        e.input(X1, True)
        self.assertIsNone(self.left.run)

    def test_capture_suspension_and_conflicts(self):
        e = self.engine
        self.assertTrue(e.bind(1, X1))
        self.assertTrue(e.bind(1, MASTER))
        self.assertTrue(e.bind(0, dict(kind='mouse',button='left')))
        e.begin_capture(1)
        e.input(ESC, True)
        self.assertEqual(self.right.trigger, X2)
        e.begin_capture(1)
        e.input(KEY, True)
        self.assertEqual(self.right.trigger, KEY)
        self.assertIsNone(self.right.run)
        e.input(KEY, False)
        e.suspend(True)
        e.input(KEY, True)
        self.assertIsNone(self.right.run)

    def test_paused_trigger_must_be_released_before_restart(self):
        e = self.engine
        physical = ('vk', 65)
        e.bind(0, KEY)
        e.suspend(True)
        e.input(KEY, True, physical)
        e.input(X2, True)
        e.suspend(False)
        e.input(KEY, True, physical)
        e.input(X2, True)
        self.assertIsNone(self.left.run)
        self.assertIsNone(self.right.run)
        self.assertFalse(self.clicked.is_set())
        # A modifier change can alter the character on release.
        e.input(dict(KEY, char='A'), False, physical)
        e.input(KEY, True, physical)
        self.assertTrue(self.clicked.wait(.3))
        self.assertIsNone(self.right.run)
        e.input(X2, False)
        e.input(X2, True)
        self.assertIsNotNone(self.right.run)

    def test_paused_master_ignores_repeat_until_release(self):
        e = self.engine
        e.suspend(True)
        e.input(MASTER, True)
        e.input(KEY, True)
        self.assertNotIn(('char', 'a'), e.held)
        e.suspend(False)
        e.input(MASTER, True)
        self.assertTrue(e.enabled)
        e.input(MASTER, False)
        e.input(MASTER, True)
        self.assertFalse(e.enabled)

    def test_capture_while_paused_needs_a_fresh_press(self):
        e = self.engine
        e.suspend(True)
        e.input(X1, True)
        e.begin_capture(1)
        e.input(X1, True)
        self.assertEqual(e.capture, 1)
        e.input(KEY, True)
        self.assertEqual(self.right.trigger, KEY)
        self.assertIsNone(e.capture)
        e.suspend(False)
        e.input(KEY, True)
        self.assertIsNone(self.right.run)
        e.input(KEY, False)
        e.input(KEY, True)
        self.assertIsNotNone(self.right.run)

    def test_master_edge_and_release_with_shift_change(self):
        e = self.engine
        e.input(MASTER, True)
        e.input(MASTER, True)
        self.assertFalse(e.enabled)
        e.input(MASTER, False)
        e.input(MASTER, True)
        self.assertTrue(e.enabled)
        e.bind(0, KEY)
        e.input(KEY, True, ('vk', 65))
        e.input(dict(KEY, char='A'), False, ('vk', 65))
        self.assertIsNone(self.left.run)

    def test_rebind_does_not_leave_a_stuck_channel(self):
        e = self.engine
        e.input(X1, True)
        e.bind(0, KEY)
        e.input(KEY, True)
        e.input(KEY, False)
        self.assertIsNone(self.left.run)
        e.input(X1, False)

    def test_no_burst_after_interruption(self):
        def slow(button):
            self.times.append(time.perf_counter())
            if len(self.times) == 1:
                time.sleep(.08)
        self.engine.click = slow
        self.left.rates = (50, 50)
        self.engine.input(X1, True)
        time.sleep(.23)
        self.engine.stop_all()
        self.assertGreater(len(self.times), 2)
        self.assertGreater(self.times[1]-self.times[0], .093)
        self.assertGreater(min(b-a for a,b in zip(self.times,self.times[1:])), .013)

    def test_no_self_click_or_automatic_restart(self):
        e = self.engine
        e.output_allowed = lambda: False
        e.input(X1, True)
        self.assertEqual(e.events.get(timeout=.5)[0], 'error')
        self.assertIsNone(self.left.run)
        self.assertEqual(self.left.count, 0)
        e.output_allowed = lambda: True
        e.input(X1, True)
        self.assertIsNone(self.left.run)
        e.input(X1, False)
        e.input(X1, True)
        self.assertTrue(self.clicked.wait(.5))

    def test_config_round_trip(self):
        data = engine_data(self.engine)
        data['channels'][0].pop('mode')
        data['channels'][1]['mode'] = 'uniform'
        load_engine(self.engine, data)
        self.assertEqual(self.left.mode, 'smooth')
        self.assertEqual(self.right.mode, 'uniform')
        self.assertEqual(self.engine.master, MASTER)
        self.assertEqual(self.right.trigger['button'], 'x2')

    def test_capture_swap_transfer_and_stale_conflict(self):
        e = self.engine
        e.begin_capture(0)
        e.input(MASTER, True)
        self.assertEqual(e.binding_conflict, (0, 2, MASTER))
        self.assertIsNone(e.swap_binding(*e.binding_conflict))
        self.assertEqual((self.left.trigger, e.master), (MASTER, X1))
        self.assertIsNone(e.binding_conflict)
        self.assertTrue(e.swap_binding(0, 2, MASTER))  # stale proposal
        e.bind(1, None)
        self.assertIsNone(e.swap_binding(1, 0, MASTER))
        self.assertEqual((self.left.trigger, self.right.trigger), (None, MASTER))
        right_button = dict(kind='mouse', button='right', label='右键')
        e.bind(0, right_button)
        self.assertTrue(e.swap_binding(1, 0, right_button))
        self.assertEqual((self.left.trigger, self.right.trigger), (right_button, MASTER))

    def test_failed_configuration_does_not_stop_or_replace_active_tasks(self):
        e = self.engine
        e.configure_tasks([{'max_clicks': 60}, {}], 'independent', 100)
        e.input(X1, True)
        active = self.left.run
        with self.assertRaises(ValueError):
            e.configure_tasks([{'max_clicks': 1}, {'rounds': 2}], 'alternate', 1)
        self.assertIs(self.left.run, active)
        self.assertEqual(self.left.task, {'max_clicks': 60})
        self.assertEqual((e.link_mode, e.shared_limit), ('independent', 100))

    def test_window_guard_rechecks_hold_and_shows_the_supplied_reason(self):
        e = self.engine
        e.output_block_reason = '已离开指定窗口'
        e.output_allowed = lambda: False
        e.input(X1, True)
        self.assertEqual(e.events.get(timeout=.5), ('error', '已离开指定窗口'))
        self.assertEqual(self.left.stop_reason, '窗口保护')
        self.assertTrue(e.waiting_release)
        self.assertFalse(self.times)


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.e = Engine(self.sent.append)
        self.addCleanup(self.e.shutdown)
        self.left, self.right = self.e.channels
        self.left.rates = self.right.rates = (100., 100.)
        self.e.bind(0, X1)
        self.e.bind(1, X2)
        self.e.toggle()

    def drain(self):
        with self.e.lock:
            threads = list(self.e._threads)
        for thread in threads:
            thread.join(1.)
            self.assertFalse(thread.is_alive())

    def wait_for(self, condition):
        until = time.perf_counter() + 1
        while not condition() and time.perf_counter() < until:
            time.sleep(.001)
        self.assertTrue(condition())

    def test_first_output_is_counted_latched_and_rearmed(self):
        e = self.e
        e.configure_tasks([{'max_clicks': 1}, {}])
        for i in range(3):
            e.input(X1, True)
            self.drain()
            self.assertTrue(e.waiting_release)
            self.assertEqual(self.left.stop_reason, '次数到限')
            self.assertEqual(self.left.run_count, 1)
            e.input(X1, True)
            self.assertIsNone(self.left.run)
            self.assertEqual(self.sent, ['left']*(i+1))
            e.input(X1, False)
            self.assertFalse(e.waiting_release)

    def test_toggle_needs_two_distinct_presses_and_ignores_auto_repeat(self):
        e = self.e
        self.left.rates = (1, 1)
        e.configure_tasks([dict(trigger_mode='toggle'), {}])
        e.input(X1, True, physical=41)
        self.wait_for(lambda: self.left.run_count == 1)
        original = self.left.run
        for _ in range(5):
            e.input(X1, True, physical=41)
        # Release can arrive under a different translated key name.
        e.input(KEY, False, physical=41)
        self.assertIs(self.left.run, original)
        self.assertFalse(e.waiting_release)
        e.input(X1, True, physical=41)
        e.input(X1, True, physical=41)
        self.drain()
        self.assertEqual(self.sent, ['left'])
        self.assertIsNone(self.left.run)
        self.assertTrue(e.waiting_release)
        e.input(X1, False, physical=41)
        self.assertFalse(e.waiting_release)

    def test_countdown_cancels_without_guard_checks_or_output(self):
        e = self.e
        checked = []
        e.output_allowed = lambda: checked.append(1) or True
        for action in ('release', 'toggle', 'escape', 'pause', 'off', 'capture',
                       'rebind', 'configuration', 'disconnect'):
            with self.subTest(action=action):
                e.suspend(False)
                e.cancel_capture()
                e.enabled = True
                e.bind(0, X1)
                mode = 'hold' if action == 'release' else 'toggle'
                e.configure_tasks([dict(trigger_mode=mode, delay_ms=60_000), {}])
                e.input(X1, True)
                self.assertTrue(self.left.delaying)
                self.assertGreater(self.left.started_at, time.perf_counter())
                e.input(X1, False)
                if action != 'release':
                    self.assertTrue(self.left.delaying)
                if action == 'toggle':
                    e.input(X1, True)
                    e.input(X1, False)
                elif action == 'escape':
                    e.input(ESC, True)
                elif action == 'pause':
                    e.suspend(True)
                elif action == 'off':
                    e.toggle()
                elif action == 'capture':
                    e.begin_capture(0)
                elif action == 'rebind':
                    e.bind(0, KEY)
                elif action == 'configuration':
                    e.configure_tasks([{}, {}])
                elif action == 'disconnect':
                    with e.lock:
                        e.enabled = False
                        e.stop_all('输入设备已断开')
                        e.held.clear()
                self.drain()
                self.assertIsNone(self.left.run)
                self.assertFalse(self.left.delaying)
                self.assertFalse(self.sent)
                self.assertFalse(checked)

    def test_countdown_and_first_guard_do_not_consume_runtime(self):
        e = self.e
        def guard():
            time.sleep(.025)
            return True
        e.output_allowed = guard
        self.left.rates = (1, 1)
        e.configure_tasks([dict(delay_ms=40, max_ms=10, trigger_mode='toggle'), {}])
        pressed = time.perf_counter()
        e.input(X1, True)
        e.input(X1, False)
        self.drain()
        self.assertEqual(self.sent, ['left'])
        self.assertGreaterEqual(self.left.started_at - pressed, .04)
        self.assertEqual(self.left.stop_reason, '时间到限')
        self.assertFalse(self.left.delaying)

    def test_toggle_shares_quota_after_release_and_latches_at_limit(self):
        e = self.e
        self.left.rates = self.right.rates = (1, 1)
        e.configure_tasks([dict(trigger_mode='toggle')] * 2, 'independent', 2)
        e.input(X1, True)
        e.input(X1, False)
        self.wait_for(lambda: self.left.run_count == 1)
        e.input(X2, True)
        self.drain()
        self.assertEqual(self.sent, ['left', 'right'])
        self.assertEqual(e.shared_count, 2)
        self.assertEqual([c.stop_reason for c in e.channels], ['共享到限'] * 2)
        e.input(X2, True)
        e.input(X1, True)
        self.assertIsNone(self.left.run)
        self.assertIsNone(self.right.run)
        e.input(X2, False)
        e.input(X1, False)
        e.input(X1, True)
        e.input(X1, False)
        self.wait_for(lambda: len(self.sent) == 3)
        e.input(ESC, True)
        self.drain()
        self.assertEqual(e.shared_count, 1)

    def test_alternating_toggle_uses_first_trigger_and_delay_only(self):
        e = self.e
        task = dict(trigger_mode='toggle', delay_ms=50, max_clicks=3)
        e.configure_tasks([task, dict(delay_ms=60_000)], 'alternate')
        with e._output:
            e.input(X1, True)
            e.input(X1, False)
            self.assertTrue(all(c.delaying for c in e.channels))
            e.input(X2, True)
            e.input(X2, False)
            self.assertIsNotNone(self.left.run)
        self.drain()
        self.assertEqual(self.sent, ['left', 'right', 'left'])
        self.assertTrue(all(not c.delaying and c.stop_reason == '次数到限' for c in e.channels))
        self.assertEqual(self.left.started_at, self.right.started_at)

    def test_exclusive_toggle_takeover_interrupts_pending_delay(self):
        e = self.e
        e.configure_tasks([dict(trigger_mode='toggle', delay_ms=60_000),
                           dict(max_clicks=1)], 'exclusive')
        e.input(X1, True)
        e.input(X1, False)
        e.input(X2, True)
        self.drain()
        self.assertFalse(self.left.delaying)
        self.assertEqual(self.left.stop_reason, '互斥停止')
        self.assertEqual(self.sent, ['right'])

    def test_toggle_guard_and_failure_after_key_up_do_not_restart(self):
        for failure in (False, True):
            with self.subTest(failure=failure):
                e = self.e
                e.configure_tasks([dict(trigger_mode='toggle'), {}])
                def guard():
                    if failure:
                        raise RuntimeError('test')
                    return False
                e.output_allowed = guard
                with e._output:
                    e.input(X1, True)
                    e.input(X1, False)
                self.drain()
                self.assertIsNone(self.left.run)
                self.assertEqual(self.left.stop_reason, '输出失败' if failure else '窗口保护')
                self.assertEqual(e.enabled, not failure)
                self.assertFalse(self.sent)

    def test_toggle_can_cancel_during_the_first_target_check(self):
        e = self.e
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def guard():
            entered.set()
            return release.wait(1.)
        e.output_allowed = guard
        e.configure_tasks([dict(trigger_mode='toggle', delay_ms=1), {}])
        e.input(X1, True)
        e.input(X1, False)
        self.assertTrue(entered.wait(.5))
        e.input(X1, True)
        e.input(X1, False)
        release.set()
        self.drain()
        self.assertFalse(self.sent)
        self.assertFalse(self.left.delaying)
        self.assertEqual((self.left.run_count, e.shared_count), (0, 0))

    def test_rapid_toggle_restart_ignores_old_completion_for_new_budget(self):
        e = self.e
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def send(button):
            self.sent.append(button)
            if len(self.sent) == 1:
                entered.set()
                release.wait(1.)
        e.click = send
        e.configure_tasks([dict(trigger_mode='toggle'), {}], 'independent', 1)
        e.input(X1, True)
        e.input(X1, False)
        self.assertTrue(entered.wait(.5))
        for _ in range(2):  # stop, then immediately start again
            e.input(X1, True)
            e.input(X1, False)
        release.set()
        self.drain()
        self.assertEqual(self.sent, ['left', 'left'])
        self.assertEqual((self.left.count, self.left.run_count, e.shared_count), (2, 1, 1))
        self.assertEqual(self.left.stop_reason, '共享到限')

    def test_odd_alternating_count_and_secondary_trigger(self):
        e = self.e
        e.configure_tasks([{'max_clicks': 5}, {'max_clicks': 1}], 'alternate')
        e.input(X2, True)
        self.assertIsNone(self.right.run)
        e.input(X1, True)
        e.input(X2, False)
        self.drain()
        self.assertEqual(self.sent, ['left', 'right', 'left', 'right', 'left'])
        self.assertEqual((self.left.run_count, self.right.run_count, e.shared_count), (3, 2, 5))
        self.assertEqual([ch.stop_reason for ch in e.channels], ['次数到限']*2)
        self.assertEqual(self.left.started_at, self.right.started_at)

    def test_exclusive_takeover_does_not_revive_a_held_key(self):
        e = self.e
        e.configure_tasks([{}, {'max_clicks': 1}], 'exclusive')
        self.left.rates = (1, 1)
        e.input(X1, True)
        self.wait_for(lambda: self.left.run_count == 1)
        e.input(X2, True)
        self.drain()
        e.input(X2, False)
        e.input(X1, True)
        self.assertEqual(self.left.stop_reason, '互斥停止')
        self.assertIsNone(self.left.run)
        self.assertEqual(self.sent, ['left', 'right'])

    def test_last_shared_slot_and_both_keys_must_be_released(self):
        e = self.e
        e.configure_tasks([{}, {}], 'independent', 1)
        # Force both workers to queue for the same last output.
        with e._output:
            e.input(X1, True)
            e.input(X2, True)
        self.drain()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual([ch.stop_reason for ch in e.channels], ['共享到限']*2)
        e.input(X2, False)
        e.input(X2, True)
        self.drain()
        self.assertEqual(len(self.sent), 1)
        e.input(X1, False)
        e.input(X2, False)
        e.input(X1, True)
        self.drain()
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(e.shared_count, 1)

    def test_clear_session_totals_keeps_budget_and_rest(self):
        e = self.e
        e.configure_tasks([dict(burst=2, rounds=3, rest_ms=80), {}], 'independent', 3)
        e.input(X1, True)
        self.wait_for(lambda: self.left.resting)
        e.clear_counts(0)
        self.assertEqual((self.left.run_count, e.shared_count), (2, 2))
        self.drain()
        self.assertEqual((self.left.count, self.left.run_count, len(self.sent)), (1, 3, 3))
        self.assertEqual(self.left.stop_reason, '共享到限')
        self.assertFalse(self.left.resting)
        e.clear_counts()
        self.assertEqual(self.left.count, 0)
        self.assertEqual(e.shared_count, 3)

    def test_lost_release_on_device_disconnect_cannot_lock_out_the_next_group(self):
        e = self.e
        e.configure_tasks([{}, {}], 'independent', 1)
        e.input(X1, True)
        self.drain()
        with e.lock:
            e.stop_all('输入设备已断开')
            e.held.clear()
        e.input(X1, True)
        self.drain()
        self.assertEqual(self.sent, ['left', 'left'])
        self.assertEqual(e.shared_count, 1)

    def test_rest_is_interruptible_by_release_escape_configuration_and_time(self):
        e = self.e
        for action in ('release', 'escape', 'configure', 'time'):
            with self.subTest(action=action):
                self.sent.clear()
                task = dict(burst=1, rounds=2, rest_ms=5000)
                if action == 'time':
                    task['max_ms'] = 100
                e.configure_tasks([task, {}])
                e.input(X1, True)
                self.wait_for(lambda: self.left.resting)
                if action == 'release':
                    e.input(X1, False)
                elif action == 'escape':
                    e.input(ESC, True)
                elif action == 'configure':
                    e.configure_tasks([{}, {}])
                self.drain()
                self.assertEqual(self.sent, ['left'])
                self.assertFalse(self.left.resting)
                if action == 'time':
                    self.assertEqual(self.left.stop_reason, '时间到限')
                e.input(X1, False)

    def test_recheck_cutoff_after_slow_target_check(self):
        e = self.e
        e.configure_tasks([{'max_ms': 20}, {}])
        def check():
            time.sleep(.04)
            return True
        e.output_allowed = check
        e.input(X1, True)
        self.drain()
        self.assertFalse(self.sent)
        self.assertEqual(self.left.stop_reason, '时间到限')

    def test_stale_send_completion_cannot_charge_a_new_hold(self):
        e = self.e
        entered = threading.Event()
        allow_old = threading.Event()
        self.addCleanup(allow_old.set)
        def click(button):
            self.sent.append(button)
            if len(self.sent) == 1:
                entered.set()
                allow_old.wait(1.)
        e.click = click
        e.configure_tasks([{}, {}], 'independent', 1)
        e.input(X1, True)
        self.assertTrue(entered.wait(.5))
        e.input(X1, False)
        e.input(X1, True)
        allow_old.set()
        self.drain()
        self.assertEqual(self.sent, ['left', 'left'])
        self.assertEqual((self.left.count, self.left.run_count, e.shared_count), (2, 1, 1))
        self.assertEqual(self.left.stop_reason, '共享到限')

    def test_output_error_stops_alternating_pair_and_does_not_retry(self):
        e = self.e
        def fail_right(button):
            if button == 'right':
                raise RuntimeError('test')
            self.sent.append(button)
        e.click = fail_right
        e.configure_tasks([{}, {}], 'alternate')
        e.input(X1, True)
        self.drain()
        self.assertFalse(e.enabled)
        self.assertEqual([ch.stop_reason for ch in e.channels], ['输出失败']*2)
        self.assertEqual(self.sent, ['left'])
        self.assertEqual((self.left.count, self.right.count), (1, 0))

    def test_failed_send_prevents_the_waiting_lane_from_submitting(self):
        e = self.e
        def fail(button):
            self.sent.append(button)
            raise RuntimeError('test')
        e.click = fail
        with e._output:
            e.input(X1, True)
            e.input(X2, True)
        self.drain()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(e.shared_count, 0)
        self.assertFalse(e.enabled)
        self.assertEqual([ch.stop_reason for ch in e.channels], ['输出失败'] * 2)

    def test_worker_start_failure_leaves_no_active_timer_or_unstarted_thread(self):
        e = self.e
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError('test')):
            e.input(X1, True)
        self.assertFalse(e.enabled)
        self.assertFalse(e._threads)
        self.assertIsNone(self.left.run)
        self.assertIsNone(e._latest[0].timer)
        self.assertIsNone(e._latest[0].wake)
        self.assertEqual(self.left.stop_reason, '输出失败')
        self.assertTrue(e.waiting_release)
        self.assertFalse(self.sent)
