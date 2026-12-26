"""Portable configuration, versioned snapshots, and portable single-profile files."""
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from click_engine import identity, limits
from timing import validate_tasks


_FILES = {'profiles': 'configs', 'session': 'last_session'}
_MAX_BYTES = 4 * 1024 * 1024
_MAX_PROFILES = 500
_ENGINE_FIELDS = {'master_trigger', 'channels', 'link_mode', 'shared_limit'}
_PRIVATE = {'window', 'hud', 'pinned', 'favorite', 'last_used', 'target', 'target_app',
            'screen', 'screen_id', 'layout', 'path', 'window_title', 'app_path', 'history'}
_CAPABILITIES = {'perRunLimits', 'sharedLimit', 'linkMode', 'smoothness', 'ramp', 'burst',
                 'toggleTrigger', 'startDelay'}
_KEY_NAMES = set(('backspace caps_lock delete down end enter home insert left num_lock page_down '
                  'page_up pause print_screen right scroll_lock space tab up menu media_play_pause '
                  'media_volume_mute media_volume_down media_volume_up media_previous media_next').split())
_KEY_NAMES.update(f'f{i}' for i in range(1, 25))


def config_dir():
    home = Path(sys.executable if getattr(sys, 'frozen', False) else __file__).resolve().parent
    fallback = Path(os.environ.get('APPDATA', Path.home())) / 'DualClicker'
    try:
        with NamedTemporaryFile(dir=home):
            pass
    except OSError:
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback
    # Reuse an existing fallback directory without copying over a portable install.
    for suffix in ('.v2.json', '.json'):
        for root in (home, fallback):
            if any((root / (stem + suffix)).is_file() for stem in _FILES.values()):
                return root
    return home


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('重复字段')
        result[key] = value
    return result


def _read(path):
    with path.open('rb') as f:
        raw = f.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError(f'{path.name} 超过 4 MB')
    try:
        return json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f'{path.name} 内容损坏') from exc


def read_json(path, default):
    try:
        data = _read(path)
    except FileNotFoundError:
        return default
    except OSError as exc:
        raise ValueError(f'无法读取 {path.name}，请检查文件权限') from exc
    if not isinstance(data, type(default)):
        raise ValueError(f'{path.name} 格式错误')
    return data


def atomic_save(path, data):
    """Verify the same-directory write before replacing a known-good file."""
    temp = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                prefix=path.stem+'-', suffix='.tmp', delete=False) as f:
            temp = Path(f.name)
            json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        _read(temp)
        temp.replace(path)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def clean_trigger(t):
    if not isinstance(t, dict):
        return None
    if t.get('kind') == 'mouse':
        names = dict(left='鼠标左键', right='鼠标右键', middle='鼠标中键',
                     x1='鼠标侧键1', x2='鼠标侧键2')
        key = t.get('button')
        if isinstance(key, str) and key in names:
            return dict(kind='mouse', button=key, label=names[key])
    if t.get('kind') == 'key' and sum(t.get(k) is not None for k in ('key', 'char', 'vk')) == 1:
        key, vk, char = t.get('key'), t.get('vk'), t.get('char')
        if isinstance(key, str) and key in _KEY_NAMES:
            labels = {'left': '←', 'right': '→', 'up': '↑', 'down': '↓', 'page_up': 'PageUp',
                      'page_down': 'PageDown', 'space': 'Space', 'enter': 'Enter', 'tab': 'Tab',
                      'delete': 'Del', 'backspace': 'Backspace', 'caps_lock': 'Caps'}
            return dict(kind='key', key=key, label=labels.get(key, key.upper()))
        if type(vk) is int and 0 < vk < 256 and vk != 27:
            return dict(kind='key', vk=vk, label=f'VK {vk}')
        if isinstance(char, str) and len(char) == 1 and char.isprintable():
            return dict(kind='key', char=char, label=char.upper())
    return None


def _trigger(raw, seen, target):
    if raw is None:
        return None
    if not isinstance(raw, dict) or raw.keys() - {'kind', 'label', 'button', 'key', 'char', 'vk'}:
        raise ValueError(f'{target}按键格式错误')
    val = clean_trigger(raw)
    if val is None:
        raise ValueError(f'{target}按键无效，请重新绑定')
    token = identity(val)
    if token in seen:
        raise ValueError(f'{target}与{seen[token]}的按键冲突')
    seen[token] = target
    return val


def _check_features(cfg):
    requires = cfg.get('requires', [])
    if not isinstance(requires, list) or any(not isinstance(r, str) or r not in _CAPABILITIES
                                             for r in requires):
        raise ValueError('方案要求的功能超出当前版本，无法安全载入')
    if cfg.get('schemaVersion', 2) != 2:
        raise ValueError('配置版本不受支持')


