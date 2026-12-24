"""Windows input adapters. Hooks only update the engine and its message queue."""
import ctypes
from ctypes import wintypes
import os
from pynput import keyboard, mouse


LABELS = {'left': '←', 'right': '→', 'up': '↑', 'down': '↓', 'page_up': 'PageUp',
          'page_down': 'PageDown', 'space': 'Space', 'enter': 'Enter', 'tab': 'Tab',
          'delete': 'Del', 'backspace': 'Backspace', 'caps_lock': 'Caps'}
MOUSE = dict(left='鼠标左键', middle='鼠标中键', right='鼠标右键',
             x1='鼠标侧键1', x2='鼠标侧键2')


class Hooks:
    def __init__(self, engine):
        self.engine = engine
        self.mouse = mouse.Listener(on_click=self.mouse_input)
        self.keyboard = keyboard.Listener(on_press=self.down, on_release=self.up)
        self.mouse.start()
        self.keyboard.start()

    def stop(self):
        self.mouse.stop()
        self.keyboard.stop()

    def mouse_input(self, x, y, button, pressed, injected=False):
        if injected or button.name not in MOUSE:
            return
        over = False
        if pressed and button.name in ('left', 'middle', 'right'):
            # Don't trigger a channel while clicking the app's own controls.
            user = ctypes.windll.user32
            hwnd = user.WindowFromPoint(wintypes.POINT(x, y))
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            over = pid.value == os.getpid()
            if over and self.engine.capture is not None:
                return
        self.engine.input(dict(kind='mouse', button=button.name, label=MOUSE[button.name]),
                          pressed, over_ui=over)

    def down(self, key, injected=False):
        self.key_input(key, True, injected)

    def up(self, key, injected=False):
        self.key_input(key, False, injected)

    def key_input(self, key, pressed, injected):
        if key is None or injected:
            return
        if isinstance(key, keyboard.Key):
            name = key.name
            if name.startswith(('shift', 'ctrl', 'alt', 'cmd')):
                return
            t = dict(kind='key', key=name, label=LABELS.get(name, name.upper()))
            physical = ('key', name)
        else:
            char, vk = key.char, key.vk
            physical = ('vk', vk) if vk else None
            if char and char.isprintable():
                t = dict(kind='key', char=char, label=char.upper())
            elif vk:
                t = dict(kind='key', vk=vk, label=f'VK {vk}')
            else:
                return
        self.engine.input(t, pressed, physical)
