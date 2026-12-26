"""Synthetic, isolated v1/v2 migrations and reversible profile operations."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtWidgets import QApplication, QWidget

from click_engine import Engine
from profiles import Profiles, _templates, activate_profile, differences, profile_summary, undo_profile
from settings import (atomic_save, backup_path, engine_data, export_profile, import_profile,
                      load_engine, load_profiles, load_session, preview_backup, restore_backup,
                      save_profiles, save_session)


def sample(name='练习'):
    return dict(name=name, channels=[
        dict(click_button='left', trigger=dict(kind='key', key='f6', label='F6'),
             cps_low=8.25, cps_high=12.75, mode='smooth',
             task=dict(max_clicks=32, max_ms=6000, ramp_ms=130, burst=5,
                       rounds=3, rest_ms=180, smoothness='fast')),
        dict(click_button='right', trigger=None, cps_low=6, cps_high=6, mode='uniform', task={})],
        link_mode='exclusive', shared_limit=38, master_trigger=None,
        hud=dict(x=420, y=250, w=300, h=55, units='dip'))


class SettingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.engine = Engine(lambda _: self.fail('No input should be sent'))
        self.addCleanup(self.engine.shutdown)

    def test_migrate_legacy_without_touching_originals(self):
        profile = sample()
        for key in ('shared_limit', 'link_mode'):
            del profile[key]
        for ch in profile['channels']:
            del ch['task'], ch['mode']
        for name, data in [('configs.json', [profile]), ('last_session.json', profile)]:
            (self.home / name).write_text(json.dumps(data), encoding='utf-8-sig')
        originals = {p: p.read_bytes() for p in self.home.glob('*.json')}
        selected = load_profiles(self.home)
        session = load_session(self.home)
        self.assertEqual(selected[0], session)
        self.assertEqual(session['channels'][0]['mode'], 'smooth')
        self.assertEqual(session['shared_limit'], 0)
        self.assertEqual(set(self.home.iterdir()), set(originals))
        save_profiles(self.home, selected)
        save_session(self.home, session)
        self.assertEqual(load_session(self.home), session)
        self.assertEqual(load_profiles(self.home), selected)
        for path, contents in originals.items():
            self.assertEqual(path.read_bytes(), contents)

    def test_load_roundtrip_preserves_restrictions_and_disarms(self):
        data = sample()
        save_profiles(self.home, [data])
        save_session(self.home, data)
        self.assertEqual(load_profiles(self.home)[0], load_session(self.home))
        self.engine.enabled = True
        load_engine(self.engine, load_session(self.home))
        self.assertFalse(self.engine.enabled)
        result = engine_data(self.engine)
        self.assertEqual(result['link_mode'], 'exclusive')
        self.assertEqual(result['shared_limit'], 38)
        self.assertEqual(result['channels'], data['channels'])
        result['channels'][0]['task'].clear()
        self.assertEqual(self.engine.channels[0].task['max_clicks'], 32)

    def test_invalid_configuration_leaves_engine_untouched(self):
        before = engine_data(self.engine)
        self.engine.enabled = True
        for field, bad in [('task', {'new_limit': 3}), ('task', {'max_ms': -1}),
                           ('task', {'trigger_mode': 'always'}), ('task', {'delay_ms': 60_001}),
                           ('task', {'max_clicks': True}), ('cps_low', float('nan')),
                           ('trigger', {'kind': 'key', 'key': 'f6'})]:
            with self.subTest(field=field, bad=bad):
                data = sample()
                data['channels'][1][field] = bad
                with self.assertRaises(ValueError):
                    load_engine(self.engine, data)
                self.assertEqual(engine_data(self.engine), before)
                self.assertTrue(self.engine.enabled)
        data = dict(sample(), link_mode='alternate')
        data['channels'][0]['trigger'] = dict(kind='mouse', button='right')
        with self.assertRaises(ValueError):
            load_engine(self.engine, data)
        self.assertEqual(engine_data(self.engine), before)

    def test_camel_case_limits_load_and_ambiguous_or_unknown_fields_fail_closed(self):
        data = sample()
        data.pop('shared_limit')
        data.pop('link_mode')
        data.update(sharedLimit=1, linkMode='alternate', requires=['perRunLimits', 'sharedLimit'])
        data['channels'][0].pop('task')
        data['channels'][0].update(maxClicks=2, maxMs=None)
        load_engine(self.engine, data)
        self.assertEqual(self.engine.shared_limit, 1)
        self.assertEqual(self.engine.link_mode, 'alternate')
        self.assertEqual(self.engine.channels[0].task, {'max_clicks': 2})
        before = engine_data(self.engine)
        for spec in (dict(shared_limit=0), dict(future_limit=1), dict(sharedLimit=0),
                     dict(sharedLimit=True), dict(link_mode='independent')):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                load_engine(self.engine, dict(data, **spec))
            self.assertEqual(engine_data(self.engine), before)

    def test_declared_requirements_must_take_effect_in_every_import_layer(self):
        empty = dict(sample(), shared_limit=0, link_mode='independent')
        empty['channels'][0]['task'] = {}
        for feature in ('sharedLimit', 'perRunLimits', 'burst', 'ramp', 'smoothness', 'linkMode',
                        'toggleTrigger', 'startDelay'):
            with self.subTest(feature=feature), self.assertRaises(ValueError):
                load_engine(self.engine, dict(empty, requires=[feature]))
        empty['channels'][1]['task'] = {'max_clicks': 2}
        with self.assertRaises(ValueError):
            load_engine(self.engine, dict(empty, link_mode='alternate', requires=['perRunLimits']))
        wrapper = dict(schemaVersion=2, requires=['sharedLimit'])
        path = self.home / 'test.json'
        atomic_save(path, dict(wrapper, profile=empty))
        with self.assertRaises(ValueError):
            import_profile(path)
        atomic_save(self.home/'last_session.v2.json', dict(wrapper, session=empty))
        with self.assertRaises(ValueError):
            load_session(self.home)
        atomic_save(self.home/'configs.v2.json', dict(wrapper, profiles=[empty]))
        with self.assertRaises(ValueError):
            load_profiles(self.home)

    def test_delayed_toggle_roundtrip_explicit_summary_and_capability_checks(self):
        data = sample()
        data['channels'][0]['task'].update(trigger_mode='toggle', delay_ms=1250)
        data['channels'][1]['task'].update(trigger_mode='hold', delay_ms=0)
        path = self.home / 'toggle.json'
        export_profile(path, data)
        wrapper = json.loads(path.read_text(encoding='utf-8'))
        self.assertTrue({'toggleTrigger', 'startDelay'} <= set(wrapper['requires']))
        proposed = import_profile(path)
        self.assertEqual(proposed['channels'][1]['task'], {})
        self.assertIn('按一次启动，再按停止', profile_summary(proposed))
        self.assertIn('延时 1.25 秒', profile_summary(proposed))
        self.assertIn('按住运行 → 按一次启动，再按停止', differences(sample(), proposed)[0])
        self.assertIn('→ 按住运行', differences(proposed, sample())[0])
        save_profiles(self.home, [proposed])
        save_session(self.home, proposed)
        self.assertEqual(load_profiles(self.home), [load_session(self.home)])
        self.engine.enabled = True
        load_engine(self.engine, load_session(self.home))
        self.assertFalse(self.engine.enabled)
        self.assertEqual(self.engine.channels[0].task, data['channels'][0]['task'])
        for field in ('trigger_mode', 'delay_ms'):
            malformed = deepcopy(wrapper)
            del malformed['profile']['channels'][0]['task'][field]
            atomic_save(path, malformed)
            with self.assertRaises(ValueError):
                import_profile(path)

    def test_inactive_second_trigger_is_not_advertised_in_alternating_profiles(self):
        data = dict(sample(), link_mode='alternate')
        data['channels'][1]['task'] = dict(trigger_mode='toggle', delay_ms=1000)
        self.assertNotIn('再按停止', profile_summary(data))
        self.assertNotIn('延时', profile_summary(data))
        with self.assertRaises(ValueError):
            load_engine(self.engine, dict(data, requires=['toggleTrigger']))
        active = dict(data, link_mode='independent')
        self.assertIn('随通道一 → 按一次启动，再按停止', differences(data, active)[0])

    def test_engine_validation_failure_does_not_disarm_or_stop_existing_settings(self):
        self.engine.enabled = True
        before = engine_data(self.engine)
        with (patch.object(self.engine, 'configure_tasks', side_effect=ValueError('unsupported')),
              patch.object(self.engine, 'stop_all') as stop, self.assertRaises(ValueError)):
            load_engine(self.engine, sample())
        stop.assert_not_called()
        self.assertTrue(self.engine.enabled)
        self.assertEqual(engine_data(self.engine), before)

    def test_bad_newer_or_missing_version_never_resurrects_legacy(self):
        old = sample('旧版')
        atomic_save(self.home / 'configs.json', [old])
        save_profiles(self.home, [sample('可用')])
        save_profiles(self.home, [sample('新版')])
        latest = self.home / 'configs.v2.json'
        for invalid in (b'{', b'{"schemaVersion":99,"profiles":[]}'):
            latest.write_bytes(invalid)
            with self.assertRaises(ValueError):
                load_profiles(self.home)
            with self.assertRaises(ValueError):
                save_profiles(self.home, [])
            self.assertEqual(latest.read_bytes(), invalid)
        self.assertEqual(preview_backup(self.home, 'profiles')[0]['name'], '可用')
        restore_backup(self.home, 'profiles')
        self.assertEqual(load_profiles(self.home)[0]['name'], '可用')
        self.assertTrue(any(self.home.glob('configs.v2.previous-*.json')))
        latest.unlink()
        with self.assertRaises(ValueError):
            load_profiles(self.home)

    def test_backup_failure_leaves_previous_session_intact(self):
        save_session(self.home, sample())
        path = self.home / 'last_session.v2.json'
        original = path.read_bytes()
        with patch('settings.atomic_save', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                save_session(self.home, sample('另一份'))
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue(backup_path(self.home, 'session').exists())

    def test_portable_export_removes_local_data_and_rejects_new_capabilities(self):
        data = dict(sample(), app_path='PRIVATE_VALUE', history=['PRIVATE_VALUE'],
                    last_used=3214, favorite=True, window_title='PRIVATE_VALUE')
        data['channels'][0]['trigger']['label'] = 'PRIVATE_VALUE'
        path = self.home / 'sample.json'
        export_profile(path, data)
        text = path.read_text(encoding='utf-8')
        self.assertNotIn('PRIVATE_VALUE', text + profile_summary(data))
        portable = import_profile(path)
        self.assertNotIn('hud', portable)
        self.assertNotIn('last_used', portable)
        self.assertEqual(portable['channels'][0]['task']['max_clicks'], 32)
        self.assertEqual(portable['shared_limit'], 38)
        atomic_save(path, dict(portable, requires=['unknownLimit']))
        with self.assertRaises(ValueError):
            import_profile(path)
        with self.assertRaises(ValueError):
            export_profile(self.home / 'last_session.json', data)
        self.assertFalse((self.home / 'configs.v2.json').exists())


class Owner(QWidget):
    def __init__(self, home):
        super().__init__()
        self.home = home
        self.configs = [sample('一'), dict(sample('二'), favorite=True)]
        self.profiles_error = ''
        self.current_profile = ''
        self.live = dict(sample('现场'), hud={'x': 9}, shared_limit=12)
        self.notices = []

    def notify(self, text, error=False):
        self.notices.append((text, error))

    def set_current_profile(self, name):
        self.current_profile = name

    def current_config(self):
        return deepcopy(self.live)

    def apply_config(self, data):
        self.live.update(deepcopy(data))


class ProfilesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.created_app = QApplication.instance() is None
        cls.app = QApplication.instance() or QApplication(['profiles-test'])

    @classmethod
    def tearDownClass(cls):
        if cls.created_app:
            cls.app.shutdown()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.owner = Owner(Path(temp.name).resolve())
        self.addCleanup(self.owner.close)
        self.dialog = Profiles(self.owner)
        self.addCleanup(self.dialog.close)

    def test_search_pin_rename_duplicate_keep_correct_source_index(self):
        d = self.dialog
        before = self.owner.current_config()
        self.assertEqual(d.items.item(0).text(), '二')
        d.search.setText('一')
        d.pin.click()
        self.assertTrue(self.owner.configs[0]['favorite'])
        d.rename_to('二')
        self.assertEqual(len(self.owner.configs), 2)
        d.rename_to('新名字')
        d.duplicate()
        saved = load_profiles(self.owner.home)
        self.assertEqual([p['name'] for p in saved], ['新名字', '二', '新名字 副本'])
        self.assertFalse(saved[2]['favorite'])
        self.assertEqual(self.owner.live, before)

    def test_preview_activation_layout_and_one_level_undo(self):
        before = self.owner.current_config()
        cfg = self.owner.configs[0]
        self.assertTrue(differences(before, cfg))
        self.assertEqual(self.owner.live, before)
        activate_profile(self.owner, cfg)
        self.assertEqual(self.owner.live['hud'], before['hud'])
        self.assertEqual(self.owner.current_profile, '一')
        self.assertGreater(self.owner.configs[0]['last_used'], 0)
        undo_profile(self.owner)
        self.assertEqual(self.owner.live, before)
        self.assertIsNone(self.owner._profile_undo)
        activate_profile(self.owner, cfg, True)
        self.assertEqual(self.owner.live['hud'], cfg['hud'])

    def test_templates_have_no_bindings_and_error_blocks_write(self):
        for template in _templates():
            self.assertTrue(all(c['trigger'] is None for c in template['channels']))
            self.assertTrue(all(c['task'] for c in template['channels']))
        self.owner.profiles_error = '损坏文件'
        self.dialog.store()
        self.assertFalse((self.owner.home / 'configs.v2.json').exists())
        self.assertIn('损坏', self.dialog.help.text())