def _features(cfg):
    """Describe effective behaviour, not just the presence of a JSON key."""
    enabled = set()
    if cfg['shared_limit'] > 0:
        enabled.add('sharedLimit')
    if cfg['link_mode'] != 'independent':
        enabled.add('linkMode')
    active = cfg['channels'][:1] if cfg['link_mode'] == 'alternate' else cfg['channels']
    for ch in active:
        task = ch['task']
        if task.get('max_clicks') or task.get('max_ms'):
            enabled.add('perRunLimits')
        for field, feature in (('ramp_ms', 'ramp'), ('burst', 'burst'), ('smoothness', 'smoothness'),
                               ('trigger_mode', 'toggleTrigger'), ('delay_ms', 'startDelay')):
            if task.get(field):
                enabled.add(feature)
    return enabled


def _require(requires, config):
    if set(requires) - _features(config):
        raise ValueError('方案声明的限制或功能缺少有效设置，无法安全载入')


def validate_config(cfg):
    """Validate the entire operation before touching live engine state."""
    if not isinstance(cfg, dict):
        raise ValueError('配置格式错误')
    _check_features(cfg)
    cfg = cfg.copy()
    for alias, canonical in (('sharedLimit', 'shared_limit'), ('linkMode', 'link_mode')):
        if alias in cfg:
            if canonical in cfg:
                raise ValueError('方案中含重复的双路限制或模式')
            cfg[canonical] = cfg.pop(alias)
    if cfg.keys() - _ENGINE_FIELDS - _PRIVATE - {'name', 'schemaVersion', 'requires'}:
        raise ValueError('方案含未支持的字段，无法安全载入')
    channels = cfg.get('channels')
    if not isinstance(channels, list) or len(channels) != 2 or not all(
            isinstance(c, dict) for c in channels):
        raise ValueError('配置缺少通道信息')
    seen = {}
    result = dict(cfg, master_trigger=_trigger(cfg.get('master_trigger'), seen, '总开关'),
                  link_mode=cfg.get('link_mode', 'independent'),
                  shared_limit=cfg.get('shared_limit', 0), channels=[])
    tasks = []
    for i, data in enumerate(channels):
        name = ('通道一', '通道二')[i]
        unknown = data.keys() - {'trigger', 'click_button', 'mode', 'cps_low', 'cps_high',
                                 'task', 'maxClicks', 'maxMs'}
        if unknown:
            raise ValueError(f'{name}包含无法识别的参数')
        trigger = _trigger(data.get('trigger'), seen, name)
        output = data.get('click_button', ('left', 'right')[i])
        if output not in ('left', 'right', 'middle'):
            raise ValueError(f'{name}点击键无效')
        if trigger and trigger.get('button') == output:
            raise ValueError(f'{name}触发键和点击键不能相同')
        mode = data.get('mode', 'smooth')
        if mode not in ('smooth', 'uniform'):
            raise ValueError(f'{name}随机方式无效')
        low, high = data.get('cps_low', 20.), data.get('cps_high', 30.)
        if not all(type(v) in (int, float) and 1 <= v <= 100 and math.isfinite(v)
                   for v in (low, high)) or low > high:
            raise ValueError(f'{name}速度范围无效')
        raw = data.get('task', {})
        if not isinstance(raw, dict):
            raise ValueError(f'{name}任务格式错误')
        task = raw.copy()
        for old, field in (('maxClicks', 'max_clicks'), ('maxMs', 'max_ms')):
            if old in data:
                if field in task:
                    raise ValueError(f'{name}限额重复')
                task[field] = data[old]
        tasks.append(task)
        low, high = limits(low, high)
        result['channels'].append(dict(click_button=output, trigger=trigger,
                                       cps_low=low, cps_high=high, mode=mode))
    if not isinstance(result['link_mode'], str):
        raise ValueError('双通道模式无效')
    first, second = result['channels']
    if (result['link_mode'] == 'alternate' and first['trigger']
            and first['trigger'].get('button') == second['click_button']):
        raise ValueError('交替模式的触发键不能与任一路点击键相同')
    checked = validate_tasks(tasks, result['link_mode'], result['shared_limit'])
    for channel, task in zip(result['channels'], checked):
        channel['task'] = task
    _require(cfg.get('requires', []), result)
    return result


def load_engine(engine, cfg):
    data = validate_config(cfg)
    with engine.lock:
        # configure_tasks validates first, then stops both runs under this same lock.
        engine.configure_tasks([c['task'] for c in data['channels']],
                               data['link_mode'], data['shared_limit'])
        engine.enabled = False
        engine.master = data['master_trigger']
        for ch, spec in zip(engine.channels, data['channels']):
            ch.button = spec['click_button']
            ch.rates = spec['cps_low'], spec['cps_high']
            ch.mode = spec['mode']
            ch.trigger = spec['trigger']


def engine_data(engine):
    with engine.lock:
        return dict(master_trigger=deepcopy(engine.master), link_mode=engine.link_mode,
                    shared_limit=engine.shared_limit, channels=[
            dict(trigger=deepcopy(c.trigger), click_button=c.button, cps_low=c.rates[0],
                 cps_high=c.rates[1], mode=c.mode, task=dict(c.task)) for c in engine.channels])


