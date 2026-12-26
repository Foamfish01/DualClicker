"""HUD geometry, presentation and task readouts. Never emit system input."""
import json
import os
import unittest
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontDatabase, QPainter, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from click_engine import Engine
from hud import (ACCENTS, DEFAULT_SHADE, MIN_SHADE, STATUS, Hud, _geometry, _layout,
                 _snapshot, _visible_lanes)
from hud_options import HudOptions


class HudTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.own = QApplication.instance() is None
        cls.app = QApplication.instance() or QApplication(['hud-test'])
        if cls.own and os.name == 'nt':
            for file in ('msyh.ttc', 'msyhbd.ttc'):
                QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+file)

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

    def test_compact_default_and_conservative_legacy_migration(self):
        h = self.hud
        self.assertEqual((h.size(), h.density), (QSize(246, 40), 'compact'))
        key = h.preferences()['screen']
        old = dict(anchor='tr', dx=28, dy=28, w=378, h=56)
        saved = dict(screen=key, density='dual', layouts={key: old})
        h.apply_preferences(saved)
        self.assertEqual((h.size(), h.density), (QSize(246, 40), 'compact'))
        self.assertEqual(saved['layouts'][key]['w'], 378)
        self.assertEqual(h.preferences()['layouts'][key], dict(old, w=246, h=40))
        area = h.target_screen().availableGeometry()
        for record in (dict(old, dx=30), dict(old, anchor='tl'), dict(old, h=55)):
            h.apply_preferences(dict(saved, layouts={key: record}))
            self.assertEqual(h.geometry(), _geometry(record, area))
            self.assertEqual(h.density, 'dual')
        h.apply_preferences(dict(saved, layout_version=2))
        self.assertEqual(h.geometry(), _geometry(old, area))
        at_default = _layout(h.geometry(), area) == old
        h.apply_preferences(None)
        if at_default:
            self.assertEqual((h.size(), h.density), (QSize(246, 40), 'compact'))
        else:
            self.assertEqual(h.geometry(), _geometry(old, area))

    def test_drag_resize_changes_density_without_settings(self):
        h = self.hud
        self.left.trigger = dict(kind='key', key='f6')
        h.edit(True)
        h.recover()
        before = h.geometry()
        center = h.rect().center()
        QTest.mousePress(h, Qt.LeftButton, pos=center)
        QTest.mouseMove(h, center+QPoint(15, 19))
        QTest.mouseRelease(h, Qt.LeftButton, pos=center)
        self.assertEqual(h.geometry(), before.translated(15, 19))
        h.place('tl', 8)
        for width, preset in ((184, 'single'), (378, 'dual'), (246, 'compact')):
            left = h.x()
            grab = QPoint(h.width()-12, h.height()-12)
            QTest.mousePress(h, Qt.LeftButton, pos=grab)
            QTest.mouseMove(h, QPoint(width-12, grab.y()))
            QTest.mouseRelease(h, Qt.LeftButton, pos=QPoint(width-12, grab.y()))
            self.assertEqual((h.x(), h.width(), h.density), (left, width, preset))
            self.assertEqual(_visible_lanes(h.previous[1], h.density),
                             [0] if preset == 'single' else [0, 1])
        h.place('tr', 8)
        right = h.geometry().right()
        grab = QPoint(12, h.height()-12)
        QTest.mousePress(h, Qt.LeftButton, pos=grab)
        QTest.mouseMove(h, grab-QPoint(104, 0))
        QTest.mouseRelease(h, Qt.LeftButton, pos=grab)
        self.assertEqual((h.geometry().right(), h.width(), h.density), (right, 350, 'dual'))
        h.locked.connect(lambda: h.edit(False))
        QTest.mouseDClick(h, Qt.LeftButton, pos=h.rect().center())
        self.assertFalse(h.editing)
        self.assertTrue(h.windowFlags() & Qt.WindowTransparentForInput)
        self.assertIsNone(h.drag)

    def test_disabled_ready_delay_rest_and_pause_have_distinct_labels(self):
        h, e, a, b = self.hud, self.engine, self.left, self.right

        def caption():
            h.refresh()
            return h.previous[2]

        e.enabled = False
        self.assertEqual(caption(), '未绑定')
        b.trigger = dict(kind='key', key='f7')
        self.assertEqual(caption(), '已关闭')
        e.enabled = True
        self.assertEqual(caption(), '待命')
        self.assertEqual(h.previous[1][1].key, 'F7')
        e.link_mode = 'alternate'
        self.assertEqual(caption(), '未绑定')
        a.trigger = dict(kind='mouse', button='x1', label='鼠标侧键1')
        self.assertEqual(caption(), '待命')
        self.assertEqual([lane.key for lane in h.previous[1]], ['侧键1', '侧键1'])
        e.link_mode = 'independent'
        a.task = dict(max_ms=6000)
        a.delaying, a.run = True, object()
        self.assertEqual(caption(), '倒计时')
        self.assertFalse(h.previous[1][0].remaining)
        b.run = object()
        self.assertEqual(caption(), '点击中')
        b.run = None
        a.delaying, a.resting = False, True
        self.assertEqual(caption(), '休息中')
        a.resting = False
        self.assertEqual(caption(), '点击中')
        a.run = None
        e.blocked, e.pause_reason = True, '设置中'
        self.assertEqual(caption(), '已暂停')
        self.assertIn('设置中', h.accessibleName())
        e.pause_reason = '调速中'
        h.resize(378, 56)
        self.assertEqual(caption(), '已暂停')
        self.assertIn('调速中', h.accessibleName())
        self.assertFalse(h.grab().isNull())

    def test_show_fade_respects_reduced_motion_and_does_not_replay_on_edit(self):
        h = self.hud
        h.hide()
        h._entrance.setDuration(164)
        with patch('glass.SOLID', False):
            h.show()
            self.assertLess(h._revealed, 1.)
            h._entrance.setCurrentTime(164)
            self.assertEqual(h._revealed, 1.)
            for editing in (True, False):
                h.edit(editing)
                self.assertEqual(h._revealed, 1.)
            h.hide()
            h._entrance.setDuration(0)
            h.show()
            self.assertEqual(h._revealed, 1.)

    def test_edge_snap_and_hover_light_settle(self):
        h = self.hud
        self.assertEqual(h._snap_axis(5, 0, 250), 0)
        self.assertEqual(h._snap_axis(245, 0, 250), 250)
        self.assertEqual(h._snap_axis(30, 0, 250), 30)
        steps = [h._snap_axis(x, 0, 250) for x in range(25)]
        self.assertEqual(steps, sorted(steps))
        self.assertLessEqual(max(b-a for a, b in zip(steps, steps[1:])), 3)
        h.edit(True)
        h._transition.setDuration(190)
        with patch('glass.SOLID', False), patch('glass.QUALITY', 'fine'):
            QTest.mouseMove(h, QPoint(h.width()-6, h.height()//2))
            self.assertTrue(h._follow.isActive())
            for _ in range(30):
                h._track_light()
            self.assertFalse(h._follow.isActive())
            self.assertEqual(h._glint, h._aim)
            h._transition.setDuration(0)
            QTest.mouseMove(h, QPoint(6, h.height()//2))
            self.assertFalse(h._follow.isActive())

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
        self.assertEqual(h.previous[2], '预演中')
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
        self.assertEqual(options.shade.minimum(), MIN_SHADE)
        self.assertEqual(options.shade.value(), DEFAULT_SHADE)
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
        self.assertEqual((h.density, h.shade, h.idle_fade), ('compact', DEFAULT_SHADE, False))
        self.assertEqual(h.size(), QSize(246, 40))

    def test_only_old_factory_shade_migrates_and_edits_round_trip(self):
        h = self.hud
        self.assertLess(h.shade, 70)
        for version in (1, 2):
            old = dict(h.preferences(), shade=89, layout_version=version)
            h.apply_preferences(old)
            self.assertEqual(h.shade, DEFAULT_SHADE)
            self.assertEqual(old['shade'], 89)
            for shade in (78, 80, 88, 90, 100):
                h.apply_preferences(dict(old, shade=shade))
                self.assertEqual(h.shade, shade)
        for shade in (MIN_SHADE, 89, 100):
            h.apply_preferences(dict(shade=shade))
            saved = h.preferences()
            h.apply_preferences(dict(shade=DEFAULT_SHADE))
            h.apply_preferences(saved)
            self.assertEqual(h.shade, shade)

    def test_preview_and_hud_share_transmission_and_keep_text_contrast(self):
        def luminance(color):
            values = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4
                      for v in color.getRgbF()[:3]]
            return sum(c*w for c, w in zip(values, (.2126, .7152, .0722)))

        h = self.hud
        size = QSize(246, 40)
        area = QRectF(1, 1, 244, 38)
        ink = min(luminance(QColor(c)) for c in (*ACCENTS, STATUS['error'][1],
                                                  STATUS['pause'][1], '#e2edf9'))
        for ratio in (1., 1.25, 1.5, 2.):
            with self.subTest(ratio=ratio):
                film = h._glass(area, 16.2, size, ratio, False)
                preview = h._glass(area, 16.2, size, ratio, True)
                pixels = film.toImage()
                self.assertEqual(pixels, preview.toImage())
                x = pixels.width()//2
                center = pixels.pixelColor(x, pixels.height()//2).alpha()
                self.assertAlmostEqual(center, round(255*DEFAULT_SHADE/100), delta=2)
                self.assertLess(pixels.pixelColor(x, round(2*ratio)).alpha(), center)
                self.assertEqual(pixels.pixelColor(0, 0).alpha(), 0)
                for base in (Qt.white, Qt.black):
                    canvas = QPixmap(film.size())
                    canvas.setDevicePixelRatio(ratio)
                    canvas.fill(base)
                    p = QPainter(canvas)
                    p.drawPixmap(0, 0, film)
                    p.end()
                    background = canvas.toImage()
                    peak = max(luminance(background.pixelColor(round(i*ratio), round(j*ratio)))
                               for i in range(10, 236, 4) for j in (9, 15, 20, 26, 31))
                    self.assertGreaterEqual((ink+.05)/(peak+.05), 4.5)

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
