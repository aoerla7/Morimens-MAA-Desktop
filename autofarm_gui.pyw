# -*- coding: utf-8 -*-
"""
忘却前夜maa小助手 · 控制界面
启动方法：双击本文件（或桌面快捷方式）
"""
import json
import math
import re
import queue
import sys
import threading
import webbrowser
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

import keyboard

from farm_core import ROOT, FINISHED, ABORTED
from hotkeys import (ACTIONS, ACTION_LABEL, DEFAULT_HOTKEYS, HotkeyManager,
                     normalize, pretty)
from core.catalog import ACTIVITIES, CATALOG, PACKS, PACK_ERRORS, verify_selection
from core.app_update_ui import UpdateReminder
from core.app_version import APP_VERSION, version_key
from core.errors import FarmStop
from core.timing import Timing
from paths import STORE
from core import admin_launch, update_ui
from core.navigation import FARM_PAGES
from steam_farm import STEAM_CUSTOM, STEAM_REGULAR, SteamWorker
from platforms.steam.device import CLIENT_STEAM, CLIENT_TW

CONFIG = ROOT / "config.json"
DEFAULT_RUNS = 100
DEFAULT_MODE = STEAM_REGULAR
AVAILABLE_MODES = (STEAM_REGULAR, STEAM_CUSTOM)
LEGACY_EMULATOR_MODES = {
    "常规活动（模拟器后台）": STEAM_REGULAR,
    "自定义活动（模拟器后台）": STEAM_CUSTOM,
    "常规活动（模拟器点击）": STEAM_REGULAR,
    "自定义活动（模拟器点击）": STEAM_CUSTOM,
    "周年活动（模拟器）": STEAM_REGULAR,
    "角色活动（模拟器）": STEAM_REGULAR,
    "MuMu 后台（七步）": STEAM_REGULAR,
    "角色活动（后台挂机）": STEAM_REGULAR,
    "自定义刷本（模拟器）": STEAM_CUSTOM,
    "向未竟之国·单轮（模拟器）": STEAM_CUSTOM,
    "自定义选关（模拟器）": STEAM_CUSTOM,
}
SAVED_MODES = {STEAM_REGULAR: "常规活动（客户端后台）", STEAM_CUSTOM: "自定义活动（客户端后台）"}
OLD_MODE_NAMES = {
    **LEGACY_EMULATOR_MODES,
    **{saved: mode for mode, saved in SAVED_MODES.items()},
    "常规活动（Steam后台）": STEAM_REGULAR,
    "自定义活动（Steam后台）": STEAM_CUSTOM,
    "常规活动（主屏幕点击）": STEAM_REGULAR,
    "周年活动": STEAM_REGULAR,
    "角色活动": STEAM_REGULAR,
}

CLIENT_CHOICES = (("自动", "auto"), ("Steam 版", CLIENT_STEAM), ("台服版", CLIENT_TW))
CLIENT_MODE_LABELS = {value: label for label, value in CLIENT_CHOICES}

PROJECT_URL = "https://github.com/aoerla7/Morimens-MAA-Desktop"
FEEDBACK_URL = PROJECT_URL + "/issues/new/choose"
CONTACT_EMAIL = "2913375920@qq.com"
# GitHub 官方 favicon，随程序内置，打开界面无需联网。
# https://github.githubassets.com/favicons/favicon.png 和 favicon-dark.png
GITHUB_MARKS = {
    "light": (
        "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAACXBIWXMAAAsTAAALEwEAmpwYAAAAAXNSR0IArs4c6QAAAARn"
        "QU1BAACxjwv8YQUAAANTSURBVHgBvVeNTdtAFH7vbCilUptuYFQihUhNzQQJEzSZoGSChgkIEwATNJ0AmICM4ISKWCKoHiGt"
        "VDUCn1/v2cRx4nNIcNRPgpzvnd/fvT8jLAnLsgrGVqEOQlaR0AYECwgKIRFhpNYeITkQYFeOf195njdahi8+K7hUsgzcaCPi"
        "51jgElDKdGTweOK5rgcvUYAtNl+/PVbLFuSBoDP/j3Hiec5oaQUiqzevFdGCNYAAPEkPBzpviPmNYrlsr1M4g3kxz2KxbGto"
        "U6zb8nnoPBF7IIzyOeH8gvp/Gf2uCJUZRNRRK2e6FXnCsuxCSgEOuJTlBO3h4KZxP+jvKGbNWBFOu5AxdeO/aO9JMBwOb/vv"
        "792bJlBwNKsXWOYbeZx4jlxv4ubPlBG+2L+7c2ILLFtpPh4XslLLKtkWjGGUjHjeMzFI8fbpYYf5mPzAea5j+GjATOp4Tsg4"
        "s8B4ruPBkjDEBnuhKdgqBPyiPQSyBjlhZgS0qqZ1jgVhjGVddyCMWDC6kBP+FjgZQaxKu6wLFQU10GvQXsWlWeBrQwqaeqqo"
        "ClXjP+lIciyuYE0Yuj+mWZIACrI5Da15Arssq3bngAdpQZZYpcPlApHOoIKA/wVEraFCezdhZbbX6xkCW7M7Yg94uvPGtqzC"
        "mrBbsmtaAoInKICelkY5B5EECOWhdj9AR0TNRKtCbXevkluJ4l7la1alZdlCbhmXujh4wuluuXIMOYSrlD7LonOtCbvhh71K"
        "Ry0iLQlOwukW8HTSnrkuKFedEYne0HW6sEho0bbBDKqEcJgReJEYws6922s+teNpywzrtqQjuW10zYfgOs0EL4eDXkPHdLf8"
        "8UJdeB2WgE9ih0t9WAd4oQSfh+yVPmjgN+77fiAaqUZC8jyTa0DZtCQLJWvSZ+JCJF+JdkIYj2ctPiRJHPALPF4p5VphXc/A"
        "IlpCuCf/ivbkeW4otdXMFsRzIfq+mohuHVgBKnNooXBlULLLpr4LeCwPyLyIA1B94QhCJyDxS2Dw7m7QP3+JAmEgo2goe2YM"
        "yvgwmfVEEsNBH1dVQGf5BNpmxAd5EuaUhJzg+FF3vp813CzshkO33+Z0UUy+w7LgohaO5tjhd5UhrbXMFtwdeXx/9py6vlU6"
        "6T98qp4a9HCubgAAAABJRU5ErkJggg=="
    ),
    "dark": (
        "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAACXBIWXMAAAsTAAALEwEAmpwYAAAAAXNSR0IArs4c6QAAAARn"
        "QU1BAACxjwv8YQUAAAHdSURBVHgBvVeLbYNADDVdoHSDG4ENwgjpBMkG6QbtBkknIBtEnaDdADoBbEA6gWuXQ3GR7wOc8qSn"
        "SPhvkzuTQSQQMaefLXFDLIiGmFvxldgRG+IX8SPLsiukAAU2xDOxx3mo2BaWgismHnE9jrZ7s6tuMR1ajO0GKRaYNrhMorh3"
        "5VoSBjwzbxWDCy5Lil/ailgrPnMtAe2F2wn5Hm+J9Nbxp2AvZNKuVPwetdZrKJQuGfCPMI/0baTSOai0EJ4EKlmVC3tYCdRH"
        "wOBR5Q8wHK8aOhiO1bVorK8phqPd0/4dJIKnCxULa4dw3vEZTkK7S2oegVH0u2S3mfCpPDOcQNJKPdAK+nsJ7wW10Ixn4xA+"
        "pRwDD1x5fOUOdA6bDaQLXjpEHSfw7RC+QDrsHc+b8ZJxYXUS5OPg8b8bj2LfvvcKCxEIzshHRXkavhG3+H8HaK2zMiJoYXXr"
        "QPBKGplJsK3tjObk4gl+wXiYqfFJCHublLailZ4EysjgJ814upKdRHc4uYp4gPAIQmjRdc8oFRcwExHBjdTPFAcclOc8Kp5h"
        "uNN/iI90Or5DIAGHqCM+k30DEVU41/MI26jKo4DDX3JtAidcs1vg7eM0NoEeb98EBlIBAyu50DNzKv4F8Mg9kvfoSM0AAAAA"
        "SUVORK5CYII="
    ),
}

