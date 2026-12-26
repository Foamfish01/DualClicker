"""Saved profiles and reversible, explicitly confirmed imports."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from time import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QFileDialog, QInputDialog, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu)

from glass import BLUE, MUTED, RED, TEXT, Button, icon, label, painter, row, tool
from settings import (backup_path, export_profile, import_profile, preview_backup,
                      restore_backup, save_profiles, validate_config)
from sheets import Sheet


_MOUSE = {'left': '左键', 'right': '右键', 'middle': '中键'}
_LINK = {'independent': '独立', 'exclusive': '互斥', 'alternate': '交替'}
_SMOOTH = {'slow': '舒缓', 'normal': '标准', 'fast': '灵活'}
_LANES = ('通道一', '通道二')


def _key(t):
    return t['label'] if t else '未绑定'


def _speed(ch):
    lo, hi = ch['cps_low'], ch['cps_high']
    return f'{lo:g}' if lo == hi else f'{lo:g}–{hi:g}'


def _mode(ch):
    if ch['cps_low'] == ch['cps_high']:
        return '定速'
    if ch['mode'] == 'uniform':
        return '均匀随机'
    return '平滑随机' + (' · ' + _SMOOTH[ch['task']['smoothness']] if 'smoothness' in ch['task'] else '')


def _task(ch):
    task = ch['task']
    parts = []
    if 'max_clicks' in task:
        parts.append(f"最多 {task['max_clicks']} 次")
    if 'max_ms' in task:
        parts.append(f"最长 {task['max_ms']/1000:g} 秒")
    if 'burst' in task:
        parts.append(f"{task['burst']} 次 × {task.get('rounds', 1)} 轮")
        if task.get('rounds', 1) > 1:
            parts.append(f"休息 {task['rest_ms']/1000:g} 秒")
    if 'ramp_ms' in task:
        parts.append(f"渐入 {task['ramp_ms']/1000:g} 秒")
    return '，'.join(parts)


def _global(cfg):
    shared = cfg['shared_limit']
    return _LINK[cfg['link_mode']] + (f' · 合计最多 {shared} 次' if shared else '')


def _activation(cfg, index):
    if index == 1 and cfg['link_mode'] == 'alternate':
        return '随通道一'
    task = cfg['channels'][index]['task']
    mode = '按一次启动，再按停止' if task.get('trigger_mode') == 'toggle' else '按住运行'
    if task.get('delay_ms'):
        mode += f"，延时 {task['delay_ms']/1000:g} 秒"
    return mode


def profile_summary(data):
    """Use only canonical task and binding fields, never names, paths or history."""
    cfg = validate_config(data)
    lines = [_global(cfg)]
    for i, ch in enumerate(cfg['channels']):
        if i == 1 and cfg['link_mode'] == 'alternate':
            lines.append(f"通道二　{_MOUSE[ch['click_button']]}，随通道一交替")
            continue
        parts = [f"{_key(ch['trigger'])} → {_MOUSE[ch['click_button']]}", _activation(cfg, i),
                 _speed(ch) + ' CPS', _mode(ch), _task(ch)]
        lines.append(_LANES[i] + '　' + ' · '.join(p for p in parts if p))
    if cfg['master_trigger']:
        lines.append('总开关　' + _key(cfg['master_trigger']))
    return '\n'.join(lines)


def differences(current, candidate, layout=False):
    old, new = validate_config(current), validate_config(candidate)
    changed = []
    # Put trigger behaviour before long task details in the single-line preview.
    for i in range(2):
        before, after = _activation(old, i), _activation(new, i)
        if before != after:
            changed.append(_LANES[i] + '　' + before + ' → ' + after)
    if _global(old) != _global(new):
        changed.append(_global(old) + ' → ' + _global(new))
    for i, (before, after) in enumerate(zip(old['channels'], new['channels'])):
        items = []
        for fn in (_task, _speed, _mode, lambda c: _MOUSE[c['click_button']], lambda c: _key(c['trigger'])):
            left, right = fn(before), fn(after)
            if left != right:
                items.append(f'{left or "不限"} → {right or "不限"}' + (' CPS' if fn is _speed else ''))
        if items:
            changed.append(_LANES[i] + '　' + '，'.join(items))
    if new['master_trigger'] != old['master_trigger']:
        changed.append('总开关　' + _key(old['master_trigger']) + ' → ' + _key(new['master_trigger']))
    if layout and new.get('hud') and new.get('hud') != old.get('hud'):
        changed.append('同时载入悬浮窗布局')
    return changed


def activate_profile(owner, cfg, include_layout=False):
    """Keep a full undo snapshot, including the original local HUD geometry."""
    data = validate_config(cfg)
    if not include_layout:
        data.pop('hud', None)
    undo = deepcopy(owner.current_config()), owner.current_profile
    owner.apply_config(data)
    owner.set_current_profile(cfg['name'])
    owner._profile_undo = undo
    stamp = int(time())
    configs = [dict(c, last_used=stamp) if c['name'] == cfg['name'] else c for c in owner.configs]
    if configs != owner.configs and not getattr(owner, 'profiles_error', ''):
        try:
            save_profiles(owner.home, configs)
        except (ValueError, OSError):
            owner.notify('已载入，最近使用记录未保存', True)
            return
        owner.configs = configs
    owner.notify('已载入「' + cfg['name'] + '」')


def undo_profile(owner):
    previous = getattr(owner, '_profile_undo', None)
    if previous:
        data, name = previous
        owner.apply_config(data)
        owner.set_current_profile(name if any(c['name'] == name for c in owner.configs) else '')
        owner._profile_undo = None
        owner.notify('已撤销方案切换')


def _field(placeholder):
    box = QLineEdit()
    box.setObjectName('config')
    box.setAccessibleName(placeholder)
    box.setPlaceholderText(placeholder)
    box.setMaxLength(80)
    box.setFixedHeight(40)
    return box


def _templates():
    # Templates deliberately contain no active key bindings.
    for name, low, high, task in (('一键双击', 10, 10, {'trigger_mode': 'toggle', 'max_clicks': 2}),
                                  ('一键三击', 10, 10, {'trigger_mode': 'toggle', 'max_clicks': 3}),
                                  ('定速练习', 6, 6, {'max_clicks': 30}),
                                  ('限时练习', 8, 12, {'max_ms': 10000}),
                                  ('三轮练习', 8, 12, {'burst': 10, 'rounds': 3, 'rest_ms': 1000})):
        yield validate_config(dict(name=name, channels=[
            dict(click_button='left', cps_low=low, cps_high=high, task=task),
            dict(click_button='right', cps_low=low, cps_high=high, task=dict(task))]))


class Profiles(Sheet):
    def __init__(self, owner):
        super().__init__(owner, '配置方案', 494)
        self.owner = owner
        self.confirm = None
        self.with_layout = ((owner.home / 'configs.json').exists() and
                            not (owner.home / 'configs.v2.json').exists())
        self.recent_first = False
        self.pin = tool('pin', '固定方案', self.toggle_pin, size=36)
        self.pin.setCheckable(True)
        self.more = Button('更多', style='mode', height=36)
        self.more.setFixedWidth(60)
        self.more.clicked.connect(self.menu)
        title = self.stack.itemAt(0).layout()
        title.insertWidget(title.count() - 1, self.more)
        self.search = _field('搜索方案')
        self.search.setClearButtonEnabled(True)
        bar = row()
        bar.addWidget(self.search, 1)
        bar.addWidget(self.pin)
        self.stack.addLayout(bar)
        self.items = QListWidget()
        self.items.setFixedHeight(156)
        self.items.setAccessibleName('已保存的方案')
        self.stack.addWidget(self.items)
        self.preview = label('', 14, 500, TEXT)
        self.stack.addWidget(self.preview)
        self.help = label('', 14, 500, RED)
        self.help.setWordWrap(True)
        self.stack.addWidget(self.help)
        self.name = _field('新方案名称')
        self.stack.addWidget(self.name)
        buttons = row()
        self.delete = tool('trash', '删除方案', self.remove, size=40, accent=RED)
        self.load = Button('载入', 'folder')
        self.save = Button('保存当前', 'save', 'main', 42)
        self.restore = Button('检查备份', 'folder')
        self.restore.clicked.connect(self.recover)
        self.load.clicked.connect(self.apply)
        self.save.clicked.connect(self.store)
        buttons.addWidget(self.delete)
        buttons.addWidget(self.load, 1)
        buttons.addWidget(self.save, 1)
        buttons.addWidget(self.restore, 1)
        self.stack.addLayout(buttons)
        self.search.textChanged.connect(self.populate)
        self.search.returnPressed.connect(self.focus_result)
        self.items.currentRowChanged.connect(self.selection)
        self.items.itemActivated.connect(self.apply)
        self.name.textChanged.connect(self.reset_prompt)
        self.name.returnPressed.connect(self.store)
        self.populate()
        if self.owner.current_profile and self.owner.profile_dirty():
            self.name.setText(self.owner.current_profile)
        if self.owner.configs:
            self.search.setFocus()
        else:
            self.name.setFocus()

    @property
    def error(self):
        return getattr(self.owner, 'profiles_error', '')

    def focus_result(self):
        if self.items.currentItem():
            self.items.setFocus()

    def reset_prompt(self):
        self.confirm = None
        self.help.clear()
        self.help.hide()
        if self.error:
            self.feedback(self.error)

    def feedback(self, text):
        self.help.setText(text)
        self.help.show()
        self.adjustSize()

    def _idx(self):
        item = self.items.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _selected(self):
        index = self._idx()
        return self.owner.configs[index] if index is not None else None

    def populate(self, *_, select=None):
        items = self.owner.configs
        word = self.search.text().strip().casefold()
        indices = [i for i, c in enumerate(items) if word in c['name'].casefold()]
        indices.sort(key=lambda i: (not self.recent_first and items[i].get('favorite', False),
                                    items[i].get('last_used', 0)), reverse=True)
        self.items.blockSignals(True)
        self.items.clear()
        row_to_select = 0
        for i in indices:
            profile = items[i]
            active = self.owner.current_profile == profile['name']
            suffix = '  ·  已修改' if active and self.owner.profile_dirty() else '  ·  当前' if active else ''
            item = QListWidgetItem(profile['name']+suffix)
            item.setData(Qt.UserRole, i)
            item.setToolTip(profile['name'])
            if profile.get('favorite'):
                pixmap = QPixmap(36, 36)
                pixmap.fill(Qt.transparent)
                p = painter(pixmap)
                icon(p, 'pin', 18, 18, 32, BLUE)
                p.end()
                pixmap.setDevicePixelRatio(2)
                item.setIcon(QIcon(pixmap))
            if select == profile['name']:
                row_to_select = self.items.count()
            self.items.addItem(item)
        if indices:
            self.items.setCurrentRow(row_to_select)
        self.items.blockSignals(False)
        for field in (self.search, self.pin, self.load, self.delete):
            field.setVisible(bool(items) and not self.error)
        self.items.setVisible(bool(items) and not self.error)
        self.name.setVisible(not self.error)
        self.save.setVisible(not self.error)
        self.restore.setVisible(bool(self.error))
        self.selection()
        self.adjustSize()

    def selection(self, *_):
        cfg = self._selected()
        self.reset_prompt()
        self.pin.setChecked(bool(cfg and cfg.get('favorite')))
        self.pin.setToolTip('取消固定' if self.pin.isChecked() else '固定方案')
        for w in (self.load, self.delete, self.pin):
            w.setEnabled(bool(cfg))
        lines = differences(self.owner.current_config(), cfg, self.with_layout) if cfg else []
        if not cfg and self.search.text().strip():
            lines.append('没有匹配的方案')
        self.preview.setVisible(bool(lines) and not self.error)
        full = '\n'.join(lines)
        short = ' · '.join(lines)
        self.preview.setToolTip(full)
        self.preview.setText(self.preview.fontMetrics().elidedText(short, Qt.ElideRight, self.width()-58))
        self.adjustSize()

    def verify(self, action, index):
        if self.confirm == (action, index):
            return True
        self.confirm = (action, index)
        self.feedback(f'再次点击确认{action}「{self.owner.configs[index]["name"]}」')
        return False

    def _commit(self, configs):
        if self.error:
            self.feedback(self.error)
            return False
        try:
            save_profiles(self.owner.home, configs)
        except (OSError, ValueError) as exc:
            self.feedback('保存失败 · ' + str(exc))
            return False
        self.owner.configs = configs
        return True

    def _unique(self, base):
        names = {c['name'] for c in self.owner.configs}
        if base and base not in names:
            return base
        for i in range(1, len(names)+2):
            suffix = str(i)
            name = (base or '方案')[:80-len(suffix)] + suffix
            if name not in names:
                return name

    def store(self):
        configs = self.owner.configs.copy()
        name = self.name.text().strip() or self._unique('')
        data = dict(self.owner.current_config(), name=name, last_used=int(time()))
        index = next((i for i, cfg in enumerate(configs) if cfg['name'] == name), None)
        if index is not None:
            if not self.verify('覆盖', index):
                return
            data['favorite'] = configs[index].get('favorite', False)
            configs[index] = data
        else:
            configs.append(data)
        if self._commit(configs):
            self.owner.set_current_profile(name)
            self.owner.notify('已保存「' + name + '」')
            self.accept()

    def apply(self, *_):
        cfg = self._selected()
        if cfg is None or self.error:
            return
        try:
            activate_profile(self.owner, cfg, self.with_layout)
        except (OSError, ValueError) as exc:
            self.feedback(str(exc))
            return
        self.accept()

    def undo(self):
        try:
            undo_profile(self.owner)
        except (ValueError, OSError) as exc:
            self.feedback(str(exc))
            return
        self.accept()

    def remove(self):
        idx = self._idx()
        if idx is None or not self.verify('删除', idx):
            return
        configs = self.owner.configs.copy()
        removed = configs.pop(idx)
        if self._commit(configs):
            if self.owner.current_profile == removed['name']:
                self.owner.set_current_profile('')
            self.search.clear()
            self.populate()

    def toggle_pin(self):
        idx = self._idx()
        if idx is None:
            return
        configs = self.owner.configs.copy()
        cfg = configs[idx]
        configs[idx] = dict(cfg, favorite=not cfg.get('favorite'))
        if self._commit(configs):
            self.populate(select=cfg['name'])
        else:
            self.pin.setChecked(bool(cfg.get('favorite')))

    def rename(self):
        cfg = self._selected()
        if cfg is None:
            return
        text, ok = QInputDialog.getText(self, '重命名', '方案名称', text=cfg['name'])
        if ok:
            self.rename_to(text)

    def rename_to(self, name):
        idx = self._idx()
        name = name.strip()
        if idx is None or not name:
            return
        configs = self.owner.configs.copy()
        prior = configs[idx]['name']
        if any(i != idx and c['name'] == name for i, c in enumerate(configs)):
            self.feedback('已有同名方案，请换一个名称')
            return
        configs[idx] = dict(configs[idx], name=name)
        if self._commit(configs):
            if self.owner.current_profile == prior:
                self.owner.set_current_profile(name)
            self.search.clear()
            self.populate(select=name)

    def duplicate(self):
        cfg = self._selected()
        if cfg:
            name = self._unique(cfg['name'][:77] + ' 副本')
            self._insert(dict(deepcopy(cfg), name=name, favorite=False, last_used=0))

    def _insert(self, cfg):
        if self._commit([*self.owner.configs, cfg]):
            self.search.clear()
            self.populate(select=cfg['name'])
            return True
        return False

    def menu(self):
        popup = QMenu(self)
        cfg = self._selected()
        if getattr(self.owner, '_profile_undo', None):
            popup.addAction('撤销上次切换', self.undo)
            popup.addSeparator()
        if self.owner.configs and not self.error:
            recent = popup.addAction('最近使用优先')
            recent.setCheckable(True)
            recent.setChecked(self.recent_first)
            recent.triggered.connect(self.sort_recent)
            layout = popup.addAction('同时载入悬浮窗布局')
            layout.setCheckable(True)
            layout.setChecked(self.with_layout)
            layout.triggered.connect(self.set_layout)
            popup.addSeparator()
        if cfg and not self.error:
            popup.addAction('重命名', self.rename)
            popup.addAction('复制方案', self.duplicate)
            popup.addAction('复制方案摘要', lambda: self.copy_summary(cfg))
            popup.addAction('导出选中方案…', lambda: self.export(cfg))
            popup.addSeparator()
        if not self.error:
            templates = popup.addMenu('从模板新建')
            for template in _templates():
                templates.addAction(template['name'], lambda _=False, t=template: self.propose(t, '从模板新建'))
            popup.addAction('导入方案…', self.choose_file)
        popup.addAction('导出当前参数…', self.export_current)
        popup.addAction('存储位置', self.storage)
        if backup_path(self.owner.home, 'profiles').is_file():
            popup.addAction('从备份恢复…', self.recover)
        popup.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))
        popup.deleteLater()

    def set_layout(self, checked):
        self.with_layout = checked
        self.selection()

    def sort_recent(self, checked):
        self.recent_first = checked
        self.populate()

    def copy_summary(self, cfg):
        QApplication.clipboard().setText(profile_summary(cfg))
        self.owner.notify('已复制方案摘要')

    def export_current(self):
        self.export(dict(self.owner.current_config(), name=self.owner.current_profile or '当前方案'))

    def export(self, cfg):
        path, _ = QFileDialog.getSaveFileName(self, '导出方案', 'DualClicker.json', 'JSON (*.json)')
        if path:
            try:
                export_profile(Path(path), cfg)
                self.owner.notify('已导出方案')
            except (ValueError, OSError) as exc:
                self.feedback(str(exc))

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, '导入方案', '', 'JSON (*.json)')
        if path:
            try:
                self.propose(import_profile(Path(path)), '导入方案')
            except (ValueError, OSError) as exc:
                self.feedback(str(exc))

    def propose(self, cfg, title):
        dlg = Sheet(self, title, 472)
        name = _field('方案名称')
        name.setText(self._unique(cfg['name']))
        dlg.stack.addWidget(name)
        text = profile_summary(cfg)
        if title == '导入方案':
            text += '\n\n只保留按键、速度与任务，排除本机布局和使用记录。'
        if cfg['name'] != name.text():
            text += '\n原名称已使用，保存为新方案。'
        self._paragraph(dlg, text)
        error = self._paragraph(dlg, '', RED)
        error.hide()
        add = Button('添加方案', 'save', 'main')
        dlg.stack.addWidget(add)

        def commit():
            chosen = name.text().strip()
            if not chosen or any(c['name'] == chosen for c in self.owner.configs):
                error.setText('请填写未使用的方案名称')
                error.show()
                dlg.adjustSize()
            elif self._insert(dict(cfg, name=chosen)):
                dlg.accept()
            else:
                error.setText(self.help.text())
                error.show()
                dlg.adjustSize()

        add.clicked.connect(commit)
        name.returnPressed.connect(commit)
        dlg.exec()

    def _paragraph(self, dlg, text, ink=TEXT):
        info = label(text, 14, 500, ink)
        info.setWordWrap(True)
        info.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        dlg.stack.addWidget(info)
        return info

    def storage(self):
        home = self.owner.home
        path = home / 'configs.v2.json'
        dlg = Sheet(self, '存储位置')
        self._paragraph(dlg, str(home))
        if path.exists():
            saved = datetime.fromtimestamp(path.stat().st_mtime).strftime('%Y-%m-%d %H:%M')
            self._paragraph(dlg, '方案上次保存　' + saved, MUTED)
        elif (home / 'configs.json').exists():
            self._paragraph(dlg, '下次保存将建立新版方案文件，保留旧文件。', MUTED)
        export = Button('导出当前参数…')
        export.clicked.connect(self.export_current)
        dlg.stack.addWidget(export)
        dlg.exec()

    def recover(self):
        try:
            preview = preview_backup(self.owner.home, 'profiles')
        except (ValueError, OSError) as exc:
            self.feedback('无法读取备份 · ' + str(exc))
            return
        dlg = Sheet(self, '恢复方案')
        self._paragraph(dlg, f'备份中有 {len(preview)} 个方案。恢复前会保留现有文件。')
        if preview:
            items = QListWidget()
            items.addItems([c['name'] for c in preview])
            items.setFixedHeight(140)
            dlg.stack.addWidget(items)
        restore = Button('恢复这份备份', style='main')
        restore.clicked.connect(dlg.accept)
        dlg.stack.addWidget(restore)
        if dlg.exec():
            try:
                self.owner.configs = restore_backup(self.owner.home, 'profiles')
            except (OSError, ValueError) as exc:
                self.feedback('恢复失败 · ' + str(exc))
                return
            self.owner.profiles_error = ''
            self.owner.set_current_profile('')
            self.search.clear()
            self.populate()
