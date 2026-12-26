"""One theme for the app, sheets and tray, independent of Windows input."""
from pathlib import Path
from PySide6.QtCore import Qt, QVariantAnimation
from PySide6.QtGui import QPalette, QColor
from PySide6.QtWidgets import QApplication, QLabel
import glass


THEMES = {'system': '跟随系统', 'light': '浅色', 'dark': '深色'}
QUALITY = {'auto': '自动', 'fine': '精细', 'balanced': '均衡', 'flat': '兼容'}


def apply(options):
    app = QApplication.instance()
    theme = options.get('theme', 'system')
    dark = theme == 'dark' or (theme == 'system' and
                               app.styleHints().colorScheme() == Qt.ColorScheme.Dark)
    glass.DARK = dark
    glass.REDUCED = bool(options.get('reduced'))
    glass.SOLID = bool(options.get('solid'))
    level = options.get('quality', 'auto')
    if level not in QUALITY or level == 'auto':
        level = 'balanced' if app.primaryScreen().devicePixelRatio() > 2 else 'fine'
    glass.QUALITY = 'flat' if glass.SOLID else level
    palette = QPalette(app.style().standardPalette())
    ink, text, accent = map(glass.tone, (glass.INK, glass.TEXT, glass.BLUE))
    panel, base, border, hover, selected = (
        ('#1a2a40', '#22364f', '#415978', '#2d435f', '#344e71') if dark else
        ('#f6faff', '#f9fcff', '#c5d7e9', '#e8f2ff', '#dceaff'))
    for role, value in [(QPalette.Window, panel), (QPalette.Text, ink), (QPalette.Base, base),
                        (QPalette.WindowText, text), (QPalette.Button, base),
                        (QPalette.ButtonText, ink), (QPalette.Highlight, '#225dc8'),
                        (QPalette.PlaceholderText, glass.tone(glass.MUTED)),
                        (QPalette.HighlightedText, '#ffffff')]:
        palette.setColor(role, QColor(value))
    app.setPalette(palette)
    icons = (Path(__file__).resolve().parent / 'assets').as_posix()
    field = base if glass.SOLID else ('rgba(16,32,52,116)' if dark else 'rgba(255,255,255,132)')
    control = base if glass.QUALITY == 'flat' else 'transparent'
    edge = border if glass.QUALITY == 'flat' else ('rgba(198,224,255,45)' if dark else 'rgba(65,101,144,42)')
    app.setStyleSheet(f"""
QMenu, QComboBox, QAbstractItemView, QCheckBox, QTabBar, QSpinBox, QLineEdit,
QPlainTextEdit, QTextEdit, QToolTip {{ font-family: "Microsoft YaHei"; }}
QToolTip, QMenu, QComboBox QAbstractItemView {{
    background: {panel}; color: {ink}; border: 1px solid {border};
    padding: 5px; border-radius: 8px; font-size: 14px;
}}
QMenu::item {{ padding: 8px 22px; border-radius: 6px; }}
QMenu::item:selected, QTabBar::tab:hover {{ background: {hover}; color: {accent}; }}
QMenu::separator {{ height: 1px; margin: 5px 9px; background: {border}; }}
QListWidget, QLineEdit#config, QComboBox, QSpinBox, QDoubleSpinBox#seconds,
QPlainTextEdit, QTextEdit {{
    background: {field}; border: 1px solid {border}; border-radius: 9px;
    color: {ink}; padding: 6px 9px; outline: none; selection-background-color: #2467ed;
}}
QComboBox, QSpinBox, QDoubleSpinBox#seconds, QLineEdit#config {{
    background: {control}; border: 1px solid {edge}; border-radius: 11px;
}}
QListWidget:focus, QLineEdit#config:focus, QComboBox:focus, QSpinBox:focus,
QDoubleSpinBox#seconds:focus, QPlainTextEdit:focus {{ border: 1px solid {accent}; }}
QListWidget::item {{padding: 8px 10px; border-radius: 8px;}}
QListWidget::item:selected, QTabBar::tab:selected {{background: {selected}; color: {accent};}}
QListWidget::item:hover:!selected {{background: {hover};}}
QCheckBox {{ spacing: 10px; color: {text}; min-height: 28px; }}
QCheckBox::indicator {{ width: 17px; height: 17px; border: 1px solid {border};
  background: {base}; border-radius: 6px; }}
QCheckBox::indicator:checked {{ image: url("{icons}/check.svg"); background: #2167e1; border-color: #2167e1; }}
QCheckBox::indicator:focus, QCheckBox::indicator:hover {{ border: 1px solid {accent}; }}
QComboBox::drop-down {{ border: none; width: 26px; background: transparent; }}
QComboBox::down-arrow {{ image: url("{icons}/down.svg"); width: 14px; height: 14px; }}
QSpinBox::up-button, QDoubleSpinBox#seconds::up-button,
QSpinBox::down-button, QDoubleSpinBox#seconds::down-button {{
    width: 24px; subcontrol-origin: border; border: none; background: transparent;
}}
QSpinBox::up-arrow, QDoubleSpinBox#seconds::up-arrow {{
    image: url("{icons}/up.svg"); width: 12px; height: 12px;
}}
QSpinBox::down-arrow, QDoubleSpinBox#seconds::down-arrow {{
    image: url("{icons}/down.svg"); width: 12px; height: 12px;
}}
QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {border}; }}
QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {base}; border: 2px solid {accent};
    width: 12px; margin: -6px 0; border-radius: 8px; }}
QTabBar::tab:focus {{ color: {accent}; }}
QTabBar::tab {{color: {text}; padding: 9px 12px; border-radius: 10px;}}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{width: 7px; background: transparent;}}
QScrollBar::handle:vertical {{background: {border}; border-radius: 3px; min-height: 20px;}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{height: 0;}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{background: none;}}
""")
    motion = glass.motion_enabled()
    for w in app.allWidgets():
        if isinstance(w, QLabel) and w.property('baseInk'):
            w.setStyleSheet('color: ' + glass.tone(w.property('baseInk')))
        elif isinstance(w, glass.Spin):
            w.setStyleSheet('QDoubleSpinBox {background:transparent; border:0; color:'+ink+
                            ';selection-background-color:#2467ed;}')
        elif isinstance(w, glass.Button) and not motion:
            w._settle(w.isDown())
        elif isinstance(w, glass.Range):
            w._cache = None
            if not motion:
                w._timer.stop()
                w._press = w._speed = 0.
        elif isinstance(w, glass.Panel):
            w._cache_key = None
            w._intensity = 0.
        if getattr(w, '_frost', None):
            w._frost.invalidate()
        if hasattr(w, 'bg_key'):
            w.bg_key = None
        for anim in w.findChildren(QVariantAnimation, options=Qt.FindDirectChildrenOnly):
            duration = anim.property('motionDuration')
            if duration:
                if not motion and anim.duration():
                    anim.setCurrentTime(anim.duration())
                    anim.stop()
                anim.setDuration(duration if motion else 0)
        w.update()
