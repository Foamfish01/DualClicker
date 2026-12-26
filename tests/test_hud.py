"""HUD geometry, presentation and task readouts. Never emit system input."""
import json
import os
import unittest
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication

from click_engine import Engine
from hud import Hud, _geometry, _layout, _snapshot, _visible_lanes
from hud_options import HudOptions


class HudTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.own = QApplication.instance() is None
        cls.app = QApplication.instance() or QApplication(['hud-test'])

    @classmethod
    def tearDownClass(cls):
        if cls.own:
            cls.app.shutdown()

    def setUp(self):
        self.engine = Engine(lambda _: self.fail('unexpected output'))
        self.engine.enabled = True
        self.left, self.right = self.engine.channels
        self.hud = Hud(self.engine)
        self.hud.show()
        self.app.processEvents()
        self.addCleanup(self.hud.close)

    def test_anchor_round_trip_on_negative_and_resized_work_areas(self):
        a = QRect(-2048, 100, 1920, 1040)
        b = QRect(150, -400, 975, 640)
        for corner in ('tl', 'tr', 'bl', 'br'):
            record = dict(anchor=corner, dx=15, dy=17, w=320, h=64)
            for _ in range(10):
                for area in (a, b):
                    r = _geometry(record, area)
                    self.assertTrue(area.contains(r))
                    self.assertEqual(_layout(r, area), record)
            self.assertTrue(QRect(0, 0, 200, 49).contains(
                _geometry(record, QRect(0, 0, 200, 49))))

    def test_preferences_preserve_layout_and_isolate_disconnected_display(self):
        h = self.hud
        h.set_density('compact')
        h.place('bl', 18)
        h.apply_preferences({'shade': 81, 'idle_fade': True})
        original = h.geometry()
        cache = json.loads(json.dumps(h.preferences()))
        cache['layouts']['f'*16] = dict(anchor='tr', dx=2, dy=3, w=400, h=60)
        cache['screen'] = 'f'*16
        h.set_density('dual')
        h.place('tr', 10)
        h.apply_preferences(cache)
        self.assertEqual(h.geometry(), original)
        self.assertEqual(h.preferences()['layouts']['f'*16], cache['layouts']['f'*16])
        self.assertEqual((h.density, h.shade, h.idle_fade), ('compact', 81, True))
        h.apply_preferences({'density': [], 'shade': float('nan'), 'margin': -1,
                             'layouts': {'invalid': None}, 'screen': []})
        self.assertEqual(h.geometry(), original)
        self.assertEqual(h.margin, 0)
        h.recover()
        self.assertTrue(h.screen().availableGeometry().contains(h.geometry()))
        self.assertTrue(h.windowFlags() & Qt.WindowTransparentForInput)

    def test_limits_and_independent_completion(self):
        a, b = self.left, self.right
        a.run = b.run = object()
        a.task = dict(max_clicks=30)
        b.task = dict(max_ms=10000)
        b.started_at = 5
        a.run_count = 12
        mode, lanes, _ = _snapshot(self.engine, False, 9.25)
        self.assertEqual(mode, 'run')
        self.assertEqual((lanes[0].remaining, lanes[1].remaining), ('余18次', '5.8秒'))
        self.assertEqual(lanes[0].progress, .4)
        a.run = None
        a.stop_reason = '次数到限'
        a.run_count = 30
        mode, lanes, _ = _snapshot(self.engine, False, 9.5)
        self.assertEqual(mode, 'run')
        self.assertEqual((lanes[0].remaining, lanes[0].progress), ('30次', 1.))
        b.run = None
        b.stop_reason = '时间到限'
        self.assertEqual(_snapshot(self.engine, False, 16)[0], 'done')

    def test_single_density_and_alternating_quota(self):
        self.right.trigger = {'kind': 'key', 'key': 'f7'}
        self.hud.refresh()
        self.assertEqual(_visible_lanes(self.hud.previous[1], 'single'), [1])
        self.left.run = self.right.run = object()
        self.engine.link_mode = 'alternate'
        self.engine.shared_limit = 5
        self.engine.shared_count = 3
        self.left.task = dict(max_clicks=8)
        self.hud.refresh()
        lanes = self.hud.previous[1]
        self.assertEqual(_visible_lanes(lanes, 'single'), [0, 1])
        self.assertEqual([c.remaining for c in lanes], ['余2次', '余2次'])
        self.assertEqual([c.progress for c in lanes], [.6, .6])

    def test_idle_only_fades_safe_states(self):
        h, e = self.hud, self.engine
        h.apply_preferences({'idle_fade': True})
        h._fade.setDuration(0)
        self.assertTrue(h._idle.isActive())
        h._dim()
        self.assertEqual(h._dimmed, 1.)
        e.held[('key', 'f6')] = -1
        h.refresh()
        self.assertEqual(h.previous[0], 'wait')
        self.assertEqual(h._dimmed, 0.)
        self.assertFalse(h._idle.isActive())
        e.held.clear()
        e.blocked, e.pause_reason = True, '正在预演'
        h.refresh()
        self.assertEqual(h.previous[2], '预演')
        e.blocked = False
        for reason, mode in [('时间到限', 'done'), ('窗口保护', 'guard'), ('输出失败', 'error')]:
            self.left.stop_reason = reason
            h.refresh()
            self.assertEqual(h.previous[0], mode)
            self.assertFalse(h._idle.isActive())
            h._dim()
            self.assertEqual(h._dimmed, 0.)
        h.edit(True)
        self.assertEqual(h.previous[0], 'edit')
        h.edit(False)
        self.assertTrue(h.windowFlags() & Qt.WindowTransparentForInput)

    def test_preview_control_changes_while_hidden(self):
        h = self.hud
        h.hide()
        options = HudOptions(h)
        self.addCleanup(options.close)
        options.resize(430, 330)
        options.show()
        self.app.processEvents()
        self.assertLessEqual(options.minimumSizeHint().width(), 430)
        for i, layout in enumerate(('dual', 'compact', 'single')):
            options.density.setCurrentIndex(i)
            options.pattern.setCurrentIndex(i)
            self.assertEqual(h.density, layout)
            self.assertFalse(options.grab().isNull())
        options.shade.setValue(84)
        options.idle.click()
        options.anchor.activated.emit(3)
        options.margin.setValue(11)
        self.assertEqual((h.margin, h.shade, h.idle_fade), (11, 84, True))
        self.assertFalse(h.isVisible())
        options.reset.click()
        self.assertEqual((h.density, h.shade, h.idle_fade), ('dual', 89, False))

    def test_solid_and_reduced_quality_skip_refraction(self):
        h = self.hud
        h._dimmed = 1.

        def background():
            image = h.grab().toImage()
            return image.pixelColor(image.width()//2, image.height()//8)

        with patch.object(h, '_glass', wraps=h._glass) as glass_layer:
            with patch('glass.SOLID', True):
                h.shade = 78
                light = background()
                self.assertEqual(light.alpha(), 255)
                h.shade = 100
                dark = background()
                self.assertEqual(dark.alpha(), 255)
                self.assertLess(dark.lightness(), light.lightness())
            with patch('glass.SOLID', False), patch('glass.QUALITY', 'flat'):
                self.assertLess(background().alpha(), 255)
            glass_layer.assert_not_called()
            with patch('glass.SOLID', False), patch('glass.QUALITY', 'fine'):
                self.assertLess(background().alpha(), 255)
            glass_layer.assert_called()

    def test_compact_and_same_key_render(self):
        self.left.button = self.right.button
        self.left.run = self.right.run = object()
        self.left.cps, self.right.cps = 100.0, 1007.
        self.left.task = dict(max_clicks=5000)
        self.hud.refresh()
        self.assertEqual(self.hud.previous[1][1].rate, '999+')
        for width in (160, 229, 230, 293, 294, 350, 378, 900):
            for height in (40, 56, 200):
                self.hud.resize(width, height)
                self.assertFalse(self.hud.grab().isNull())