THEMES = {
    "light": dict(bg="#ffffff", panel="#f2f2f2", fg="#171717", muted="#666666",
                  line="#dedede", field="#ffffff", button="#e5e5e5",
                  accent="#3565b8", accent_hover="#2c549e", inverse="#ffffff",
                  run="#3565b8", ok="#2e7d32", warn="#b26a00", err="#c62828"),
    "dark": dict(bg="#181818", panel="#242424", fg="#f3f3f3", muted="#aaaaaa",
                 line="#444444", field="#303030", button="#393939",
                 accent="#7aa7e0", accent_hover="#8db5ea", inverse="#10151c",
                 run="#7aa7e0", ok="#7bc47f", warn="#e0a458", err="#ef8a8a"),
}


class SoftButton(tk.Canvas):
    """圆角按钮；仅在鼠标状态变化时短暂刷新。"""
    def __init__(self, parent, *, text, command, accent=False, width=72, height=34, **kwargs):
        super().__init__(parent, width=width, height=height, bd=0, highlightthickness=0,
                         takefocus=True, **kwargs)
        self.text, self.command, self.accent = text, command, accent
        self.state, self.hover, self.mix, self.timer = "normal", False, 0.0, None
        self.colors = THEMES["light"]
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))
        self.bind("<Button-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<space>", self._key)
        self.bind("<Return>", self._key)
        self.bind("<FocusIn>", lambda e: self._draw())
        self.bind("<FocusOut>", lambda e: self._draw())
        self.bind("<Configure>", lambda e: self._draw())

    def configure(self, cnf=None, **kw):
        if not hasattr(self, "colors"):
            return super().configure(cnf, **kw)
        self.text = kw.pop("text", self.text)
        self.state = kw.pop("state", self.state)
        if cnf is not None or kw:
            super().configure(cnf, **kw)
        self._draw()
    config = configure

    def set_theme(self, colors, font):
        self.colors, self.font = colors, font
        super().configure(background=colors["bg"])
        self._draw()

    def _hover(self, hover):
        self.hover = hover
        if self.timer is None:
            self._animate()

    def _animate(self):
        self.timer = None
        target = 1.0 if self.hover and self.state != "disabled" else 0.0
        self.mix += (target - self.mix) * .35
        if abs(target - self.mix) < .03:
            self.mix = target
        self._draw()
        if self.mix != target:
            self.timer = self.after(20, self._animate)

    def _press(self, event):
        if self.state != "disabled":
            self.focus_set()
            self._pressed = True

    def _release(self, event):
        if getattr(self, "_pressed", False) and self.state != "disabled" and 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
            self.command()
        self._pressed = False

    def _key(self, event):
        if self.state != "disabled":
            self.command()
        return "break"

    def _draw(self):
        self.delete("all")
        c = self.colors
        active = self.state != "disabled"
        base = c["accent"] if self.accent and active else c["button"]
        end = c["accent_hover"] if self.accent and active else c["line"]
        a = [int(base[i:i+2], 16) for i in (1, 3, 5)]
        b = [int(end[i:i+2], 16) for i in (1, 3, 5)]
        fill = "#" + "".join(f"{round(x + (y-x)*self.mix):02x}" for x, y in zip(a, b))
        w, h = max(2, self.winfo_width()), max(2, self.winfo_height())
        radius = min(9, h / 3)
        self.create_polygon(1, radius, 1, 1, radius, 1, w-radius, 1, w-1, 1, w-1, radius,
                            w-1, h-radius, w-1, h-1, w-radius, h-1, radius, h-1, 1, h-1, 1, h-radius,
                            smooth=True, splinesteps=16, fill=fill,
                            outline=c["muted"] if self.focus_get() is self else fill)
        fg = c["muted"] if not active else c["inverse"] if self.accent else c["fg"]
        if self.text in ("☾", "☀"):
            self._draw_icon(fg, fill)
        else:
            self.create_text(w/2, h/2, text=self.text, fill=fg, font=getattr(self, "font", ("Microsoft YaHei UI", 9)))

    def _draw_icon(self, fg, fill):
        """明暗切换小图标：月牙和太阳外框一样大（18px），居中绘制。"""
        x, y = self.winfo_width() / 2, self.winfo_height() / 2
        if self.text == "☾":
            self.create_oval(x-6.5, y-6.5, x+6.5, y+6.5, fill=fg, outline=fg)
            self.create_oval(x-2.5, y-8, x+9, y+3.5, fill=fill, outline=fill)
        else:
            self.create_oval(x-4.5, y-4.5, x+4.5, y+4.5, fill=fg, outline=fg)
            for angle in range(0, 360, 45):
                dx = math.cos(math.radians(angle))
                dy = math.sin(math.radians(angle))
                self.create_line(x+6.5*dx, y+6.5*dy, x+9*dx, y+9*dy,
                                 fill=fg, width=2, capstyle="round")


def layout_size(width, height, dpi, screen):
    """按 Tk 实际字体缩放预留空间，给窗口边框和任务栏留余量。"""
    scale = dpi / 96
    return (min(round(width * scale), round(screen[0] * .94)),
            min(round(height * scale), round(screen[1] * .86)))


def fit_panel(win, width, height):
    size = layout_size(width, height, win.winfo_fpixels("1i"),
                       (win.winfo_screenwidth(), win.winfo_screenheight()))
    # 只设置下限，允许 Tk 按实际控件宽度自动扩展。
    win.minsize(*size)
    return size[0]


def read_config():
    try:
        with CONFIG.open(encoding="utf-8") as stream:
            data = json.load(stream)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_client_mode(data=None):
    """读取客户端版本选择：auto / steam / tw，无效或缺失回退自动。"""
    source = read_config() if data is None else data
    mode = source.get("client_mode", "auto") if isinstance(source, dict) else "auto"
    return mode if isinstance(mode, str) and mode in CLIENT_MODE_LABELS else "auto"


def needs_client_confirmation(data):
    mode = data.get("mode")
    if data.get("confirm_client") is True:
        return True
    if isinstance(mode, str) and (mode in OLD_MODE_NAMES or mode in AVAILABLE_MODES):
        return mode in LEGACY_EMULATOR_MODES
    return bool(data.get("mumu_root"))


def load_config():
    """返回 (上次填的次数, 上次选的模式, 快捷键字典)

    兼容旧配置：老版本只有 last_runs / mode，没有 hotkeys 字段时用默认值。
    """
    try:
        d = read_config()
        mode = d.get("mode", DEFAULT_MODE)
        mode = OLD_MODE_NAMES.get(mode, mode) if isinstance(mode, str) else DEFAULT_MODE
        if mode not in AVAILABLE_MODES:
            mode = DEFAULT_MODE
        hk = dict(DEFAULT_HOTKEYS)
        saved = d.get("hotkeys")
        if isinstance(saved, dict):
            for a, _ in ACTIONS:
                if a in saved:
                    hk[a] = normalize(saved[a])
            # 旧配置若只保存了其他动作，优先保留用户已占用的按键。
            if "hard" not in saved and hk["hard"] in (hk["start"], hk["pause"]):
                hk["hard"] = ""
        return int(d.get("last_runs", DEFAULT_RUNS)), mode, hk
    except Exception:
        return DEFAULT_RUNS, DEFAULT_MODE, dict(DEFAULT_HOTKEYS)


def save_config(runs, mode, hotkeys=None, *, client=None, client_mode=None,
                client_confirmed=False, humanize=None):
    """写配置。hotkeys 为 None 时保留文件里已有的（避免只改次数时把快捷键抹掉）"""
    data = read_config()
    if not client_confirmed and needs_client_confirmation(data):
        data["confirm_client"] = True
    else:
        data.pop("confirm_client", None)
    data.pop("mumu_root", None)
    data["last_runs"] = int(runs)
    data["mode"] = SAVED_MODES.get(mode, mode)
    if hotkeys is not None:
        data["hotkeys"] = {a: normalize(hotkeys.get(a, "")) for a, _ in ACTIONS}
    if client is not None:
        data["client"] = str(client)
    if client_mode is not None:
        data["client_mode"] = client_mode if client_mode in CLIENT_MODE_LABELS else "auto"
    if humanize is not None:
        data["humanize"] = bool(humanize)
    try:
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        return True
    except OSError:
        return False


