"""Portable settings with backwards-compatible trigger records and atomic writes."""
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from click_engine import limits


def config_dir():
    home = Path(sys.executable if getattr(sys, 'frozen', False) else __file__).resolve().parent
    legacy = Path(os.environ.get('APPDATA', Path.home())) / 'DualClicker'
    try:
        with NamedTemporaryFile(dir=home):
            pass
    except OSError:
        legacy.mkdir(parents=True, exist_ok=True)
        return legacy
    for name in ['configs.json', 'last_session.json']:
        if not (home/name).exists() and (legacy/name).is_file():
            try:
                (home/name).write_bytes((legacy/name).read_bytes())
            except OSError:
                pass
    return home


def read_json(path, default):
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        if isinstance(data, type(default)):
            return data
    except FileNotFoundError:
        return default
    except (ValueError, OSError):
        pass
    raise ValueError(f'无法读取 {path.name}，请检查文件内容和权限')


def atomic_save(path, data):
    temp = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                prefix=path.stem+'-', suffix='.tmp', delete=False) as f:
            temp = Path(f.name)
            json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)
        temp.replace(path)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def clean_trigger(t):
    if not isinstance(t, dict):
        return None
    name = t.get('label')
    if t.get('kind') == 'mouse':
        names = dict(left='鼠标左键', right='鼠标右键', middle='鼠标中键',
                     x1='鼠标侧键1', x2='鼠标侧键2')
        key = t.get('button')
        if isinstance(key, str) and key in names:
            return dict(kind='mouse', button=key, label=names[key])
    if t.get('kind') == 'key':
        for field in ('key', 'vk', 'char'):
            value = t.get(field)
            if field == 'vk':
                if not isinstance(value, int) or not 0 < value < 256:
                    continue
            elif not isinstance(value, str) or not value or value == 'esc':
                continue
            return {'kind': 'key', field: value, 'label': str(name or value)[:32]}
    return None


def load_engine(engine, cfg):
    channels = cfg.get('channels')
    if not isinstance(channels, list) or len(channels) != 2 or not all(
            isinstance(c, dict) for c in channels):
        raise ValueError('配置缺少通道信息')
    with engine.lock:
        engine.stop_all()
        engine.master = clean_trigger(cfg.get('master_trigger'))
        for ch in engine.channels:
            ch.trigger = None
        for i, (ch, data) in enumerate(zip(engine.channels, channels)):
            out = data.get('click_button')
            ch.button = out if out in ('left', 'right', 'middle') else ('left', 'right')[i]
            ch.rates = limits(data.get('cps_low'), data.get('cps_high'))
            ch.mode = 'uniform' if data.get('mode') == 'uniform' else 'smooth'
            error = engine.bind(i, clean_trigger(data.get('trigger')))
            if error:
                engine.events.put(('error', error+'，请重新绑定'))


def engine_data(engine):
    with engine.lock:
        return {'master_trigger': engine.master, 'channels': [
            dict(trigger=c.trigger, click_button=c.button, cps_low=c.rates[0],
                 cps_high=c.rates[1], mode=c.mode) for c in engine.channels]}
