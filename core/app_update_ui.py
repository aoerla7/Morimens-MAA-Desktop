"""在 Tk 主线程合并检查结果，并等现有对话框和任务结束。"""
from ctypes import windll, wintypes
from queue import Empty, SimpleQueue
import threading
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText
import webbrowser

from core import app_update
from core.app_version import APP_VERSION, version_key


def _window_enabled(root):
    # Windows 原生消息框会禁用父窗口，但不一定有 Tk grab。
    enabled = windll.user32.IsWindowEnabled
    enabled.argtypes = (wintypes.HWND,)
    enabled.restype = wintypes.BOOL
    return enabled(int(root.wm_frame(), 0))


class UpdateReminder:
    def __init__(self, app, palette):
        self.app = app
        self.palette = palette
        self.results = SimpleQueue()
        self.started = False
        self.checking = False
        self.manual = False
        self.closed = False
        self.pending = None
        self.dialog = None

    def startup(self):
        if not self.started:
            self.started = True
            self._check()

    def check_manually(self):
        if self.closed or self.dialog is not None:
            return
        self.manual = True
        if self.pending:
            self.app._log("已发现程序新版本，空闲后会显示更新说明。")
            self.poll()
        elif not self.checking:
            self._check()

    def _check(self):
        if self.closed or self.checking or self.pending or self.dialog is not None:
            return
        self.checking = True
        self.app.update_button.configure(state="disabled")

        def run():
            try:
                update = app_update.latest()
            except Exception as exc:
                self.results.put((None, exc))
            else:
                self.results.put((update, None))

        threading.Thread(target=run, daemon=True).start()

    def _accept(self, update, error):
        self.checking = False
        manual, self.manual = self.manual, False
        self.app.update_button.configure(state="normal")
        if error:
            if manual:
                self.app._log("检查程序更新失败，请检查网络连接或稍后重试。")
            self.app._log(f"程序版本检查失败（{type(error).__name__}）。", visible=False)
        elif version_key(update.version) > version_key(APP_VERSION):
            self.pending = update
            if manual and not self._ready():
                self.app._log("已发现程序新版本，空闲后会显示更新说明。")
        elif manual:
            self.app._log(f"当前已是最新版本（v{APP_VERSION}）。")

    def _ready(self):
        app = self.app
        root = app.root
        return (not (app.worker_thread and app.worker_thread.is_alive())
                and not app.resource_busy and not app.choosing_mumu
                and self.dialog is None and root.state() in ("normal", "zoomed")
                and root.grab_current() is None and _window_enabled(root))

    def poll(self):
        if self.closed:
            return
        try:
            result = self.results.get_nowait()
        except Empty:
            pass
        else:
            self._accept(*result)
        if self.pending and self._ready():
            update, self.pending = self.pending, None
            self.manual = False
            self._show(update)

    def close(self):
        self.closed = True

    def _show(self, update):
        root = self.app.root
        c = self.palette[self.app.theme]
        win = self.dialog = tk.Toplevel(root, background=c["bg"])
        win.title("发现新版本")
        win.transient(root)
        body = ttk.Frame(win, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="发现新版本", style="Title.TLabel").pack(anchor="w")
        ttk.Label(body, text=f"当前版本  {APP_VERSION}\n最新版本  {update.version}",
                  justify="left").pack(anchor="w", pady=(8, 12))
        if update.notes:
            ttk.Label(body, text="本次更新", style="Section.TLabel").pack(anchor="w", pady=(0, 5))
            notes = ScrolledText(body, width=43, height=8, wrap="char", relief="flat",
                                 background=c["panel"], foreground=c["fg"],
                                 font=(self.app.font_family, 9), padx=10, pady=8)
            notes.insert("1.0", "\n".join(f"· {note}" for note in update.notes))
            notes.configure(state="disabled")
            notes.pack(fill="both", expand=True)

        def dismiss(_event=None):
            win.destroy()
            self.dialog = None

        def download():
            dismiss()
            try:
                if not webbrowser.open(app_update.RELEASE_PAGE):
                    raise OSError("浏览器未接受请求")
            except Exception as exc:
                self.app._log(f"无法打开程序发布页面（{type(exc).__name__}）。")

        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="前往下载", style="Accent.TButton", command=download).pack(side="right")
        later = ttk.Button(buttons, text="稍后", command=dismiss)
        later.pack(side="right", padx=(0, 8))
        win.protocol("WM_DELETE_WINDOW", dismiss)
        win.bind("<Escape>", dismiss)
        win.grab_set()
        later.focus_set()
