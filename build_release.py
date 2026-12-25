"""Build a portable Windows EXE and a ZIP containing no personal settings."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import subprocess
import sys

from PIL import Image
from PySide6.QtWidgets import QApplication
from glass import logo


def main():
    root = Path(__file__).resolve().parent
    build = root / 'build'
    build.mkdir(exist_ok=True)
    app = QApplication(['build', '-platform', 'offscreen'])
    if not logo(256).save(str(build/'icon.png')):
        raise RuntimeError('无法生成图标')
    Image.open(build/'icon.png').save(build/'icon.ico', sizes=[
        (s, s) for s in [16, 24, 32, 48, 64, 128, 256]])
    subprocess.run([sys.executable, '-m', 'PyInstaller', '--onefile', '--windowed',
                    '--noconfirm', '--noupx', '--name', '连点器', '--icon', str(build/'icon.ico'),
                    '--specpath', str(build), '--workpath', str(build/'pyinstaller'),
                    '--distpath', str(root/'dist'), '--hidden-import', 'pynput.mouse._win32',
                    '--hidden-import', 'pynput.keyboard._win32', '--exclude-module', 'tkinter',
                    '--exclude-module', 'PySide6.QtTest', '--exclude-module', 'PIL',
                    str(root/'auto_clicker.py')], check=True, cwd=root)
    exe = root/'dist'/'连点器.exe'
    with ZipFile(root/'dist'/'双通道连点器_by_Foamfish01.zip', 'w', ZIP_DEFLATED) as package:
        package.write(exe, exe.name)
        for name in ('README.md', 'CHANGELOG.md', 'docs/guide.md',
                     'docs/images/dualclicker.png', 'docs/images/hud.png', 'docs/images/hud-edit.png',
                     'requirements.txt', 'build_release.py', 'auto_clicker.py',
                     'glass.py', 'panels.py', 'settings.py', 'click_engine.py', 'inputs.py',
                     'tests/test_engine.py', 'tests/test_ui.py'):
            package.write(root/name, name)
    print(f'Built {exe} ({exe.stat().st_size:,} bytes)')


if __name__ == '__main__':
    main()
