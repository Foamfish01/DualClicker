# -*- coding: utf-8 -*-
"""双通道随机 CPS 连点器：两个触发键，各自控制左右键连点与 CPS 范围。"""
import ctypes
import json
import os
import queue
import random
import sys
import threading
import time
import tkinter as tk
from tkinter.ttk import Sizegrip

import pystray
import ttkbootstrap as tb
from PIL import Image, ImageDraw, ImageFilter, ImageTk
from pynput import keyboard, mouse

CLICK_OPTIONS = ["鼠标左键", "鼠标右键", "鼠标中键"]
MOUSE_NAMES = {
    mouse.Button.left: "鼠标左键",
    mouse.Button.right: "鼠标右键",
    mouse.Button.middle: "鼠标中键",
    mouse.Button.x1: "鼠标侧键1",
    mouse.Button.x2: "鼠标侧键2",
}
MODIFIER_NAMES = {
    "shift", "shift_l", "shift_r", "ctrl", "ctrl_l", "ctrl_r",
    "alt", "alt_l", "alt_r", "alt_gr", "cmd", "cmd_l", "cmd_r",
}
LEGACY_CONFIG_DIR = os.path.join(
    os.environ.get("APPDATA", os.path.expanduser("~")), "DualClicker")


def _app_dir():
    """exe 所在目录；从源码运行时为脚本所在目录"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _writable_dir(path):
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".write_test")
        with open(probe, "w") as f:
            f.write("")
        os.remove(probe)
        return True
    except Exception:
        return False


def _resolve_config_dir():
    """优先放在程序目录（方便整包分发）；不可写时回退到 APPDATA。
    旧版 APPDATA 中已有配置时自动复制到新目录，避免升级后丢失。"""
    target = _app_dir()
    if not _writable_dir(target):
        return LEGACY_CONFIG_DIR
    for name in ("configs.json", "last_session.json"):
        src = os.path.join(LEGACY_CONFIG_DIR, name)
        dst = os.path.join(target, name)
        if src != dst and not os.path.exists(dst) and os.path.exists(src):
            try:
                with open(src, "rb") as f_in, open(dst, "wb") as f_out:
                    f_out.write(f_in.read())
            except Exception:
                pass
    return target


CONFIG_DIR = _resolve_config_dir()
CONFIG_FILE = os.path.join(CONFIG_DIR, "configs.json")
MEMORY_FILE = os.path.join(CONFIG_DIR, "last_session.json")
BUTTON_SERIAL = {
    "left": mouse.Button.left, "right": mouse.Button.right, "middle": mouse.Button.middle,
    "x1": mouse.Button.x1, "x2": mouse.Button.x2,
}
SERIAL_BUTTON = {v: k for k, v in BUTTON_SERIAL.items()}


def serialize_trigger(trigger):
    if not trigger:
        return None
    if trigger["kind"] == "mouse":
        return {"kind": "mouse", "button": SERIAL_BUTTON.get(trigger["value"], "x1"),
                "label": trigger["name"]}
    key = trigger["value"]
    data = {"kind": "key", "label": trigger["name"]}
    if hasattr(key, "char") and key.char:
        data["char"] = key.char
    elif getattr(key, "vk", None) is not None:
        data["vk"] = key.vk
    else:
        data["key"] = getattr(key, "name", "")
    return data


def deserialize_trigger(data):
    if not data:
        return None
    try:
        if data.get("kind") == "mouse":
            btn = BUTTON_SERIAL.get(data.get("button"))
            if btn is None:
                return None
            return {"kind": "mouse", "value": btn,
                    "name": data.get("label") or MOUSE_NAMES.get(btn, "鼠标按键")}
        if "char" in data:
            key = keyboard.KeyCode.from_char(data["char"])
        elif "vk" in data:
            key = keyboard.KeyCode(vk=data["vk"])
        else:
            key = getattr(keyboard.Key, data.get("key", ""))
        return {"kind": "key", "value": key, "name": data.get("label") or key_name(key)}
    except Exception:
        return None


def apply_dark_titlebar(window):
    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def make_tray_image():
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((6, 6, 58, 58), radius=14, fill=(15, 23, 42, 255))
    d.rounded_rectangle((22, 14, 42, 50), radius=9,
                        outline=(240, 246, 252, 255), width=3)
    d.line((32, 14, 32, 30), fill=(240, 246, 252, 255), width=3)
    d.ellipse((44, 18, 52, 26), fill=(34, 211, 238, 255))
    return img


def same_trigger(chosen, trigger):
    return bool(trigger and chosen[0] == trigger["kind"] and chosen[1] == trigger["value"])


SPECIAL_KEY_LABELS = {
    "page_up": "PageUp", "page_down": "PageDown", "home": "Home", "end": "End",
    "insert": "Ins", "delete": "Del", "up": "↑", "down": "↓",
    "left": "←", "right": "→", "space": "Space", "enter": "Enter",
    "tab": "Tab", "backspace": "Backspace", "caps_lock": "Caps",
    "esc": "Esc", "print_screen": "PrtSc", "scroll_lock": "Scroll",
    "pause": "Pause", "num_lock": "NumLock", "menu": "Menu",
    "f1": "F1", "f2": "F2", "f3": "F3", "f4": "F4", "f5": "F5",
    "f6": "F6", "f7": "F7", "f8": "F8", "f9": "F9", "f10": "F10",
    "f11": "F11", "f12": "F12",
}


def key_name(key):
    if hasattr(key, "char") and key.char:
        return key.char.upper()
    name = getattr(key, "name", "")
    if name in SPECIAL_KEY_LABELS:
        return SPECIAL_KEY_LABELS[name]
    return str(key).replace("Key.", "").upper()


def is_modifier(key):
    return getattr(key, "name", None) in MODIFIER_NAMES


class Channel:
    def __init__(self, index, click_button):
        self.index = index
        self.click_button = click_button
        self.click_index = 0 if index == 0 else 1
        self.cps_low, self.cps_high = 20.0, 30.0
        self.trigger = None
        self.capture_events = []
        self.stop_event = threading.Event()
        self.click_thread = None
        self.running = False
        self.emergency = False
        self.click_count = 0
        self.last_cps = None
        self.card = None
        self.status_label = None
        self.min_cps = None
        self.max_cps = None
        self.click_combo = None
        self.bind_btn = None
        self.detect_label = None
        self.live_label = None

    def display_name(self):
        return "通道%d · %s" % (self.index + 1, CLICK_OPTIONS[self.click_index])


class ClickerApp:
    def __init__(self, root):
        self.root = root
        root.title("双通道连点器 by Foamfish01")
        root.geometry("720x870")
        root.minsize(640, 760)
        root.resizable(True, True)
        root.attributes("-topmost", True)

        self.enabled = False
        self.capture_target = None
        self.master_trigger = None
        self.master_capture_events = []
        self.master_held = False
        self.ui_queue = queue.Queue()
        self.controller = mouse.Controller()
        self.channels = [Channel(0, mouse.Button.left), Channel(1, mouse.Button.right)]
        self.configs = self._read_configs()
        self.hud = None
        self.hud_visible = False
        self.hud_editing = False
        self.hud_locked = True
        self.hud_drag = None
        self.hud_tick = 0
        self.poll_job = None
        self.hud_w, self.hud_h = 340, 56   # 横条尺寸
        self.window_geometry = None        # 上次关闭时的主窗口大小/位置
        self._hud_bg_key = None            # 背景图缓存（尺寸不变时不重绘）
        self._hud_render_cache = None      # HUD 文字渲染缓存

        self._build_ui()
        self._build_hud()
        self._load_last_session()          # 启动时恢复上次状态

        self.tray_icon = None
        self.mouse_listener = mouse.Listener(on_click=self.on_mouse_click)
        self.key_listener = keyboard.Listener(on_press=self.on_key_press,
                                              on_release=self.on_key_release)
        self.mouse_listener.start()
        self.key_listener.start()
        root.protocol("WM_DELETE_WINDOW", self.on_window_close)
        root.bind("<Configure>", self._on_root_configure)
        self._setup_tray()

    def _on_root_configure(self, event):
        """记录主窗口尺寸与位置，供下次启动恢复"""
        if event.widget is not self.root:
            return
        try:
            if not self.root.winfo_ismapped():
                return
            w, h = self.root.winfo_width(), self.root.winfo_height()
            if w >= 100 and h >= 100:
                self.window_geometry = {
                    "w": w, "h": h,
                    "x": self.root.winfo_x(), "y": self.root.winfo_y(),
                }
        except tk.TclError:
            pass

    def _current_window_geometry(self):
        """退出时取实时尺寸；窗口已隐藏则用最近一次记录，避免 1×1 污染"""
        try:
            if self.root.winfo_ismapped():
                w, h = self.root.winfo_width(), self.root.winfo_height()
                if w >= 100 and h >= 100:
                    return {"w": w, "h": h,
                            "x": self.root.winfo_x(), "y": self.root.winfo_y()}
        except tk.TclError:
            pass
        return self.window_geometry

    def _apply_window_state(self, data):
        if not data:
            return
        try:
            w = max(640, min(3000, int(data.get("w", 720))))
            h = max(760, min(2000, int(data.get("h", 870))))
            x = int(data.get("x", self.root.winfo_x()))
            y = int(data.get("y", self.root.winfo_y()))
            self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        except Exception:
            pass

    # ---------- 界面 ----------
    def _build_ui(self):
        main = tb.Frame(self.root, padding=14)
        main.pack(fill="both", expand=True)

        head = tb.Frame(main)
        head.pack(fill="x")
        tb.Label(head, text="双通道连点器 by Foamfish01",
                 font=("Microsoft YaHei UI", 20, "bold"),
                 bootstyle="light").pack(side="left")
        self.status_label = tb.Label(head, text="● 未启用", font=("Microsoft YaHei UI", 12, "bold"),
                                     foreground="#9ca3af")
        self.status_label.pack(side="right")

        cfg_card = tb.LabelFrame(main, text=" 配置 ", padding=10, bootstyle="info")
        cfg_card.pack(fill="x")
        cfg_row1 = tb.Frame(cfg_card)
        cfg_row1.pack(fill="x")
        tb.Label(cfg_row1, text="已保存", width=6).pack(side="left")
        self.config_combo = tb.Combobox(cfg_row1, state="readonly", width=20, bootstyle="info")
        self.config_combo.pack(side="left")
        tb.Button(cfg_row1, text="载入", bootstyle="primary", width=6,
                  command=self.load_config).pack(side="left", padx=(6, 0))
        tb.Button(cfg_row1, text="删除", bootstyle="danger outline", width=6,
                  command=self.delete_config).pack(side="left", padx=(4, 0))
        cfg_row2 = tb.Frame(cfg_card)
        cfg_row2.pack(fill="x", pady=(8, 0))
        tb.Label(cfg_row2, text="名称", width=6).pack(side="left")
        self.config_name = tb.Entry(cfg_row2, width=20, bootstyle="info")
        self.config_name.pack(side="left")
        tb.Button(cfg_row2, text="保存当前设置", bootstyle="success outline",
                  command=self.save_config).pack(side="left", padx=(6, 0))
        self._refresh_config_list()

        channels_row = tb.Frame(main)
        channels_row.pack(fill="x")
        channels_row.columnconfigure(0, weight=1, uniform="channel")
        channels_row.columnconfigure(1, weight=1, uniform="channel")
        for ch in self.channels:
            self._build_channel(channels_row, ch)

        btns = tb.Frame(main)
        btns.pack(fill="x", pady=(14, 0))
        btns.columnconfigure(0, weight=3, uniform="global")
        btns.columnconfigure(1, weight=3, uniform="global")
        btns.columnconfigure(2, weight=4, uniform="global")
        self.toggle_btn = tb.Button(btns, text="启用双通道", bootstyle="success",
                                    command=self.toggle_enabled)
        self.toggle_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.stop_btn = tb.Button(btns, text="全部停止", bootstyle="danger outline",
                                  command=self.stop_all, state="disabled")
        self.stop_btn.grid(row=0, column=1, sticky="ew", padx=4)
        self.master_bind_btn = tb.Button(btns, text="绑定总开关键（鼠标/键盘均可）",
                                         bootstyle="primary outline",
                                         command=self.begin_master_capture)
        self.master_bind_btn.grid(row=0, column=2, sticky="ew", padx=(4, 0))
        self.hud_btn = tb.Button(btns, text="显示 HUD", bootstyle="info outline",
                                 command=self.toggle_hud)
        self.hud_btn.grid(row=1, column=0, sticky="ew", pady=(6, 0), padx=(0, 4))
        self.hud_edit_btn = tb.Button(btns, text="编辑 HUD", bootstyle="warning outline",
                                      command=self.toggle_hud_edit)
        self.hud_edit_btn.grid(row=1, column=1, columnspan=2, sticky="ew",
                               pady=(6, 0), padx=(4, 0))
        self.master_detect_label = tb.Label(main, text="", font=("Microsoft YaHei UI", 11, "bold"),
                                            foreground="#fbbf24")
        self.master_detect_label.pack(anchor="w", pady=(4, 0))

        # 右下角尺寸折角：拖动即可调整窗口大小
        grip_row = tb.Frame(main)
        grip_row.pack(fill="x", side="bottom", pady=(6, 0))
        self.size_grip = Sizegrip(grip_row)
        self.size_grip.pack(side="right")

        self.poll_job = self.root.after(50, self._poll_ui)

    # ---------- 透明 HUD ----------
    def _build_hud(self):
        # 背景层：低不透明度的毛玻璃卡片；文字层：完全不透明，单独盖在上面
        w, h = self.hud_w, self.hud_h
        x = self.root.winfo_screenwidth() - w - 40
        geom = "%dx%d+%d+%d" % (w, h, x, 60)

        hud = tk.Toplevel(self.root)
        hud.overrideredirect(True)
        hud.attributes("-topmost", True)
        hud.attributes("-alpha", 0.42)             # 背景更透，桌面清晰可见
        hud.attributes("-transparentcolor", "#010203")
        hud.geometry(geom)
        canvas = tk.Canvas(hud, width=w, height=h, bg="#010203",
                           highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        self.hud, self.hud_canvas = hud, canvas

        text_win = tk.Toplevel(self.root)
        text_win.overrideredirect(True)
        text_win.attributes("-topmost", True)
        text_win.attributes("-alpha", 1.0)         # 文字层完全不透明
        text_win.attributes("-transparentcolor", "#010203")
        text_win.geometry(geom)
        text_canvas = tk.Canvas(text_win, width=w, height=h, bg="#010203",
                                highlightthickness=0)
        text_canvas.pack(fill="both", expand=True)
        self.hud_text, self.hud_text_canvas = text_win, text_canvas

        self._draw_hud()
        # 编辑态才显示的边框，以及左下 / 右下两个可点击的缩放折角（放在文字层）
        tc = text_canvas
        self.hud_border = tc.create_rectangle(
            2, 2, w - 2, h - 2, outline="#38bdf8", width=2, dash=(6, 4),
            state="hidden", tags="edit_ui")
        self.hud_handle = tc.create_polygon(
            w - 22, h - 2, w - 2, h - 22, w - 2, h - 2,
            fill="#38bdf8", outline="#e0f2fe", state="hidden", tags="edit_ui")
        self.hud_handle_left = tc.create_polygon(
            2, h - 2, 22, h - 2, 2, h - 22,
            fill="#38bdf8", outline="#e0f2fe", state="hidden", tags="edit_ui")
        self.hud_grip_right = tc.create_line(
            w - 18, h - 4, w - 4, h - 18, fill="#0c4a6e", width=2,
            state="hidden", tags="edit_ui")
        self.hud_grip_left = tc.create_line(
            4, h - 4, 18, h - 18, fill="#0c4a6e", width=2,
            state="hidden", tags="edit_ui")
        for c in (canvas, text_canvas):
            c.bind("<ButtonPress-1>", self._hud_press)
            c.bind("<B1-Motion>", self._hud_motion)
            c.bind("<ButtonRelease-1>", self._hud_release)
        self._set_hud_locked(True)   # 默认锁定：不可点击、不可拖动
        text_win.lift()
        hud.withdraw()
        text_win.withdraw()

    def _hud_geometry(self, value):
        """同步背景层和文字层的位置/尺寸"""
        for win in (self.hud, self.hud_text):
            try:
                win.geometry(value)
            except tk.TclError:
                pass

    def _hud_lift(self):
        # -topmost 已在创建时设置，这里只抬升层级，避免重复属性写入
        try:
            self.hud.lift()
            self.hud_text.lift()
        except tk.TclError:
            pass

    def _hud_background_image(self, w, h):
        """透明毛玻璃：无彩色图形，冷灰渐变 + 15% 白色蒙层 + 1px 半透明白描边"""
        size_key = (w, h)
        if self._hud_bg_key == size_key and getattr(self, "hud_bg_photo", None) is not None:
            return  # 尺寸未变，复用上一张图，拖动缩放时省去重复模糊计算
        scale = 3
        key = (1, 2, 3)  # 与 -transparentcolor "#010203" 一致
        W, H = w * scale, h * scale
        radius = min(18, h // 2 - 1)

        card = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(card)
        top, bottom = (232, 237, 244), (198, 205, 215)
        for y in range(H):
            t = y / max(1, H - 1)
            col = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
            d.line((0, y, W, y), fill=col + (255,))
        # rgba(255,255,255,0.15) 白色蒙层
        card = Image.alpha_composite(
            card, Image.new("RGBA", (W, H), (255, 255, 255, 38)))
        # 极淡的磨砂颗粒，模糊后形成雾面质感，不引入任何彩色
        grain = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(grain)
        for x in range(0, W, 5 * scale):
            gd.line((x, 0, x, H), fill=(255, 255, 255, 14))
        grain = grain.filter(ImageFilter.GaussianBlur(2 * scale))
        card = Image.alpha_composite(card, grain)
        # 1px 半透明白描边
        edge = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(edge).rounded_rectangle(
            (scale, scale, W - scale - 1, H - scale - 1), radius=radius * scale,
            outline=(255, 255, 255, 180), width=scale)
        card = Image.alpha_composite(card, edge)
        # 顶部高光
        hi = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(hi).line(
            (radius * scale, scale * 2, W - radius * scale, scale * 2),
            fill=(255, 255, 255, 150), width=scale)
        card = Image.alpha_composite(card, hi)

        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            (0, 0, W - 1, H - 1), radius=radius * scale, fill=255)
        card.putalpha(mask)
        small = card.resize((w, h), Image.Resampling.LANCZOS)
        bg = Image.new("RGB", (w, h), key)
        bg.paste(small.convert("RGB"), (0, 0), small.getchannel("A"))
        self.hud_bg_photo = ImageTk.PhotoImage(bg)
        self._hud_bg_key = size_key

    def _draw_hud(self):
        """背景层画毛玻璃卡片，文字层画完全不透明的内容"""
        w, h = self.hud_w, self.hud_h
        c = self.hud_canvas
        c.config(width=w, height=h)
        c.delete("panel")
        self._hud_background_image(w, h)
        c.create_image(0, 0, anchor="nw", image=self.hud_bg_photo, tags="panel")
        self._draw_hud_text()

    def _draw_hud_text(self):
        """文字层 alpha=1.0，圆点/文字/分隔符完全不透明；字号随 HUD 尺寸缩放"""
        w, h = self.hud_w, self.hud_h
        tc = self.hud_text_canvas
        tc.config(width=w, height=h)
        tc.delete("panel")
        # 字号与所有元素位置都随 HUD 宽高等比缩放（设计基准 340×56 / 13px）
        s = min(w / 340.0, h / 56.0)
        fs = int(max(8, min(28, round(13 * s))))
        cy = h / 2
        d = max(8, min(30, round(16 * s), h - 8))
        dot_x = max(6, round(14 * s))
        left_x = dot_x + d + max(4, round(8 * s))
        sep_x = int(w * 0.49)
        right_x = sep_x + max(6, round(14 * s))
        sep_h = max(6, min(22, round(12 * s), h // 2 - 4))
        shadow = max(1, round(s))
        font = ("Microsoft YaHei UI", fs, "bold")
        self.hud_dot = tc.create_oval(dot_x, cy - d / 2, dot_x + d, cy + d / 2,
                                      fill="#f87171", outline="#ffffff",
                                      width=max(1, round(s)), tags="panel")
        tc.create_line(sep_x, cy - sep_h, sep_x, cy + sep_h, fill="#ffffff",
                       width=max(1, round(s)), tags="panel")
        self.hud_left_shadow = tc.create_text(
            left_x + shadow, cy + shadow, text="左键 --", anchor="w",
            font=font, fill="#3f3f46", tags="panel")
        self.hud_left = tc.create_text(
            left_x, cy, text="左键 --", anchor="w",
            font=font, fill="#ffffff", tags="panel")
        self.hud_right_shadow = tc.create_text(
            right_x + shadow, cy + shadow, text="右键 --", anchor="w",
            font=font, fill="#3f3f46", tags="panel")
        self.hud_right = tc.create_text(
            right_x, cy, text="右键 --", anchor="w",
            font=font, fill="#ffffff", tags="panel")
        tc.tag_raise("edit_ui")
        self._hud_render_cache = None  # 控件 ID 已更换，强制下一次刷新

    def _sync_hud_items(self):
        """缩放后把边框/左右折角移到新尺寸，并重绘面板"""
        w, h = self.hud_w, self.hud_h
        c = self.hud_text_canvas
        c.coords(self.hud_border, 2, 2, w - 2, h - 2)
        c.coords(self.hud_handle, w - 22, h - 2, w - 2, h - 22, w - 2, h - 2)
        c.coords(self.hud_handle_left, 2, h - 2, 22, h - 2, 2, h - 22)
        c.coords(self.hud_grip_right, w - 18, h - 4, w - 4, h - 18)
        c.coords(self.hud_grip_left, 4, h - 4, 18, h - 18)
        self._draw_hud()

    def _set_hud_locked(self, locked):
        """锁定=HUD 完全不接鼠标事件（点击穿透到下层窗口）"""
        self.hud_locked = locked
        canvases = (self.hud_canvas, self.hud_text_canvas)
        for c in canvases:
            if locked:
                for ev in ("<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>", "<Motion>"):
                    c.unbind(ev)
                c.config(cursor="")
            else:
                c.bind("<ButtonPress-1>", self._hud_press)
                c.bind("<B1-Motion>", self._hud_motion)
                c.bind("<ButtonRelease-1>", self._hud_release)
                c.bind("<Motion>", self._hud_hover)
        for win in (self.hud, self.hud_text):
            try:
                hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
                ex = ctypes.windll.user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
                new_ex = ex | 0x00000020 if locked else ex & ~0x00000020
                ctypes.windll.user32.SetWindowLongW(hwnd, -20, new_ex)
            except Exception:
                pass

    def _corner_at(self, x, y):
        """返回编辑态下命中的缩放折角：right / left / None"""
        if y >= self.hud_h - 24:
            if x >= self.hud_w - 24:
                return "right"
            if x <= 24:
                return "left"
        return None

    def _hud_press(self, event):
        corner = self._corner_at(event.x, event.y) if self.hud_editing else None
        start_x, start_y = self.hud.winfo_x(), self.hud.winfo_y()
        if corner:
            self.hud_drag = ("resize-" + corner, event.x_root, event.y_root,
                             self.hud_w, self.hud_h, start_x, start_y)
        else:
            self.hud_drag = ("move", event.x_root, event.y_root, start_x, start_y)

    def _hud_hover(self, event):
        if not self.hud_editing:
            return
        corner = self._corner_at(event.x, event.y)
        cursor = {"right": "sizenwse", "left": "sizenesw"}.get(corner, "fleur")
        for c in (self.hud_canvas, self.hud_text_canvas):
            if c.cget("cursor") != cursor:
                c.config(cursor=cursor)

    def _hud_motion(self, event):
        if not self.hud_drag or not self.hud_editing:
            return
        mode = self.hud_drag[0]
        dx = event.x_root - self.hud_drag[1]
        dy = event.y_root - self.hud_drag[2]
        if mode == "move":
            self._hud_geometry("+%d+%d" % (self.hud_drag[3] + dx, self.hud_drag[4] + dy))
            return
        base_w, base_h, base_x, base_y = self.hud_drag[3:]
        nw = max(160, min(900, base_w + (dx if mode == "resize-right" else -dx)))
        nh = max(40, min(200, base_h + dy))
        nx = base_x if mode == "resize-right" else base_x + (base_w - nw)
        self.hud_w, self.hud_h = nw, nh
        self._hud_geometry("%dx%d+%d+%d" % (nw, nh, nx, base_y))
        self._sync_hud_items()
        self._refresh_hud()

    def _hud_release(self, event):
        self.hud_drag = None

    def toggle_hud_edit(self):
        self.hud_editing = not self.hud_editing
        if self.hud_editing:
            if not self.hud_visible:
                self.toggle_hud()
            for item in (self.hud_border, self.hud_handle, self.hud_handle_left,
                         self.hud_grip_right, self.hud_grip_left):
                self.hud_text_canvas.itemconfig(item, state="normal")
            self._set_hud_locked(False)
            self.hud_edit_btn.config(text="完成编辑", bootstyle="warning")
            self._hud_lift()
        else:
            for item in (self.hud_border, self.hud_handle, self.hud_handle_left,
                         self.hud_grip_right, self.hud_grip_left):
                self.hud_text_canvas.itemconfig(item, state="hidden")
            self._set_hud_locked(True)
            self.hud_edit_btn.config(text="编辑 HUD", bootstyle="warning outline")
        self._refresh_hud()

    def toggle_hud(self):
        self.hud_visible = not self.hud_visible
        if self.hud_visible:
            self.hud.deiconify()
            self.hud_text.deiconify()
            self._hud_lift()
            self.hud_btn.config(text="隐藏 HUD", bootstyle="info")
        else:
            self.hud.withdraw()
            self.hud_text.withdraw()
            self.hud_btn.config(text="显示 HUD", bootstyle="info outline")
        self._refresh_hud()

    def _refresh_hud(self):
        if not self.hud_visible or self.hud is None:
            return
        texts = []
        for ch in self.channels:
            name = "左键" if ch.index == 0 else "右键"
            texts.append("%s %.1f" % (name, ch.last_cps)
                         if ch.running and ch.last_cps is not None else name + " --")
        cache_key = (self.enabled, tuple(texts))
        if cache_key == self._hud_render_cache:
            return  # 内容没变就不碰 Tk 控件
        self._hud_render_cache = cache_key
        tc = self.hud_text_canvas
        tc.itemconfig(self.hud_dot,
                      fill="#4ade80" if self.enabled else "#f87171")
        for item, shadow, text in zip(
                (self.hud_left, self.hud_right),
                (self.hud_left_shadow, self.hud_right_shadow), texts):
            tc.itemconfig(item, text=text)
            tc.itemconfig(shadow, text=text)

    def _build_channel(self, parent, ch):
        card = tb.LabelFrame(parent, text=" " + ch.display_name() + " ", padding=12,
                             bootstyle="info")
        card.grid(row=0, column=ch.index, sticky="nsew", pady=(8, 0),
                  padx=(0, 8) if ch.index == 0 else (0, 0))
        ch.card = card

        top = tb.Frame(card)
        top.pack(fill="x")
        tb.Label(top, text="状态", width=5).pack(side="left")
        ch.status_label = tb.Label(top, text="● 未绑定触发键",
                                   font=("Microsoft YaHei UI", 11, "bold"),
                                   foreground="#9ca3af")
        ch.status_label.pack(side="left")

        cps_row = tb.Frame(card)
        cps_row.pack(fill="x", pady=(8, 0))
        tb.Label(cps_row, text="CPS", width=4).pack(side="left")
        ch.min_cps = tb.Spinbox(cps_row, from_=1, to=100, width=6, bootstyle="info")
        ch.min_cps.set("20")
        ch.min_cps.pack(side="left")
        tb.Label(cps_row, text="~").pack(side="left", padx=8)
        ch.max_cps = tb.Spinbox(cps_row, from_=1, to=100, width=6, bootstyle="info")
        ch.max_cps.set("30")
        ch.max_cps.pack(side="left")
        tb.Label(cps_row, text="次/秒").pack(side="left", padx=(8, 0))
        for spin in (ch.min_cps, ch.max_cps):
            for event in ("<KeyRelease>", "<<Increment>>", "<<Decrement>>", "<FocusOut>"):
                spin.bind(event, lambda e, c=ch: self.refresh_cps(c))

        click_row = tb.Frame(card)
        click_row.pack(fill="x", pady=(8, 0))
        tb.Label(click_row, text="点击键", width=6).pack(side="left")
        ch.click_combo = tb.Combobox(click_row, values=CLICK_OPTIONS, state="readonly",
                                     width=11, bootstyle="info")
        ch.click_combo.current(ch.click_index)
        ch.click_combo.pack(side="left")
        ch.click_combo.bind("<<ComboboxSelected>>", lambda e, c=ch: self.on_click_change(c))

        ch.bind_btn = tb.Button(card, text="点击绑定触发键", bootstyle="primary outline",
                                command=lambda c=ch: self.begin_capture(c))
        ch.bind_btn.pack(fill="x", pady=(10, 0))
        ch.detect_label = tb.Label(card, text="", font=("Microsoft YaHei UI", 11, "bold"),
                                   foreground="#fbbf24")
        ch.detect_label.pack(anchor="w", pady=(4, 0))
        ch.live_label = tb.Label(card, text="当前 CPS：--　｜　累计点击：0",
                                 font=("Microsoft YaHei UI", 11))
        ch.live_label.pack(anchor="w", pady=(4, 0))

    def _poll_ui(self):
        try:
            if not self.root.winfo_exists():
                return
        except tk.TclError:
            return
        live_updates = {}  # 同一轮只保留每路最后一次 CPS，避免高频无效控件写入
        while True:
            try:
                item = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind in ("cps", "reset_cps"):
                live_updates[item[1]] = item
                continue
            if kind == "status":
                self.status_label.config(text="● " + item[1], foreground=item[2])
                self.stop_btn.config(state="normal" if any(c.running for c in self.channels)
                                     else "disabled")
            elif kind == "ch_status":
                ch = self.channels[item[1]]
                ch.status_label.config(text="● " + item[2], foreground=item[3])
            elif kind == "bind_text":
                self.channels[item[1]].bind_btn.config(text=item[2])
            elif kind == "detect":
                self.channels[item[1]].detect_label.config(text=item[2])
            elif kind == "card_text":
                self.channels[item[1]].card.configure(text=" " + item[2] + " ")
            elif kind == "toggle_text":
                self.toggle_btn.config(text=item[1], bootstyle=item[2])
            elif kind == "master_bind_text":
                self.master_bind_btn.config(text=item[1])
            elif kind == "master_detect":
                self.master_detect_label.config(text=item[1])
        for idx, item in live_updates.items():
            ch = self.channels[idx]
            if item[0] == "cps":
                ch.live_label.config(text="当前 CPS：%.1f　｜　累计点击：%d" % (item[2], item[3]))
            else:
                ch.live_label.config(text="当前 CPS：--　｜　累计点击：%d" % item[2])
        # HUD 刷新 + 保持置顶（防止被后打开的程序盖住）
        self._refresh_hud()
        self.hud_tick += 1
        if self.hud_visible and self.hud_tick % 20 == 0:
            try:
                if self.hud is not None and self.hud.winfo_exists():
                    self._hud_lift()
            except tk.TclError:
                pass
        self.poll_job = self.root.after(50, self._poll_ui)

    # ---------- 配置保存 / 载入 ----------
    def _config_path(self):
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
        except Exception:
            pass
        return CONFIG_FILE

    def _read_configs(self):
        try:
            with open(self._config_path(), "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return [c for c in data if isinstance(c, dict)]
        except Exception:
            pass
        return []

    def _write_configs(self):
        try:
            with open(self._config_path(), "w", encoding="utf-8") as f:
                json.dump(self.configs, f, ensure_ascii=False, indent=2)
            return True
        except Exception as exc:
            self._set_status("保存失败：" + str(exc), "#f87171")
            return False

    def _refresh_config_list(self, select=None):
        names = [c.get("name", "") for c in self.configs]
        values = names or ["(暂无配置)"]
        self.config_combo.config(values=values)
        if select in names:
            self.config_combo.current(names.index(select))
        elif names:
            self.config_combo.current(0)
        else:
            self.config_combo.set("(暂无配置)")

    def _hud_state(self):
        return {"visible": self.hud_visible, "w": self.hud_w, "h": self.hud_h,
                "x": self.hud.winfo_x() if self.hud is not None else 0,
                "y": self.hud.winfo_y() if self.hud is not None else 0}

    def _apply_hud_state(self, hud_data):
        if not hud_data or self.hud is None:
            return
        try:
            self.hud_w = max(160, min(900, int(hud_data.get("w", self.hud_w))))
            self.hud_h = max(40, min(200, int(hud_data.get("h", self.hud_h))))
            x, y = int(hud_data.get("x", self.hud.winfo_x())), int(hud_data.get("y", self.hud.winfo_y()))
            self._hud_geometry("%dx%d+%d+%d" % (self.hud_w, self.hud_h, x, y))
            self._sync_hud_items()
            visible = bool(hud_data.get("visible", False))
            if visible:
                self.hud.deiconify()
                self.hud_text.deiconify()
                self._hud_lift()
            else:
                self.hud.withdraw()
                self.hud_text.withdraw()
            self.hud_visible = visible
            self.hud_btn.config(text="隐藏 HUD" if visible else "显示 HUD",
                                bootstyle="info" if visible else "info outline")
            self._refresh_hud()
        except Exception:
            pass

    def _apply_config_data(self, cfg):
        """把一份配置数据应用到当前状态（启动恢复与载入共用）"""
        self.stop_all(notify=False)  # 状态提示随后会被“已载入”覆盖，无需排队
        self.master_trigger = deserialize_trigger(cfg.get("master_trigger"))
        self.ui_queue.put(("master_bind_text", self._master_display()))
        self.ui_queue.put(("master_detect", ""))
        for ch, data in zip(self.channels, cfg.get("channels", [])):
            ch.trigger = deserialize_trigger(data.get("trigger"))
            btn = BUTTON_SERIAL.get(data.get("click_button"), mouse.Button.left)
            ch.click_button = btn
            label = MOUSE_NAMES.get(btn, "鼠标左键")
            ch.click_index = CLICK_OPTIONS.index(label) if label in CLICK_OPTIONS else 0
            ch.click_combo.current(ch.click_index)
            ch.min_cps.set(str(data.get("cps_low", 20)))
            ch.max_cps.set(str(data.get("cps_high", 30)))
            self.refresh_cps(ch)
            ch.emergency = False
            self.ui_queue.put(("bind_text", ch.index, self._trigger_display(ch)))
            self.ui_queue.put(("card_text", ch.index, ch.display_name()))
            self.ui_queue.put(("detect", ch.index, ""))
            self.ui_queue.put(("ch_status", ch.index, "已载入", "#4ade80"))
        self._apply_hud_state(cfg.get("hud"))

    def _current_config_data(self, name):
        return {
            "name": name,
            "master_trigger": serialize_trigger(self.master_trigger),
            "channels": [
                {"trigger": serialize_trigger(ch.trigger),
                 "click_button": SERIAL_BUTTON.get(ch.click_button, "left"),
                 "cps_low": ch.cps_low, "cps_high": ch.cps_high}
                for ch in self.channels
            ],
            "hud": self._hud_state(),
        }

    # ---------- 上次状态记忆 ----------
    def _load_last_session(self):
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self._apply_config_data(data)
                self._apply_window_state(data.get("window"))
                self._set_status("已恢复上次配置", "#4ade80")
        except Exception:
            pass

    def _save_last_session(self):
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            data = self._current_config_data("上次使用")
            data.pop("name", None)
            data["window"] = self._current_window_geometry() or {
                "w": 720, "h": 870, "x": 100, "y": 60,
            }
            with open(MEMORY_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def save_config(self):
        name = self.config_name.get().strip() or ("配置%d" % (len(self.configs) + 1))
        data = self._current_config_data(name)
        idx = next((i for i, c in enumerate(self.configs) if c.get("name") == name), None)
        if idx is None:
            self.configs.append(data)
        else:
            self.configs[idx] = data
        if self._write_configs():
            self._refresh_config_list(select=name)
            self.config_name.delete(0, "end")
            self._set_status("已保存配置：" + name, "#4ade80")

    def load_config(self):
        name = self.config_combo.get()
        cfg = next((c for c in self.configs if c.get("name") == name), None)
        if not cfg:
            self._set_status("请先选择一个已保存配置", "#f87171")
            return
        self._apply_config_data(cfg)
        self.config_name.delete(0, "end")
        self.config_name.insert(0, name)
        self._set_status("已载入配置：" + name, "#4ade80")

    def delete_config(self):
        name = self.config_combo.get()
        idx = next((i for i, c in enumerate(self.configs) if c.get("name") == name), None)
        if idx is None:
            self._set_status("没有可删除的配置", "#f87171")
            return
        if not tb.Messagebox.askyesno("删除配置", "确定删除配置「%s」吗？" % name):
            return
        self.configs.pop(idx)
        if self._write_configs():
            self._refresh_config_list()
            self._set_status("已删除配置：" + name, "#fbbf24")

    # ---------- 按键学习（通道 + 总开关） ----------
    def _trigger_display(self, ch):
        return "已绑定：" + ch.trigger["name"] if ch.trigger else "点击绑定触发键"

    def _master_display(self):
        return "已绑定：" + self.master_trigger["name"] if self.master_trigger else "绑定总开关键"

    def _capture_store(self, target):
        return self.master_capture_events if target == "master" else target.capture_events

    def _push_detect(self, target):
        names = [e[3] for e in self._capture_store(target)]
        if not names:
            return
        text = "检测到：" + " + ".join(names)
        if target == "master":
            self.ui_queue.put(("master_detect", text))
        else:
            self.ui_queue.put(("detect", target.index, text))

    def _begin_capture_target(self, target):
        if target == "master":
            self.stop_all()
            self.master_capture_events = []
            self.ui_queue.put(("master_bind_text", "请按总开关键…"))
            self.ui_queue.put(("master_detect", ""))
            self.ui_queue.put(("status", "等待总开关键", "#fbbf24"))
        else:
            self.stop_channel(target)
            target.capture_events = []
            self.ui_queue.put(("bind_text", target.index, "请按下触发键…"))
            self.ui_queue.put(("detect", target.index, ""))
            self.ui_queue.put(("ch_status", target.index, "等待按键", "#fbbf24"))
        self.capture_target = target
        self.root.after(800, lambda t=target: self.finish_capture(t))

    def begin_capture(self, ch):
        self._begin_capture_target(ch)

    def begin_master_capture(self):
        self._begin_capture_target("master")

    def finish_capture(self, target):
        if self.capture_target != target:
            return
        self.capture_target = None
        events = list(self._capture_store(target))
        self._capture_store(target).clear()
        mouse_pressed = [e for e in events if e[0] == "mouse" and e[2]]
        key_pressed = [e for e in events if e[0] == "key" and not is_modifier(e[1])]
        chosen = None
        if mouse_pressed:
            side = [e for e in mouse_pressed if e[1] in (mouse.Button.x1, mouse.Button.x2)]
            chosen = (side or mouse_pressed)[0]
        elif key_pressed:
            chosen = key_pressed[0]
        if not chosen:
            self._capture_failed(target, "未检测到按键，请重试")
            return
        if target == "master":
            if any(same_trigger(chosen, ch.trigger) for ch in self.channels):
                self._capture_failed(target, "该键已被某个通道绑定")
                return
            self.master_trigger = {"kind": chosen[0], "value": chosen[1], "name": chosen[3]}
            self.ui_queue.put(("master_bind_text", self._master_display()))
            self.ui_queue.put(("status", "总开关键已绑定 " + chosen[3], "#4ade80"))
            return
        if same_trigger(chosen, self.master_trigger):
            self._capture_failed(target, "该键已绑定总开关")
            return
        other = self.channels[1 - target.index]
        if same_trigger(chosen, other.trigger):
            self._capture_failed(target, "该键已绑定另一通道")
            return
        if chosen[0] == "mouse" and chosen[1] == target.click_button:
            self._capture_failed(target, "触发键不能与点击键相同")
            return
        target.trigger = {"kind": chosen[0], "value": chosen[1], "name": chosen[3]}
        self.ui_queue.put(("bind_text", target.index, self._trigger_display(target)))
        self.ui_queue.put(("ch_status", target.index, "已绑定 " + chosen[3], "#4ade80"))

    def _capture_failed(self, target, message):
        if target == "master":
            self.ui_queue.put(("master_bind_text", self._master_display()))
            self.ui_queue.put(("status", message, "#f87171"))
        else:
            self.ui_queue.put(("bind_text", target.index, self._trigger_display(target)))
            self.ui_queue.put(("ch_status", target.index, message, "#f87171"))

    # ---------- 设置 ----------
    def on_click_change(self, ch):
        mapping = {"鼠标左键": mouse.Button.left, "鼠标右键": mouse.Button.right,
                   "鼠标中键": mouse.Button.middle}
        new_button = mapping[ch.click_combo.get()]
        if ch.trigger and ch.trigger["kind"] == "mouse" and new_button == ch.trigger["value"]:
            ch.click_combo.current(ch.click_index)
            self.ui_queue.put(("ch_status", ch.index, "点击键不能与触发键相同", "#f87171"))
            return
        ch.click_button = new_button
        ch.click_index = ch.click_combo.current()
        self.ui_queue.put(("card_text", ch.index, ch.display_name()))

    def _read_cps(self, ch):
        try:
            low = float(ch.min_cps.get())
            high = float(ch.max_cps.get())
        except ValueError:
            low, high = 20.0, 30.0
        low = min(max(low, 1.0), 100.0)
        high = min(max(high, 1.0), 100.0)
        if low > high:
            low, high = high, low
        return low, high

    def refresh_cps(self, ch):
        ch.cps_low, ch.cps_high = self._read_cps(ch)

    # ---------- 连点 ----------
    def toggle_enabled(self):
        self.enabled = not self.enabled
        if not self.enabled:
            self.stop_all()
            for ch in self.channels:
                ch.emergency = False
        self.ui_queue.put(("toggle_text",
                           "停用双通道" if self.enabled else "启用双通道",
                           "secondary" if self.enabled else "success"))
        self._set_status("已启用 · 等待触发" if self.enabled else "未启用",
                         "#4ade80" if self.enabled else "#9ca3af")
        for ch in self.channels:
            self._set_channel_status(ch, "已启用 · 等待触发" if self.enabled else "未启用",
                                     "#4ade80" if self.enabled else "#9ca3af")

    def _set_status(self, text, color):
        self.ui_queue.put(("status", text, color))

    def _set_channel_status(self, ch, text, color):
        self.ui_queue.put(("ch_status", ch.index, text, color))

    def _sleep_until(self, target, stop_event):
        while True:
            if stop_event.is_set():
                return False
            remaining = target - time.perf_counter()
            if remaining <= 0:
                return True
            if remaining > 0.003:
                time.sleep(min(remaining - 0.002, 0.03))
            else:
                while time.perf_counter() < target:
                    if stop_event.is_set():
                        return False

    def _click_loop(self, ch):
        next_click = time.perf_counter()
        while not ch.stop_event.is_set():
            cps = random.uniform(ch.cps_low, ch.cps_high)
            next_click = max(next_click, time.perf_counter()) + 1.0 / cps
            if not self._sleep_until(next_click, ch.stop_event):
                break
            try:
                self.controller.click(ch.click_button)
            except Exception:
                break
            ch.click_count += 1
            ch.last_cps = cps
            self.ui_queue.put(("cps", ch.index, cps, ch.click_count))
        ch.last_cps = None
        self.ui_queue.put(("reset_cps", ch.index, ch.click_count))

    def start_channel(self, ch):
        if ch.running or not self.enabled or ch.emergency or ch.trigger is None:
            return
        ch.stop_event.clear()
        ch.running = True
        ch.click_thread = threading.Thread(target=self._click_loop, args=(ch,), daemon=True)
        ch.click_thread.start()
        self._set_channel_status(ch, "连点中…", "#f87171")

    def stop_channel(self, ch, notify=True):
        if not ch.running:
            return
        ch.stop_event.set()
        ch.running = False
        if notify:
            self._set_channel_status(ch, "已启用 · 等待触发" if self.enabled else "未启用",
                                     "#4ade80" if self.enabled else "#9ca3af")

    def stop_all(self, notify=True):
        for ch in self.channels:
            self.stop_channel(ch, notify)

    # ---------- 全局监听 ----------
    def on_mouse_click(self, x, y, button, pressed):
        if self.capture_target is not None:
            if pressed:
                self._capture_store(self.capture_target).append(
                    ("mouse", button, True, MOUSE_NAMES.get(button, "鼠标按键")))
                self._push_detect(self.capture_target)
            return
        if (self.master_trigger and self.master_trigger["kind"] == "mouse"
                and button == self.master_trigger["value"]):
            if pressed and not self.master_held:
                self.master_held = True
                self.toggle_enabled()
            elif not pressed:
                self.master_held = False
            return
        if not self.enabled:
            return
        for ch in self.channels:
            if ch.trigger and ch.trigger["kind"] == "mouse" and button == ch.trigger["value"]:
                if pressed and not ch.emergency:
                    self.start_channel(ch)
                elif not pressed:
                    ch.emergency = False
                    self.stop_channel(ch)

    def on_key_press(self, key):
        if self.capture_target is not None:
            target = self.capture_target
            if key == keyboard.Key.esc:
                self.capture_target = None
                self._capture_store(target).clear()
                if target == "master":
                    self.ui_queue.put(("master_bind_text", self._master_display()))
                    self.ui_queue.put(("master_detect", ""))
                    self.ui_queue.put(("status", "已取消设置", "#9ca3af"))
                else:
                    self.ui_queue.put(("bind_text", target.index, self._trigger_display(target)))
                    self.ui_queue.put(("detect", target.index, ""))
                    self.ui_queue.put(("ch_status", target.index, "已取消设置", "#9ca3af"))
            else:
                self._capture_store(target).append(("key", key, True, key_name(key)))
                self._push_detect(target)
            return
        if key == keyboard.Key.esc:
            for ch in self.channels:
                ch.emergency = True
                self.stop_channel(ch)
            self._set_status("已紧急停止全部通道", "#f87171")
            return
        if (self.master_trigger and self.master_trigger["kind"] == "key"
                and key == self.master_trigger["value"]):
            if not self.master_held:
                self.master_held = True
                self.toggle_enabled()
            return
        for ch in self.channels:
            if (self.enabled and ch.trigger and ch.trigger["kind"] == "key"
                    and key == ch.trigger["value"] and not ch.emergency):
                self.start_channel(ch)

    def on_key_release(self, key):
        if key == keyboard.Key.esc:
            for ch in self.channels:
                ch.emergency = False
        if (self.master_trigger and self.master_trigger["kind"] == "key"
                and key == self.master_trigger["value"]):
            self.master_held = False
        for ch in self.channels:
            if ch.trigger and ch.trigger["kind"] == "key" and key == ch.trigger["value"]:
                ch.emergency = False
                self.stop_channel(ch)

    # ---------- 系统托盘 ----------
    def _setup_tray(self):
        if os.environ.get("CLICKER_SELFTEST") == "1":
            return
        menu = pystray.Menu(
            pystray.MenuItem("显示窗口", self.tray_show, default=True),
            pystray.MenuItem("退出程序", self.tray_quit),
        )
        self.tray_icon = pystray.Icon("DualClicker", make_tray_image(),
                                      "双通道连点器", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def tray_show(self, icon=None, item=None):
        self.root.after(0, self.show_window)

    def tray_quit(self, icon=None, item=None):
        self.root.after(0, self.quit_app)

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(60, lambda: apply_dark_titlebar(self.root))

    def hide_to_tray(self):
        self.root.withdraw()

    def on_window_close(self):
        # 点窗口 X：记下当前窗口大小后隐藏到托盘，程序继续运行
        self._save_last_session()
        self.hide_to_tray()

    def quit_app(self):
        self._save_last_session()
        self.stop_all(notify=False)  # 即将退出，不必再排队刷新状态栏
        if self.poll_job is not None:
            try:
                self.root.after_cancel(self.poll_job)
            except Exception:
                pass
        self.mouse_listener.stop()
        self.key_listener.stop()
        for win in (self.hud, getattr(self, "hud_text", None)):
            if win is not None:
                try:
                    win.destroy()
                except Exception:
                    pass
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        self.root.destroy()

    def on_close(self):
        # 供脚本调用：真正退出
        self.quit_app()


if __name__ == "__main__":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tb.Window(themename="darkly")
    app = ClickerApp(root)
    root.after(150, lambda: apply_dark_titlebar(root))
    if os.environ.get("CLICKER_SELFTEST") == "1":
        root.withdraw()
        root.after(1200, root.destroy)
    root.mainloop()
