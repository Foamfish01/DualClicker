"""Build a portable Windows EXE and a ZIP containing no personal settings."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import subprocess
import sys

from PIL import Image
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication
from glass import logo


def main(preview=False):
    root = Path(__file__).resolve().parent
    build = root / 'build'
    dist = root / 'dist'
    if preview:
        dist = dist / 'preview'
        build = build / 'preview'
    build.mkdir(parents=True, exist_ok=True)
    app = QApplication(['build', '-platform', 'offscreen'])
    assets = ('dualclicker.svg', 'down.svg', 'up.svg', 'check.svg')
    for name in assets:
        if not QSvgRenderer(str(root/'assets'/name)).isValid():
            raise RuntimeError('无效或缺少图标资源 '+name)
    if not logo(256).save(str(build/'icon.png')):
        raise RuntimeError('无法生成图标')
    Image.open(build/'icon.png').save(build/'icon.ico', sizes=[
        (s, s) for s in [16, 24, 32, 48, 64, 128, 256]])
    subprocess.run([sys.executable, '-m', 'PyInstaller', '--onefile', '--windowed',
                    '--noconfirm', '--noupx', '--name', 'DualClicker',
                    *(arg for name in assets for arg in ('--add-data', str(root/'assets'/name)+';assets')),
                    '--icon', str(build/'icon.ico'),
                    '--specpath', str(build), '--workpath', str(build/'pyinstaller'),
                    '--distpath', str(dist), '--hidden-import', 'pynput.mouse._win32',
                    '--hidden-import', 'pynput.keyboard._win32', '--exclude-module', 'tkinter',
                    # Pillow blurs raw RGBA directly, without NumPy or BLAS.
                    '--exclude-module', 'PySide6.QtTest', '--exclude-module', 'numpy',
                    str(root/'auto_clicker.py')], check=True, cwd=root)
    exe = dist/'DualClicker.exe'
    with ZipFile(dist/'DualClicker-portable.zip', 'w', ZIP_DEFLATED) as package:
        package.write(exe, exe.name)
        for name in ('README.md', 'CHANGELOG.md', 'docs/guide.md', 'docs/roadmap.md',
                     'docs/roadmap.html', 'docs/images/dark.png', 'docs/images/tasks.png',
                     'docs/images/tray-dark.png', 'docs/images/settings-dark.png',
                     'docs/images/settings.png', 'docs/images/narrow.png', 'docs/images/mini.png',
                     'docs/images/v1.1.0/dualclicker.png', 'docs/images/v1.1.0/hud.png',
                     'docs/images/v1.1.0/hud-edit.png', *('assets/'+name for name in assets),
                     'docs/images/dualclicker.png', 'docs/images/hud.png', 'docs/images/hud-edit.png',
                     'docs/images/preview.png', 'docs/images/frost.png',
                     'requirements.txt', 'build_release.py', 'auto_clicker.py',
                     'glass.py', 'frost.py', 'shadows.py', 'panels.py', 'settings.py', 'click_engine.py', 'inputs.py',
                     'speed_range.py', 'hud.py', 'preview.py', 'instance.py',
                     'appearance.py', 'profiles.py', 'targets.py', 'tray_panel.py',
                     'point.py', 'window_frame.py', 'options.py', 'diagnostics.py', 'timing.py', 'sheets.py', 'hud_options.py',
                     'tests/test_timing.py', 'tests/test_profiles.py', 'tests/test_workflows.py',
                     'tests/test_diagnostics.py', 'tests/test_hud.py', 'tests/test_targets.py',
                     'tests/test_engine.py', 'tests/test_ui.py', 'tests/test_preview.py',
                     'tests/test_window_frame.py', 'tests/test_point.py',
                     'tests/test_frost.py', 'tests/test_shadows.py',
                     'tests/test_range.py', 'tests/test_instance.py'):
            package.write(root/name, name)
    print(f'Built {exe} ({exe.stat().st_size:,} bytes)')


if __name__ == '__main__':
    main(preview='--preview' in sys.argv)