class App:
    def __init__(self, root, *, selftesting=False):
        self.resource_busy = self.restart_required = False
        self.selftesting = selftesting
        self.root = root
        root.title("忘却前夜maa小助手")
        panel_width = fit_panel(root, 740, 540)

        self.worker = None
        self.worker_thread = None
        self._client_confirmation_open = False
        self._shown_notice = False
        self._finished_handled = False
        self.log_q = queue.Queue()
        self._timing = Timing()
        self._announced_round = None
        self._mouse_wait = False
        self._log_lines_since_trim = 0
        self.ui_q = queue.Queue()       # 快捷键设置等线程回调
        runs0, mode0, hk0 = load_config()
        self.hotkeys = hk0
        self._capture_action = None     # 正在等待用户按键的动作（None = 没在设置）
        self._capture_win = None
        self._hk_vars = {}              # 设置窗口里每行的键名显示
        self._hk_btns = {}              # 设置窗口里每行的「设置」按钮

        self.theme = read_config().get("theme", "light")
        if self.theme not in THEMES:
            self.theme = "light"
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        # 统一用系统雅黑，宋体做控制台界面显得老旧
        self.font_family = "Microsoft YaHei UI"
        self._progress_done = 0
        self._progress_total = 0
        self._progress_state = "待机"
        self._progress_step = "准备开始"
        self._progress_notice = ""
        self._ring_shown = 0.0    # 进度环当前画出的比例（向目标值缓动）
        self._pulse = 0.0         # 运行中状态点的呼吸相位

        header = ttk.Frame(root, padding=(14, 9))
        header.pack(fill="x")
        title = ttk.Frame(header)
        title.pack(side="left")
        ttk.Label(title, text="忘却前夜maa小助手", style="Title.TLabel").pack(side="left")
        self.version_label = ttk.Label(title, text=f" (v{APP_VERSION})", style="Muted.TLabel")
        self.version_label.pack(side="left")
        self.app_updates = UpdateReminder(self, THEMES)
        header_font = tkfont.Font(root=root, family=self.font_family, size=9)

        def header_width(text, minimum):
            return max(minimum, header_font.measure(text) + 16)
        self.folder_button = SoftButton(header, text="文件夹", command=self.on_open_dir, width=header_width("文件夹", 68), height=30)
        self.folder_button.pack(side="right")
        self.hotkey_button = SoftButton(header, text="快捷键", command=self.on_hotkeys, width=header_width("快捷键", 68), height=30)
        self.hotkey_button.pack(side="right", padx=5)
        self.resource_button = SoftButton(header, text="资源", command=self.on_resources, width=header_width("资源 ↑", 56), height=30)
        self.resource_button.pack(side="right", padx=(0, 5))
        self.update_button = SoftButton(header, text="检查更新", command=self.app_updates.check_manually,
                                        width=header_width("检查更新", 76), height=30)
        self.update_button.pack(side="right", padx=(0, 5))
        self.theme_button = SoftButton(header, text="☾", command=self.toggle_theme, width=40, height=30)
        self.theme_button.pack(side="right", padx=(0, 8))

        body = ttk.Frame(root)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=9, uniform="columns")
        body.columnconfigure(1, weight=16, uniform="columns")
        body.rowconfigure(0, weight=1)
        left = ttk.Frame(body, padding=(14, 12), style="Panel.TFrame")
        left.grid(row=0, column=0, sticky="nsew")
        right = ttk.Frame(body, padding=(14, 12))
        right.grid(row=0, column=1, sticky="nsew")
        ttk.Label(left, text="任务设置", style="PanelTitle.TLabel").pack(anchor="w", pady=(0, 12))
        ttk.Label(left, text="运行模式", style="PanelMuted.TLabel").pack(anchor="w")
        self.mode_var = tk.StringVar(value=mode0)
        self.mode_box = ttk.Combobox(left, textvariable=self.mode_var,
                                     values=list(AVAILABLE_MODES), state="readonly", width=1)
        self.mode_box.pack(fill="x", pady=(4, 12))
        self.mode_box.bind("<<ComboboxSelected>>", self.on_mode_change)

        ttk.Label(left, text="客户端版本", style="PanelMuted.TLabel").pack(anchor="w")
        self.client_var = tk.StringVar(value=CLIENT_MODE_LABELS[load_client_mode(read_config())])
        self.client_box = ttk.Combobox(left, values=[name for name, _ in CLIENT_CHOICES],
                                       textvariable=self.client_var, width=1, state="readonly")
        self.client_box.pack(fill="x", pady=(4, 12))
        self.client_box.bind("<<ComboboxSelected>>", self.on_client_change)

        self.target_row = ttk.Frame(left, style="Panel.TFrame")
        ttk.Label(self.target_row, text="活动", style="PanelMuted.TLabel").pack(anchor="w")
        self.activity_var = tk.StringVar(value=next(iter(ACTIVITIES), "暂无开放活动"))
        self.activity_box = ttk.Combobox(self.target_row, values=tuple(ACTIVITIES),
                                         textvariable=self.activity_var, width=1, state="readonly")
        self.activity_box.pack(fill="x", pady=(4, 12))
        self.activity_box.bind("<<ComboboxSelected>>", self.choose_activity)
        ttk.Label(self.target_row, text="关卡", style="PanelMuted.TLabel").pack(anchor="w")
        self.stage_box = ttk.Combobox(self.target_row, width=1, state="readonly")
        self.stage_box.pack(fill="x", pady=(4, 4))
        self.difficulty_label = ttk.Label(self.target_row, style="PanelMuted.TLabel")

        self.runs_frame = ttk.Frame(left, style="Panel.TFrame")
        self.runs_frame.pack(fill="x", pady=(8, 0))
        ttk.Label(self.runs_frame, text="刷本次数", style="PanelMuted.TLabel").pack(anchor="w")
        self.runs_var = tk.StringVar(value=str(runs0))
        self.runs_entry = ttk.Entry(self.runs_frame, width=1, textvariable=self.runs_var)
        self.runs_entry.pack(fill="x", pady=(4, 0))
        self.humanize_var = tk.BooleanVar(value=read_config().get("humanize") is True)
        self.humanize_box = ttk.Checkbutton(left, text="拟人化操作", variable=self.humanize_var,
                                          style="Panel.TCheckbutton", command=self.save_humanize)
        self.humanize_box.pack(anchor="w", pady=(10, 2))
        ttk.Label(left, text="结算随机停留，操作间隔和部分点击位置略有变化。",
                  style="PanelMuted.TLabel", wraplength=panel_width // 2 - 25).pack(anchor="w")
        self.choose_activity()

        # 把联系入口放在设置区下缘，避免挤占任务操作和日志空间。
        contact = ttk.Frame(left, style="Panel.TFrame")
        contact.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Separator(contact).pack(fill="x", pady=(0, 6))
        links = ttk.Frame(contact, style="Panel.TFrame")
        links.pack(fill="x")
        self.github_marks = {}
        for theme, data in GITHUB_MARKS.items():
            mark = tk.PhotoImage(master=root, data=data)
            self.github_marks[theme] = mark.subsample(2) if root.winfo_fpixels("1i") < 150 else mark
        self.github_link = ttk.Button(links, text=" GitHub", compound="left", style="Link.TButton",
                                      command=lambda: self.open_project(PROJECT_URL))
        self.github_link.pack(side="left")
        self.feedback_link = ttk.Button(links, text="问题反馈 ↗", style="Link.TButton",
                                        command=lambda: self.open_project(FEEDBACK_URL))
        self.feedback_link.pack(side="right")
        self.email_link = ttk.Button(contact, text=CONTACT_EMAIL + "  复制", style="Link.TButton",
                                     command=self.copy_email)
        self.email_link.pack(anchor="w", pady=(3, 0))
        self.email_timer = None

        progress = ttk.Frame(right)
        progress.pack(fill="x", pady=(0, 10))
        self.ring_size = round(100 * root.winfo_fpixels("1i") / 96)
        self.ring = tk.Canvas(progress, width=self.ring_size, height=self.ring_size, highlightthickness=0, bd=0)
        self.ring.pack(side="left", padx=(0, 14))
        self.hk_summary = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="待机")
        self.step_var = tk.StringVar(value="准备开始")
        self.count_var = tk.StringVar(value="0 / 0 次")
        status = ttk.Frame(progress)
        status.pack(side="left", fill="both", expand=True)
        head = ttk.Frame(status)
        head.pack(anchor="w", pady=(9, 3))
        self.status_dot = tk.Canvas(head, width=12, height=12, highlightthickness=0, bd=0)
        self.status_dot.pack(side="left", padx=(0, 6))
        self.status_label = ttk.Label(head, textvariable=self.status_var, style="Status.TLabel")
        self.status_label.pack(side="left")
        ttk.Label(status, textvariable=self.step_var, style="Muted.TLabel", wraplength=panel_width // 3).pack(anchor="w")
        ttk.Label(status, textvariable=self.count_var).pack(anchor="w", pady=(5, 0))
        ttk.Separator(right).pack(fill="x", pady=(0, 10))
        strip = ttk.Frame(right)
        strip.pack(fill="x", pady=(0, 10))
        self.time_vars = []
        for index, label in enumerate(("上一局耗时", "平均每局", "预计剩余", "预计完成")):
            strip.columnconfigure(index, weight=1)
            title = ttk.Label(strip, text=label, style="Muted.TLabel")
            title.grid(row=0, column=index, sticky="w")
            value = tk.StringVar(value="--")
            self.time_vars.append(value)
            style = "Finish.TLabel" if index == 3 else "Time.TLabel"
            ttk.Label(strip, textvariable=value, width=(10, 10, 12, 13)[index],
                      style=style).grid(row=1, column=index, sticky="w", pady=(3, 0))
            if index == 3:
                self.finish_title = title
        ttk.Separator(right).pack(fill="x", pady=(0, 10))
        ttk.Label(right, text="运行日志", style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        log_frame = ttk.Frame(right)
        log_frame.pack(fill="both", expand=True)
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical")
        log_scroll.pack(side="right", fill="y")
        self.log_box = tk.Text(log_frame, width=1, height=6, state="disabled",
                               font=(self.font_family, 9), relief="flat", bd=0,
                               wrap="word", padx=8, pady=6, yscrollcommand=log_scroll.set)
        self.log_box.pack(side="left", fill="both", expand=True)
        log_scroll.configure(command=self.log_box.yview)

        footer = ttk.Frame(root, padding=(12, 9))
        footer.pack(fill="x")
        self.tip_var = tk.StringVar(value="")
        self.btn_hard = SoftButton(footer, text="停止", command=self.on_hard)
        self.btn_hard.config(state="disabled")
        self.btn_hard.pack(side="right", padx=(10, 0))
        self.btn_pause = SoftButton(footer, text="暂停", command=self.on_pause)
        self.btn_pause.config(state="disabled")
        self.btn_pause.pack(side="right", padx=(10, 0))
        self.btn_start = SoftButton(footer, text="开始", command=self.on_start, accent=True)
        self.btn_start.pack(side="right", padx=(10, 0))
        ttk.Label(footer, textvariable=self.tip_var, style="Muted.TLabel",
                  wraplength=panel_width // 2 - 30).pack(side="left", fill="x", expand=True)
        self.refresh_target_controls()
        self.apply_theme()

        # 全局快捷键（底层键盘钩子，游戏在前台也生效）
        self.hotkey_mgr = HotkeyManager(handler=self._hotkey_fired, log=self._log)
        if not selftesting:
            self.hotkeys = self.hotkey_mgr.apply(self.hotkeys)
        self._refresh_hotkey_ui()
        for folder, reason in PACK_ERRORS.items():
            self._log(f"已跳过活动目录 {folder}，{reason}")

        self.root.after(200, self._poll_log)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def open_project(self, url):
        try:
            if webbrowser.open(url):
                return
        except (OSError, webbrowser.Error):
            pass
        messagebox.showwarning("无法打开浏览器", f"请在浏览器中打开以下地址：\n{url}", parent=self.root)

    def copy_email(self):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(CONTACT_EMAIL)
        except tk.TclError:
            messagebox.showwarning("复制失败", f"请手动复制邮箱：{CONTACT_EMAIL}", parent=self.root)
            return
        if self.email_timer is not None:
            self.root.after_cancel(self.email_timer)
        self.email_link.configure(text=CONTACT_EMAIL + "  已复制")
        self.email_timer = self.root.after(1800, self.reset_email)

    def reset_email(self):
        self.email_timer = None
        self.email_link.configure(text=CONTACT_EMAIL + "  复制")

    def apply_theme(self):
        c = THEMES[self.theme]
        s = self.style
        self.root.configure(background=c["bg"])
        self.root.option_add("*TCombobox*Listbox.background", c["field"])
        self.root.option_add("*TCombobox*Listbox.foreground", c["fg"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", c["button"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", c["fg"])
        s.configure(".", font=(self.font_family, 9), background=c["bg"], foreground=c["fg"])
        s.configure("TFrame", background=c["bg"])
        s.configure("Panel.TFrame", background=c["panel"])
        s.configure("TLabel", background=c["bg"], foreground=c["fg"])
        s.configure("Title.TLabel", font=(self.font_family, 12, "bold"))
        s.configure("Section.TLabel", font=(self.font_family, 11, "bold"))
        s.configure("Status.TLabel", font=(self.font_family, 11, "bold"))
        s.configure("Time.TLabel", font=(self.font_family, 10, "bold"))
        s.configure("Finish.TLabel", font=(self.font_family, 10, "bold"), foreground=c["run"])
        s.configure("Muted.TLabel", foreground=c["muted"])
        s.configure("PanelTitle.TLabel", background=c["panel"], foreground=c["fg"], font=(self.font_family, 11, "bold"))
        s.configure("PanelMuted.TLabel", background=c["panel"], foreground=c["muted"])
        s.configure("Panel.TCheckbutton", background=c["panel"], foreground=c["fg"])
        s.map("Panel.TCheckbutton", foreground=[("disabled", c["muted"])],
              background=[("active", c["panel"])])
        s.configure("TButton", padding=(8, 5), background=c["button"], foreground=c["fg"], bordercolor=c["line"])
        s.map("TButton", background=[("active", c["line"])], foreground=[("disabled", c["muted"])])
        s.layout("Link.TButton", [("Button.focus", {"children": [
            ("Button.padding", {"children": [("Button.label", {"sticky": "w"})]})]})])
        s.configure("Link.TButton", background=c["panel"], foreground=c["muted"],
                    focuscolor=c["accent"], padding=(1, 2), width=0)
        s.map("Link.TButton", foreground=[("active", c["accent"]), ("focus", c["accent"])],
              background=[("active", c["panel"])])
        for link in (self.github_link, self.feedback_link, self.email_link):
            link.configure(cursor="hand2")
        self.github_link.configure(image=self.github_marks[self.theme])
        s.configure("Accent.TButton", background=c["accent"], foreground=c["inverse"])
        s.map("Accent.TButton", background=[("disabled", c["button"]), ("active", c["muted"])], foreground=[("disabled", c["muted"])])
        s.configure("Tool.TButton", padding=(6, 3), background=c["bg"], bordercolor=c["bg"])
        s.configure("TEntry", fieldbackground=c["field"], foreground=c["fg"], bordercolor=c["line"], padding=(6, 5))
        s.configure("TCombobox", fieldbackground=c["field"], foreground=c["fg"], background=c["button"], bordercolor=c["line"], padding=(6, 4), arrowcolor=c["fg"],
                    selectbackground=c["field"], selectforeground=c["fg"])
        s.map("TCombobox", fieldbackground=[("readonly", c["field"]), ("disabled", c["panel"])],
              foreground=[("readonly", c["fg"]), ("disabled", c["muted"])],
              selectbackground=[("readonly", c["field"]), ("focus", c["field"]), ("selected", c["field"]), ("!readonly", c["field"])],
              selectforeground=[("readonly", c["fg"]), ("focus", c["fg"]), ("selected", c["fg"]), ("!readonly", c["fg"])])
        s.configure("TScrollbar", background=c["button"], troughcolor=c["bg"], bordercolor=c["bg"], arrowcolor=c["muted"])
        s.configure("TSeparator", background=c["line"])
        self.theme_button.configure(text="☾" if self.theme == "light" else "☀")
        for button in (self.btn_start, self.btn_pause, self.btn_hard, self.theme_button, self.folder_button, self.hotkey_button,
                       self.resource_button, self.update_button):
            button.set_theme(c, (self.font_family, 9))
        self.log_box.configure(background=c["panel"], foreground=c["fg"], insertbackground=c["fg"],
                               selectbackground=c["button"], selectforeground=c["fg"])
        self.log_box.tag_configure("time", foreground=c["muted"])
        self.log_box.tag_configure("ok", foreground=c["ok"])
        self.log_box.tag_configure("err", foreground=c["err"])
        self.status_dot.configure(background=c["bg"])
        self.status_label.configure(foreground=self._status_color())
        self._tick_pulse()
        self._draw_progress()
        if self._capture_win is not None and self._capture_win.winfo_exists():
            self._capture_win.configure(background=c["bg"])

    def toggle_theme(self):
        self.theme = "dark" if self.theme == "light" else "light"
        self.apply_theme()
        if not self.selftesting:
            data = read_config()
            data["theme"] = self.theme
            try:
                with CONFIG.open("w", encoding="utf-8") as stream:
                    json.dump(data, stream, ensure_ascii=False, indent=1)
            except OSError:
                self._log("无法保存主题设置，本次切换仍然生效。")

    def _status_color(self):
        """按当前状态给状态文字和圆点配色。"""
        c = THEMES[self.theme]
        state = str(self._progress_state)
        if state == "待机":
            return c["muted"]
        if state == "运行中":
            return c["run"]
        if state == FINISHED or "完成" in state:
            return c["ok"]
        if state == ABORTED or "停止" in state:
            return c["err"]
        if "暂停" in state:
            return c["warn"]
        return c["run"]

    def _tick_pulse(self):
        """状态圆点：运行中缓慢呼吸，其他状态静止；随状态变色。"""
        running = self._progress_state == "运行中"
        if running:
            self._pulse += .35
        color = self._status_color()
        canvas = self.status_dot
        canvas.delete("all")
        width = max(12, canvas.winfo_width() or 12)
        r = 3.2 + (1.1 * (0.5 + 0.5 * math.sin(self._pulse)) if running else 0)
        canvas.create_oval(width/2 - r, 6 - r, width/2 + r, 6 + r, fill=color, outline=color)

    def _display_log(self, body):
        """只精简界面。原文已由 _log 写入文件，未知提示默认保留。"""
        if body.startswith(("鼠标已空闲", "等待期间画面变化")):
            self._mouse_wait = False
        if body.startswith("前台鼠标正在移动或按下，"):
            if self._mouse_wait:
                return None
            self._mouse_wait = True
            return "正在使用鼠标，空闲后继续。", None
        if body.startswith(("游戏窗口当前为 ", "已确认游戏窗口画面 ")) or body.endswith("自动换算识别和操作坐标。"):
            return None
        if body.startswith(("画面=", "等待 AUTO 亮起，", "战斗画面被游戏放大裁切，",
                            "已清理 ", "客户端接手位置=", "接手位置=",
                            "MaaFramework 已连接")):
            return None
        if re.match(r"已确认 [a-z0-9_]+ → [a-z0-9_]+$", body) or " 从当前画面开始，目标 " in body:
            return None
        if body.startswith("状态=") and "，复核通过，点击 [" in body:
            self._mouse_wait = False
            if not body.startswith(("状态=s7_tiaozhan，", "状态=s1_zhuzhan，", "状态=s4_diaocha，")):
                return None
            number = self._progress_done + 1
            if self._announced_round == number:
                return None
            self._announced_round = number
            step = "正在准备战斗" if body.startswith("状态=s4_") else "正在选择助战"
            return f"开始第 {number} 局，{step}。", None
        if re.match(r"状态=[^，]+，(连续确认后点击|客户端滑动)", body):
            return None
        result = re.fullmatch(r"第 (\d+)/(\d+) 次完成（([^）]+)）(，用时 .+)?", body)
        if result:
            done, total, reason, elapsed = result.groups()
            if "结算" not in reason:
                return body, None
            if elapsed:
                suffix = "任务已完成。" if done == total else ""
                return f"第 {done} 局结算成功{elapsed}。{suffix}", "ok"
            suffix = "任务已完成。" if done == total else ""
            return f"第 {done} 局结算成功，已完成 {done} / {total} 局。{suffix}", "ok"
        if body.startswith("已连续确认 AUTO 亮起，"):
            return "自动战斗已开启。", None
        if body.startswith("游戏可见，暂停点击"):
            return "游戏窗口已打开，脚本暂停点击。最小化游戏后继续。", None
        if body.startswith("游戏已最小化，重新识别"):
            return "游戏已最小化，脚本继续运行。", None
        if body.startswith("Traceback ("):
            return "详细错误信息已记录在 run_log.txt。", "err"
        if body.startswith("现场截图："):
            return "已保存现场截图。", None
        if body.startswith(("已核对", "已恢复同一局")):
            body = body.partition("截图：")[0]
        body = re.sub(r"^状态=([^，]+)，判定依据=(.*?)，动作=", r"\1：\2，", body)
        body = re.sub(r"^状态=([^，]+)，", r"\1，", body)
        labels = {**FARM_PAGES, "battle_on": "自动战斗已开启", "battle_off": "自动战斗未开启",
                  "unknown": "暂未识别画面", "assist_refresh": "刷新助战",
                  "assist_close": "关闭助战", "activity_return": "返回活动页", "s5_auto": "自动战斗"}
        body = re.sub(r"[a-z0-9_]+", lambda m: labels.get(m[0], m[0]), body).replace("AUTO", "自动战斗")
        error = any(k in body for k in ("失败", "错误", "无法", "⚠", "异常", "停止点击",
                                        "超时", "体力不足", "未能", "打不开", "没有生效"))
        return body, "err" if error else None

    def _draw_progress(self):
        c = THEMES[self.theme]
        canvas = self.ring
        canvas.configure(background=c["bg"])
        canvas.delete("all")
        fraction = max(0.0, min(1.0, self._progress_done / self._progress_total)) if self._progress_total > 0 else 0
        shown = max(0.0, min(1.0, self._ring_shown))
        size = self.ring_size
        margin = size * .08
        state = str(self._progress_state)
        if state == "运行中":
            color = c["run"]
        elif state == FINISHED or "完成" in state:
            color = c["ok"]
        elif state == ABORTED or "停止" in state:
            color = c["err"]
        else:
            color = c["fg"]
        canvas.create_oval(margin, margin, size - margin, size - margin, outline=c["line"], width=margin)
        if shown:
            canvas.create_arc(margin, margin, size - margin, size - margin, start=90, extent=-359.99 * shown,
                              style="arc", outline=color, width=margin)
        canvas.create_text(size / 2, size / 2, text=f"{fraction:.0%}", fill=c["fg"], font=(self.font_family, 16, "bold"))

    # ---------- 界面回调 ----------
    def confirm_migrated_client(self, client_mode):
        self._client_confirmation_open = True
        try:
            if client_mode == "auto":
                messagebox.showinfo("确认客户端版本",
                                    "原配置使用模拟器。请在「客户端版本」中选 Steam 版或台服版，再开始任务。",
                                    parent=self.root)
                return False
            return messagebox.askyesno("确认客户端版本",
                                       f"原配置使用模拟器。确认用{CLIENT_MODE_LABELS[client_mode]}开始任务？",
                                       parent=self.root, default="no")
        finally:
            self._client_confirmation_open = False

    def on_resources(self):
        if self.resource_busy or self.selftesting or self._client_confirmation_open:
            return
        if self.restart_required:
            messagebox.showinfo("资源管理", "请重启控制台使资源生效。", parent=self.root)
            return
        if self.worker_thread and self.worker_thread.is_alive():
            messagebox.showinfo("资源管理", "请先结束任务。暂停期间也不能更新。", parent=self.root)
            return
        self.resource_busy = True
        try:
            win = tk.Toplevel(self.root)
            win.title("正式版资源管理")
            win.transient(self.root)
            win.resizable(False, False)
            body = ttk.Frame(win, padding=18)
            body.pack()
            selected = STORE.selected
            previous = selected.previous.split("_")[0] or "初始资源"
            ttk.Label(body, text=f"当前使用  {selected.label}").pack(anchor="w")
            ttk.Label(body, text="更换资源后请重启控制台，游戏无需重启。").pack(pady=(6, 16))

            def finish(version):
                self.restart_required = True
                self._log(f"已切换到 {version}，重启控制台后生效。")
                win.destroy()
                messagebox.showinfo("资源切换成功", f"已选择 {version}，请重启控制台。", parent=self.root)

            def change(rollback=False):
                try:
                    if rollback:
                        if not messagebox.askyesno("回退资源", f"确认切换到 {previous}？", parent=win):
                            return
                        version = STORE.rollback()
                    else:
                        name = filedialog.askopenfilename(parent=win, title="选择正式版资源包",
                                                          filetypes=[("资源包", "*.zip")])
                        if not name:
                            return
                        version = STORE.install(Path(name))
                except Exception as exc:
                    self._log(f"资源切换失败，保留原版本。{exc}")
                    messagebox.showerror("资源切换失败", str(exc), parent=win)
                    return
                finish(version)

            ttk.Button(body, text="导入本地资源包", command=change).pack(fill="x")
            ttk.Button(body, text=f"回退到 {previous}", command=lambda: change(True),
                       state="normal" if selected.current else "disabled").pack(fill="x", pady=(8, 0))
            ttk.Button(body, text="查看完整项目声明", command=lambda: update_ui.full_notice(win)).pack(fill="x", pady=(8, 0))
            update_ui.online_panel(self, win, body, finish)
            win.update_idletasks()
            x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_reqwidth()) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_reqheight()) // 2
            win.geometry(f"+{x}+{y}")
            win.grab_set()
            self.root.wait_window(win)
        finally:
            self.resource_busy = False

    def on_start(self):
        if self.app_updates.dialog is not None or self.app_updates.closed:
            return
        if self.resource_busy or self.restart_required:
            self._log("请先关闭资源管理，已切换资源时请重启控制台。")
            return
        try:
            STORE.unchanged()
        except ValueError as exc:
            self._log(str(exc))
            return
        if self._client_confirmation_open:
            return
        if self.worker_thread and self.worker_thread.is_alive():
            return
        mode = self.mode_var.get()
        if mode not in AVAILABLE_MODES or self.selftesting:
            self._log("当前模式无法启动，请重新选择。")
            return
        try:
            total = int(self.runs_var.get())
            if total <= 0:
                raise ValueError
        except ValueError:
            self._log("次数必须是正整数！")
            return
        if mode == STEAM_CUSTOM:
            activity = ACTIVITIES.get(self.activity_var.get())
            stage = self.stage_box.current() + 1
            try:
                verify_selection(activity, stage)
            except FarmStop as error:
                self._log(str(error))
                return
        client_mode = self.client_mode_value()
        migrated = needs_client_confirmation(read_config())
        if migrated and not self.confirm_migrated_client(client_mode):
            return
        save_config(total, mode, self.hotkeys, client_mode=client_mode, client_confirmed=migrated)
        self.log_q = queue.Queue()
        self._timing = Timing()
        self._announced_round = None
        self._mouse_wait = False
        self._shown_notice = False
        self._finished_handled = False
        try:
            custom = mode == STEAM_CUSTOM
            self.worker = SteamWorker(total, self._log, self._status, mode=mode,
                                      activity=activity if custom else None, stage=stage if custom else 1,
                                      client=read_config().get("client"), client_mode=client_mode,
                                      humanize=self.humanize_var.get())
            instruction = (f"客户端 · {activity.name} · {activity.target_name(stage)}，目标 {total} 次"
                           if custom else "从已选关卡编队或战斗中接手")
        except (RuntimeError, OSError) as error:
            self._log(f"启动失败：{error}")
            return
        self.worker.review_notice = self.review_notice
        self._apply_status({"state": "运行中", "done": 0, "total": total, "step": "正在启动"})
        self._set_buttons(running=True)
        if mode == STEAM_CUSTOM:
            self._log(instruction)
        else:
            self._log(f"模式「{mode}」，目标 {total} 次，{instruction}")
        self.worker_thread = threading.Thread(target=self.worker.loop, daemon=True)
        self.worker_thread.start()

    def on_pause(self):
        if self.worker:
            self.worker.request_pause_toggle()
            if self.worker.pause:
                self.btn_pause.config(text="继续")
            else:
                self.btn_pause.config(text="暂停")

    def on_hard(self):
        if self.worker:
            self.worker.hard_stop = True
            self._apply_status({"state": "正在停止", "step": "等待任务停止"})
            self._log("收到停止指令")

    # ---------- 快捷键 ----------
    def _hotkey_fired(self, action):
        """键盘钩子线程回调：不能直接碰 tk，丢队列给主线程"""
        self.ui_q.put(("hotkey", action))

    def _handle_hotkey(self, action):
        running = bool(self.worker_thread and self.worker_thread.is_alive())
        label = ACTION_LABEL.get(action, action)
        if action == "start":
            if running:
                self._log(f"快捷键「{label}」：已经在刷了，忽略")
            else:
                self._log(f"快捷键「{label}」触发")
                self.on_start()
        elif action == "pause":
            if not running:
                self._log(f"快捷键「{label}」：还没开始刷，忽略")
            else:
                self._log(f"快捷键「{label}」触发")
                self.on_pause()
        elif action == "hard" and running:
            self.on_hard()

    def _runs_now(self):
        """输入框里的次数（非法输入时退回默认值，只用于写配置）"""
        try:
            n = int(self.runs_var.get())
            return n if n > 0 else DEFAULT_RUNS
        except Exception:
            return DEFAULT_RUNS

    def _refresh_hotkey_ui(self):
        parts = [f"{ACTION_LABEL[a]}={pretty(self.hotkeys.get(a, ''))}" for a, _ in ACTIONS]
        self.hk_summary.set("　".join(parts))
        start = "自动登录选关" if self.mode_var.get() == STEAM_CUSTOM else "请先手动选关进入编队"
        choice = self.client_var.get()
        policy = "自动识别 Steam / 台服" if choice == "自动" else f"固定使用{choice}"
        self.tip_var.set(f"客户端 · {start}\n最小化运行，打开暂停。\n{policy}；未安装 biubiu 时直接启动。\n窗口支持 720P / 1080P。")

    def on_hotkeys(self):
        if self._capture_win is not None:
            try:
                if self._capture_win.winfo_exists():
                    self._capture_win.lift()
                    return
            except Exception:
                pass

        win = tk.Toplevel(self.root)
        win.configure(background=THEMES[self.theme]["bg"])
        self._capture_win = win
        win.title("快捷键设置")
        fit_panel(win, 520, 336)
        win.resizable(False, False)
        win.transient(self.root)

        ttk.Label(win, padding=(12, 10, 12, 4),
                  text="点「设置」，然后按下你想用的那个键（可以带 Ctrl/Alt/Shift）。\n"
                       "按 Esc 取消。设置立即生效，重开软件也会记住。",
                  style="Muted.TLabel").pack(fill="x")

        body = ttk.Frame(win, padding=(12, 4))
        body.pack(fill="both", expand=True)
        self._hk_vars = {}
        self._hk_btns = {}
        for i, (action, label) in enumerate(ACTIONS):
            ttk.Label(body, text=label, width=12).grid(row=i, column=0, sticky="w", pady=5)
            var = tk.StringVar(value=pretty(self.hotkeys.get(action, "")))
            self._hk_vars[action] = var
            ttk.Label(body, textvariable=var, width=18,
                      font=("Consolas", 10)).grid(row=i, column=1, sticky="w")
            btn = ttk.Button(body, text="设置", width=8,
                             command=lambda a=action: self._begin_capture(a))
            btn.grid(row=i, column=2, padx=6)
            self._hk_btns[action] = btn
            ttk.Button(body, text="清除", width=8,
                       command=lambda a=action: self._clear_hotkey(a)).grid(row=i, column=3)

        ttk.Label(win, padding=(12, 4, 12, 8), style="Muted.TLabel",
                  text="两个动作设成同一个键时会拒绝新的设置，原来能用的那个保持不变。"
                  ).pack(fill="x")

        def _close():
            if self._capture_action:      # 正在等按键，先取消，避免把热键留在注销状态
                self._cancel_capture()
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()
            self._capture_win = None

        ttk.Button(win, text="关闭", command=_close, width=10).pack(pady=(0, 10))
        self._place_over(win)
        win.protocol("WM_DELETE_WINDOW", _close)
        try:
            win.grab_set()
        except Exception:
            pass

    def _place_over(self, win):
        """弹窗放在主窗口附近：水平居中、略偏上；超出屏幕时贴边。"""
        win.update_idletasks()
        self.root.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        mx, my = self.root.winfo_rootx(), self.root.winfo_rooty()
        mw, mh = self.root.winfo_width(), self.root.winfo_height()
        x = mx + (mw - w) // 2
        y = my + (mh - h) // 3
        x = max(0, min(x, win.winfo_screenwidth() - w))
        y = max(0, min(y, win.winfo_screenheight() - h))
        win.geometry(f"+{x}+{y}")

    def _begin_capture(self, action):
        if self._capture_action:
            self._log("已经在等一个按键，先把那个按完（或按 Esc 取消）")
            return
        self._capture_action = action
        # 临时注销全局热键：否则用户按已绑定的键时，会先把急停触发一遍
        self.hotkey_mgr.unregister_all()
        btn = self._hk_btns.get(action)
        if btn:
            btn.config(text="请按键…", state="disabled")
        self._log(f"请按下「{ACTION_LABEL[action]}」要用的键（按 Esc 取消）")
        threading.Thread(target=self._capture_worker, args=(action,), daemon=True).start()

    def _capture_worker(self, action):
        try:
            combo = keyboard.read_hotkey(suppress=False)
        except Exception as e:
            self.ui_q.put(("hk_got", action, "", f"读取按键失败：{e}"))
            return
        self.ui_q.put(("hk_got", action, combo, ""))

    def _cancel_capture(self):
        self._capture_action = None
        self.hotkey_mgr.apply(self.hotkeys)

    def _apply_captured(self, action, combo, err):
        self._capture_action = None
        btn = self._hk_btns.get(action)
        if btn:
            btn.config(text="设置", state="normal")
        if err:
            self._log(err)
            self.hotkey_mgr.apply(self.hotkeys)
            return
        if normalize(combo) == "esc":
            self._log("已取消设置（按了 Esc）")
            self.hotkey_mgr.apply(self.hotkeys)
            return
        ok, msg = self.hotkey_mgr.try_set(action, combo)
        if ok:
            self.hotkeys[action] = normalize(combo)
            save_config(self._runs_now(), self.mode_var.get(), self.hotkeys)
            self._log(msg)
        else:
            self._log("设置没有生效：" + msg.replace("\n", " "))
            try:
                from tkinter import messagebox
                messagebox.showwarning("快捷键冲突", msg,
                                       parent=self._capture_win or self.root)
            except Exception:
                pass
        self.hotkey_mgr.apply(self.hotkeys)
        self._refresh_hotkey_ui()
        for a, v in getattr(self, "_hk_vars", {}).items():
            v.set(pretty(self.hotkeys.get(a, "")))

    def _clear_hotkey(self, action):
        msg = self.hotkey_mgr.clear(action)
        self.hotkeys[action] = ""
        save_config(self._runs_now(), self.mode_var.get(), self.hotkeys)
        self._log(msg)
        self._refresh_hotkey_ui()
        var = getattr(self, "_hk_vars", {}).get(action)
        if var:
            var.set(pretty(""))

    def client_mode_value(self):
        label = self.client_var.get()
        for name, value in CLIENT_CHOICES:
            if name == label:
                return value
        return "auto"

    def save_humanize(self):
        if not self.selftesting:
            if not save_config(self._runs_now(), self.mode_var.get(), self.hotkeys,
                               humanize=self.humanize_var.get()):
                self._log("无法保存拟人化操作设置。")

    def on_client_change(self, _event=None):
        self._refresh_hotkey_ui()
        if self.selftesting:
            return
        mode = self.client_mode_value()
        save_config(self._runs_now(), self.mode_var.get(), self.hotkeys, client_mode=mode)
        self._log(f"客户端版本已选择：{self.client_var.get()}")

    def on_mode_change(self, _event=None):
        self.refresh_target_controls()
        mode = self.mode_var.get()
        if mode == STEAM_CUSTOM:
            self._refresh_hotkey_ui()
            self._log("请选择活动、关卡和刷本次数。" if ACTIVITIES else "暂无开放活动，可切换到常规模式。")
            return
        self._refresh_hotkey_ui()
        self._log(f"已切换模式「{mode}」。")

    def choose_activity(self, _event=None):
        activity = ACTIVITIES.get(self.activity_var.get())
        if activity is None:
            self.stage_box["values"] = ()
            self.stage_box.set("")
            self.difficulty_label.pack_forget()
            return
        self.difficulty_label.configure(text=activity.difficulty)
        if activity.difficulty:
            self.difficulty_label.pack(anchor="w", pady=(0, 4))
        else:
            self.difficulty_label.pack_forget()
        self.stage_box["values"] = tuple(f"{index}. {name}" for index, name in enumerate(activity.stages, 1))
        self.stage_box.set("")

    def refresh_target_controls(self):
        if self.mode_var.get() == STEAM_CUSTOM:
            self.target_row.pack(fill="x", before=self.runs_frame)
        else:
            self.target_row.pack_forget()
        self._set_buttons(bool(self.worker_thread and self.worker_thread.is_alive()))

    def on_open_dir(self):
        try:
            import os
            os.startfile(str(ROOT))
        except Exception as e:
            self._log(f"打不开文件夹：{e}")

    def on_close(self):
        self.app_updates.close()
        if self.worker and self.worker_thread.is_alive():
            self.worker.hard_stop = True
            if isinstance(self.worker, SteamWorker):
                # 先让工作线程在 finally 中释放控制器并还原窗口。
                self.status_var.set("正在停止客户端操作并恢复窗口…")
                self.root.after(150, self.on_close)
                return
            try:
                self.worker_thread.join(timeout=3)
            except Exception:
                pass
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        try:
            self.hotkey_mgr.shutdown()
        except Exception:
            pass
        self.root.destroy()

    # ---------- 辅助 ----------
    def _set_buttons(self, running):
        empty = not ACTIVITIES and self.mode_var.get() == STEAM_CUSTOM
        self.btn_start.config(state="disabled" if running or empty else "normal")
        self.btn_pause.config(state="normal" if running else "disabled", text="暂停")
        self.btn_hard.config(state="normal" if running else "disabled")
        # 运行中不允许改模式（流程已按当前模式跑）
        self.mode_box.config(state="disabled" if running else "readonly")
        self.client_box.config(state="disabled" if running else "readonly")
        self.humanize_box.config(state="disabled" if running else "normal")
        self.runs_entry.config(state="disabled" if running else "normal")
        for field in (self.activity_box, self.stage_box):
            field.config(state="disabled" if running or empty else "readonly")

    def _log(self, line, *, visible=True):
        if visible:
            self.log_q.put(line)
        if self.selftesting:
            return
        try:  # 同步落盘，崩溃也有据可查
            with open(ROOT / "run_log.txt", "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def review_notice(self, view, path):
        """工作线程等待用户核对，Tk 窗口仅由主线程创建。"""
        worker = self.worker
        answer = queue.Queue()
        self.ui_q.put(("notice", worker, view, path, answer))
        while not worker.hard_stop:
            try:
                return answer.get(timeout=.25)
            except queue.Empty:
                pass
        return False

    def _show_notice(self, worker, view, path, answer):
        import cv2
        if worker is not self.worker or worker.hard_stop:
            answer.put(False)
            return
        win = tk.Toplevel(self.root)
        win.configure(background=THEMES[self.theme]["bg"])
        win.title("请核对战前提示")
        win.attributes("-topmost", True)
        ttk.Label(win, text="请核对是否为普通战前提示。涉及购买、补体力或复活时请选择停止。").pack(pady=8)
        preview = cv2.resize(view[180:925, 250:1670], (710, 373), interpolation=cv2.INTER_AREA)
        win.image = tk.PhotoImage(data=cv2.imencode(".png", preview)[1].tobytes())
        ttk.Label(win, image=win.image).pack()
        ttk.Label(win, text=f"原图保存在 debug 文件夹：{path.name}").pack(pady=5)
        controls = ttk.Frame(win)
        controls.pack(pady=10)

        def finish(allow):
            win.destroy()
            answer.put(allow)

        def check_stop():
            if worker.hard_stop or worker is not self.worker:
                finish(False)
            else:
                win.after(300, check_stop)

        ttk.Button(controls, text="停止，不确认", command=lambda: finish(False)).pack(side="left", padx=10)
        ttk.Button(controls, text="普通提示，本次挂机允许同样提示", command=lambda: finish(True)).pack(side="left")
        win.protocol("WM_DELETE_WINDOW", lambda: finish(False))
        win.bell()
        check_stop()

    def _status(self, kw):
        # worker 线程里的状态回调，转成事件丢给主线程
        self.log_q.put(("__status__", kw))

    def _sync_window_prompt(self):
        device = getattr(self.worker, "device", None)
        waiting = (isinstance(self.worker, SteamWorker) and not self.worker.hard_stop
                   and getattr(device, "fullscreen_waiting", False))
        if not waiting:
            popup = getattr(self, "_window_prompt", None)
            if popup is not None and popup.winfo_exists():
                popup.destroy()
            self._window_prompt = None
            return
        if getattr(self, "_window_prompt", None) is not None:
            return
        popup = self._window_prompt = tk.Toplevel(self.root)
        popup.configure(background=THEMES[getattr(self, "theme", "light")]["bg"])
        popup.title("请切换到窗口模式")
        popup.resizable(False, False)
        popup.attributes("-topmost", True)
        ttk.Label(popup, text="检测到《忘却前夜》正在全屏运行。\n\n"
                  "请打开游戏设置，将显示模式改为「窗口」，再最小化游戏。\n"
                  "推荐 1280×720 或 1920×1080。5 分钟内切换后会自动继续。",
                  padding=18).pack()
        ttk.Button(popup, text="知道了", command=popup.withdraw).pack(pady=(0, 14))
        popup.protocol("WM_DELETE_WINDOW", popup.withdraw)

    def _poll_log(self):
        self._sync_window_prompt()
        self._remember_client()
        try:
            while True:
                item = self.log_q.get_nowait()
                if isinstance(item, tuple) and item[0] == "__status__":
                    self._apply_status(item[1])
                else:
                    match = re.match(r"^\[?(\d{2}:\d{2}:\d{2})\]? *", item)
                    display = self._display_log(item[match.end():] if match else item)
                    if display is None:
                        continue
                    body, tag = display
                    self.log_box.config(state="normal")
                    if match:
                        self.log_box.insert("end", match.group(1) + "  ", "time")
                    self.log_box.insert("end", body + "\n", tag or ())
                    self._log_lines_since_trim += body.count("\n") + 1
                    if self._log_lines_since_trim >= 100:
                        lines = int(self.log_box.index("end-1c").split(".")[0])
                        if lines > 5000:
                            self.log_box.delete("1.0", f"{lines - 5000}.0")
                        self._log_lines_since_trim = 0
                    self.log_box.see("end")
                    self.log_box.config(state="disabled")
        except queue.Empty:
            pass
        # 快捷键线程回调
        try:
            while True:
                item = self.ui_q.get_nowait()
                kind = item[0]
                if kind == "hotkey":
                    self._handle_hotkey(item[1])
                elif kind == "notice":
                    self._show_notice(*item[1:])
                elif kind == "hk_got":
                    self._apply_captured(item[1], item[2], item[3])
        except queue.Empty:
            pass
        # 进度环缓动 + 状态点呼吸（借用 200ms 轮询，不额外开定时器）
        target = max(0.0, min(1.0, self._progress_done / self._progress_total)) if self._progress_total > 0 else 0.0
        if abs(target - self._ring_shown) > .002:
            self._ring_shown += (target - self._ring_shown) * .3
            if abs(target - self._ring_shown) < .002:
                self._ring_shown = target
            self._draw_progress()
        self._tick_pulse()
        # 线程结束后恢复按钮
        if self.worker_thread and not self.worker_thread.is_alive() and self.worker and not self._finished_handled:
            self._finished_handled = True
            self._set_buttons(running=False)
            if self.worker.state in (FINISHED, ABORTED):
                notice = getattr(self.worker, "notice", "")
                self._apply_status({"state": self.worker.state, "done": self.worker.done,
                                    "total": getattr(self.worker, "total_runs", self._progress_total),
                                    "step": notice or ("任务已完成" if self.worker.state == FINISHED else "任务已停止")})
                if notice and not self._shown_notice:
                    self._shown_notice = True
                    self.root.bell()
                    from tkinter import messagebox
                    messagebox.showwarning("刷本已停止", notice, parent=self.root)
        self._update_timing()
        self.app_updates.poll()
        self.root.after(200, self._poll_log)

    def _remember_client(self):
        client = getattr(self.worker, "client", None)
        if not client or client == getattr(self, "_saved_client", None):
            return
        if read_config().get("client") != client:
            save_config(self._runs_now(), self.mode_var.get(), self.hotkeys, client=client)
        self._saved_client = client

    def _update_timing(self):
        values = self._timing.labels(self._progress_total - self._progress_done,
                                     self._progress_state == ABORTED)
        for var, text in zip(self.time_vars, values):
            if var.get() != text:
                var.set(text)

    def _apply_status(self, kw):
        if kw.get("state") is not None:
            self._progress_state = kw["state"]
        if kw.get("done") is not None:
            self._progress_done = kw["done"]
        if kw.get("total") is not None:
            self._progress_total = kw["total"]
        if kw.get("step") is not None:
            self._progress_step = kw["step"]
        if "timing" in kw:
            self._timing = kw["timing"]
        self.finish_title.configure(text="完成时间" if self._timing.completed else "预计完成")
        self.status_var.set(self._progress_state)
        self.step_var.set(self._progress_step)
        self.count_var.set(f"{self._progress_done} / {self._progress_total} 次")
        self.status_label.configure(foreground=self._status_color())
        self._draw_progress()


def selftest():
    """打包后自检：验证模板、依赖、界面都能正常加载（--selftest）"""
    from farm_core import FROZEN
    from recognition.screen import MODE_TEMPLATES
    ok = True
    print(f"frozen={FROZEN}  运行目录={ROOT}  战斗模板={MODE_TEMPLATES}")
    try:
        import cv2
        import numpy as np
        print(f"opencv={cv2.__version__}  numpy={np.__version__}")
    except Exception as e:
        ok = False
        print(f"[依赖失败] {e}")
    try:
        root = tk.Tk()
        root.withdraw()
        app = App(root, selftesting=True)
        version_key(APP_VERSION)
        if app.version_label.cget("text") != f" (v{APP_VERSION})":
            raise RuntimeError("程序版本显示异常")
        print(f"程序版本 {APP_VERSION}")
        from steam_farm import SteamStartup, maa_backend
        from steam_biubiu import Booster
        if PACK_ERRORS:
            raise RuntimeError(f"活动配置错误 {PACK_ERRORS}")
        # 导航模板平时按需加载，自检时提前检查内置活动的所有关卡。
        from farm_core import FarmWorker
        for activity in CATALOG.by_id.values():
            if activity.name in PACKS:
                continue
            prefix = "startup_" + activity.template_prefix
            names = ["event_icon", "event_entry", "event_title", "map_title", "map_body"]
            for index in range(1, len(activity.stages) + 1):
                names.append(activity.card_template(index))
                names.append(f"detail_header_{index}")
                if activity.difficulty:
                    names.extend((f"madness_option_{index}", f"madness_title_{index}"))
                else:
                    names.append(f"detail_title_{index}")
            for name in names:
                FarmWorker._imread(MODE_TEMPLATES / f"{prefix}{name}.png")
        Booster(None, None)
        controller, capture, message = maa_backend()
        probe = controller(None, capture, message, message)
        for mode in AVAILABLE_MODES:
            app.mode_var.set(mode)
            app.on_mode_change()
            custom = mode == STEAM_CUSTOM
            for activity in CATALOG.by_id.values() if custom else (None,):
                if activity and activity.name in ACTIVITIES:
                    app.activity_var.set(activity.name)
                    app.choose_activity()
                    if len(app.stage_box["values"]) != len(activity.stages):
                        raise RuntimeError(f"{activity.name} 关卡列表异常")
                for client in (CLIENT_STEAM, CLIENT_TW):
                    worker = SteamWorker(1, print, lambda _: None, mode=mode, activity=activity,
                                         stage=1, client_mode=client)
                    startup = SteamStartup(worker)
                    if startup.pages and "--check-jiemo" in sys.argv and activity.template_prefix == "jiemo_":
                        check_jiemo(startup, worker)
            print(f"{mode} 加载正常")
        if "--check-jiemo" in sys.argv and "星海终焉·劫末战线" not in PACKS:
            raise RuntimeError("缺少劫末战线活动配置")
        print("客户端控制器及模板 OK")
        print("界面构建 OK")
        root.destroy()
        print("界面正常关闭")
    except Exception as e:
        ok = False
        print(f"[界面失败] {e}")
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def check_jiemo(startup, worker):
    """显式请求打包验收时，仅回放本地截图，无设备连接。"""
    from farm_core import FarmWorker
    def frame(name):
        return worker.normalize_frame(FarmWorker._imread(ROOT / "verify_jiemo" / name))

    startup.set_target_stage(2)
    event = startup.event_action(frame("start.png"))
    cards = frame("map.png")
    if not event or event[0] != "entry" or not startup.stage_list(cards):
        raise RuntimeError("劫末战线入口或列表核对失败")
    for index in (1, 3, 2):
        if not startup.stage_card(cards, index):
            raise RuntimeError(f"劫末战线第 {index} 关卡片核对失败")
    if startup.stage_details(frame("detail1.png")) or not startup.stage_details(frame("detail2.png")):
        raise RuntimeError("劫末战线详情核对失败")


def main():
    if admin_launch.SETUP_FLAG in sys.argv:
        sys.exit(admin_launch.install_from_cli())
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    admin_notes = []
    admin = admin_launch.ensure_admin(admin_notes.append)
    if admin is None:
        # 已转交计划任务拉起的管理员实例，当前普通权限进程退出。
        return
    root = tk.Tk()
    try:
        root.iconbitmap(default=sys.executable if getattr(sys, "frozen", False) else str(ROOT / "app_icon.ico"))
    except tk.TclError:
        pass
    try:
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
    except Exception:
        pass
    if not update_ui.consent(root):
        root.destroy()
        return
    app = App(root)
    update_ui.startup(app)
    app._log(f"当前资源 {STORE.selected.label}")
    if STORE.selected.warning:
        app._log(STORE.selected.warning)
        messagebox.showwarning("已回退资源", STORE.selected.warning, parent=root)
    if not admin:
        reason = f"（原因：{'；'.join(admin_notes)}）" if admin_notes else ""
        app._log("⚠ 未以管理员身份运行：台服客户端无法启动，游戏点击也可能被系统丢弃。"
                 f"{reason}请关闭后重新启动，在提示里点「是」完成一次管理员确认即可。")
    app.app_updates.startup()
    root.mainloop()


if __name__ == "__main__":
    main()