def _named(profile):
    profile = validate_config(profile)
    name = profile.get('name')
    if (not isinstance(name, str) or not name.strip() or len(name) > 80
            or any(not char.isprintable() and char != '　' for char in name)):
        raise ValueError('方案名称无效')
    if type(profile.get('favorite', False)) is not bool or type(profile.get('last_used', 0)) is not int:
        raise ValueError('方案记录格式错误')
    return profile


def _checked(kind, data):
    if kind == 'session':
        return validate_config(data) if data != {} else {}
    if not isinstance(data, list) or len(data) > _MAX_PROFILES:
        raise ValueError('方案列表无效或超过 500 项')
    items = [_named(item) for item in data]
    if len({p['name'] for p in items}) != len(items):
        raise ValueError('存在同名方案，无法安全载入')
    return items


def backup_path(home, kind):
    return Path(home) / (_FILES[kind] + '.v2.bak.json')


def _path(home, kind):
    return Path(home) / (_FILES[kind] + '.v2.json')


def _envelope(path, kind):
    data = _read(path)
    if not isinstance(data, dict) or data.get('schemaVersion') != 2 or kind not in data:
        raise ValueError(f'{path.name} 版本或格式不受支持')
    _check_features(data)
    if data.keys() - {'schemaVersion', 'generation', 'requires', kind}:
        raise ValueError(f'{path.name} 含未支持的字段')
    generation = data.get('generation', 0)
    if type(generation) is not int or generation < 0:
        raise ValueError(f'{path.name} 版本记录无效')
    content = _checked(kind, data[kind])
    if not content and (kind == 'session' or data.get('requires')):
        raise ValueError(f'{path.name} 缺少有效配置')
    if data.get('requires'):
        for cfg in content if kind == 'profiles' else [content]:
            _require(data['requires'], cfg)
    return content, generation


def _load(home, kind):
    path = _path(home, kind)
    try:
        return _envelope(path, kind)[0]
    except FileNotFoundError:
        if backup_path(home, kind).exists():
            raise ValueError(f'{path.name} 缺失，请先恢复备份')
        legacy = path.with_name(_FILES[kind] + '.json')
        data = read_json(legacy, [] if kind == 'profiles' else {})
        return _checked(kind, data)


def load_session(home):
    return _load(home, 'session')


def load_profiles(home):
    return _load(home, 'profiles')


def _save(home, kind, data):
    # Each operation changes just one complete document. A session embeds
    # both channels and all limits, never a reference to a mutable profile.
    new = _checked(kind, data)
    path = _path(home, kind)
    backup = backup_path(home, kind)
    if path.exists():
        previous, generation = _envelope(path, kind)
        if previous == new:
            return
        atomic_save(backup, dict(schemaVersion=2, generation=generation, **{kind: previous}))
    else:
        _load(home, kind)  # Require an explicit recovery for unreadable or missing data.
        generation = 0
    record = dict(schemaVersion=2, generation=generation + 1, **{kind: new})
    if not generation and not backup.exists():
        atomic_save(backup, record)
    atomic_save(path, record)


def save_session(home, data):
    if not data:
        raise ValueError('会话缺少有效配置')
    _save(home, 'session', data)


def save_profiles(home, configs):
    _save(home, 'profiles', configs)


def preview_backup(home, kind):
    return _envelope(backup_path(home, kind), kind)[0]


def restore_backup(home, kind):
    data, generation = _envelope(backup_path(home, kind), kind)
    path = _path(home, kind)
    if path.exists():
        # Even a malformed/newer document must remain recoverable after an explicit restore.
        with NamedTemporaryFile(dir=path.parent, prefix=path.stem+'.previous-',
                                suffix='.json', delete=False) as out:
            with path.open('rb') as source:
                while block := source.read(65536):
                    out.write(block)
    atomic_save(path, dict(schemaVersion=2, generation=generation+1, **{kind: data}))
    return data


def _portable(data):
    profile = _named(data)
    return {field: profile[field] for field in ('name', 'channels', 'master_trigger',
                                                'link_mode', 'shared_limit')}


def export_profile(path, data):
    path = Path(path)
    if path.name.lower() in {stem + suffix for stem in (*_FILES.values(), 'preferences')
                             for suffix in ('.json', '.v2.json', '.v2.bak.json')}:
        raise ValueError('请另选文件名，避免覆盖程序配置')
    profile = _portable(data)
    atomic_save(path, dict(schemaVersion=2, profile=profile, requires=sorted(_features(profile))))


def import_profile(path):
    """Return one validated, sanitized proposal. Never mutate current settings."""
    data = _read(Path(path))
    if not isinstance(data, dict):
        raise ValueError('请选择单个方案文件')
    _check_features(data)
    requires = data.get('requires', [])
    if 'profile' in data:
        if data.keys() - {'schemaVersion', 'profile', 'requires'}:
            raise ValueError('导入包包含未知字段')
        data = data['profile']
    result = _portable(data)
    _require(requires, result)
    return result
