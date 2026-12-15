"""正式版使用须知和公开资源检查。网络线程不操作界面或安装目录。"""
import hashlib
import json
from pathlib import Path
import queue
from tempfile import TemporaryDirectory
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from tkinter.scrolledtext import ScrolledText
from uuid import uuid4

from core import online
from core.resource_store import BUILTIN_VERSION
from paths import ROOT, SOURCE, STORE

NOTICE = SOURCE / "DISCLAIMER.md"
PREFS = ROOT / "stable_preferences.json"
SCREEN_NOTE = "3840×2160 等分辨率的屏幕适配可能没有做好。"


def preferences():
    try:
        data = json.loads(PREFS.read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError, RecursionError):
        return {}


def save(**values):
    tmp = PREFS.with_name(uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(preferences() | values), "utf-8")
        tmp.replace(PREFS)
    finally:
        tmp.unlink(missing_ok=True)


def full_notice(parent):
    win = tk.Toplevel(parent)
    win.title("项目声明与使用须知")
    win.transient(parent)
    text = ScrolledText(win, width=68, height=22, wrap="char", padx=14, pady=12,
                        font=("Microsoft YaHei UI", 10))
    text.pack(fill="both", expand=True)
    text.insert("1.0", NOTICE.read_text("utf-8"))
    text.configure(state="disabled")
    ttk.Button(win, text="关闭", command=win.destroy).pack(pady=8)
    previous = parent.grab_current()
    win.grab_set()
    parent.wait_window(win)
    if previous and previous.winfo_exists():
        previous.grab_set()


def consent(root):
    fingerprint = hashlib.sha256(NOTICE.read_bytes()).hexdigest()
    if preferences().get("notice") == fingerprint:
        return True
    root.withdraw()
    win = tk.Toplevel(root)
    win.title("忘却前夜maa小助手 · 使用前须知")
    box = ttk.Frame(win, padding=20)
    box.pack(fill="both", expand=True)
    ttk.Label(box, text="使用前须知", font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w")
    for line in ("本工具由玩家独立开发，免费使用，正式版源码采用 MIT 许可，与游戏官方无隶属或授权关系。",
                 "程序会以管理员权限捕获画面、监听快捷键并模拟输入。使用自动化工具可能导致账号处罚、操作失误或意外消耗游戏资源。请先观察完整任务。",
                 "目前存在的问题　" + SCREEN_NOTE,
                 "日志和异常截图保存在本机。确认后默认向 GitHub 查询资源版本，仅在你选择更新时下载。"):
        ttk.Label(box, text=line, wraplength=440, justify="left").pack(anchor="w", pady=(10, 0))
    ttk.Button(box, text="查看完整项目声明", command=lambda: full_notice(win)).pack(anchor="w", pady=10)
    auto = tk.BooleanVar(win, value=preferences().get("auto", True))
    agree = tk.BooleanVar(win, value=False)
    ttk.Checkbutton(box, text="启动时检查资源更新", variable=auto).pack(anchor="w")
    accepted = False

    def confirm():
        nonlocal accepted
        if not agree.get():
            return
        try:
            save(notice=fingerprint, auto=auto.get())
        except OSError:
            messagebox.showwarning("无法保存设置", "本次确认有效，下次启动会再次提示。", parent=win)
        accepted = True
        root.auto_update = auto.get()
        win.destroy()

    ttk.Checkbutton(box, text="我已阅读并理解使用须知", variable=agree,
                    command=lambda: enter.configure(state="normal" if agree.get() else "disabled")).pack(anchor="w", pady=8)
    enter = ttk.Button(box, text="同意并继续", command=confirm, state="disabled")
    enter.pack(side="right")
    ttk.Button(box, text="退出程序", command=win.destroy).pack(side="right", padx=10)
    win.protocol("WM_DELETE_WINDOW", win.destroy)
    win.grab_set()
    root.wait_window(win)
    if accepted:
        root.deiconify()
    return accepted


def background(job, callback, widget):
    """只从 Tk 主线程轮询，关闭窗口时不回调已销毁的控件。"""
    result = queue.Queue()

    def run():
        try:
            result.put((job(), None))
        except Exception as exc:
            result.put((None, exc))

    def poll():
        try:
            value, error = result.get_nowait()
        except queue.Empty:
            widget.after(120, poll)
        else:
            callback(value, error)

    threading.Thread(target=run, daemon=True).start()
    widget.after(120, poll)


def newer(update):
    local = STORE.selected.label if STORE.selected.current else BUILTIN_VERSION
    return update.version > max(local, BUILTIN_VERSION)


def startup(app):
    if not getattr(app.root, "auto_update", preferences().get("auto", True)):
        return

    def report(update, error):
        if app.restart_required:
            return
        if error:
            app._log("未能检查更新，继续使用本地资源。可在资源管理中重试。")
        elif newer(update):
            app.available_update = update
            app.resource_button.configure(text="资源 ↑")
            app._log(f"发现资源 {update.version}，请在任务结束后打开「资源」更新。")
        else:
            app._log("已是最新资源。")

    background(online.latest, report, app.root)


def online_panel(app, win, body, finish):
    section = ttk.LabelFrame(body, text="在线更新", padding=10)
    section.pack(fill="x", pady=(0, 12))
    status = tk.StringVar(win, value="点击检查更新获取最新版本。")
    ttk.Label(section, textvariable=status, wraplength=350).pack(anchor="w", pady=(0, 8))
    auto = tk.BooleanVar(win, value=preferences().get("auto", True))
    current = None
    busy = False

    def toggle():
        try:
            save(auto=auto.get())
        except OSError:
            auto.set(not auto.get())
            status.set("无法保存，请检查目录写入权限。")

    def lock(value):
        nonlocal busy
        busy = value
        for button in body.winfo_children():
            if isinstance(button, ttk.Button):
                button.configure(state="disabled" if value else button.original_state)
        check_button.configure(state="disabled" if value else "normal")
        install.configure(state="disabled" if value or not current else "normal")

    def show(update, error):
        nonlocal current
        current = update if update and newer(update) else None
        if error:
            status.set("无法获取有效版本信息。请稍后重试或导入本地 ZIP。")
            app._log(f"在线检查失败，保留当前资源（{type(error).__name__}）。")
        elif current:
            status.set(f"{update.version}   ·   {update.size / 1e6:.2f} MB\n{update.notes}")
        else:
            status.set("当前资源已是最新版本。")
        lock(False)

    def check():
        lock(True)
        status.set("正在检查更新…")
        background(online.latest, show, win)

    def download():
        if not current or busy:
            return
        lock(True)
        try:
            temp = TemporaryDirectory()
        except OSError:
            status.set("临时目录不可用，请检查磁盘空间和权限。")
            lock(False)
            return
        progress = queue.SimpleQueue()
        status.set("正在连接下载服务…")

        def tick():
            if not busy:
                return
            while not progress.empty():
                status.set(f"正在下载资源  {progress.get()}%")
            win.after(150, tick)

        def done(path, error):
            try:
                if error:
                    raise error
                if app.worker_thread and app.worker_thread.is_alive():
                    raise ValueError("请先结束任务")
                version = STORE.install(path, expected_version=current.version)
            except Exception as exc:
                status.set("更新失败，已保留原资源。可重试或导入本地 ZIP。")
                app._log(f"在线更新失败（{type(exc).__name__}），未切换资源。")
                lock(False)
            else:
                finish(version)
            finally:
                temp.cleanup()

        background(lambda: current.download(temp.name, progress.put), done, win)
        tick()

    ttk.Checkbutton(section, variable=auto, text="启动时检查资源更新", command=toggle).pack(anchor="w", pady=(0, 6))
    check_button = ttk.Button(section, text="检查更新", command=check)
    check_button.pack(side="left")
    install = ttk.Button(section, text="下载并安装", command=download, state="disabled")
    install.pack(side="right")
    win.protocol("WM_DELETE_WINDOW", lambda: None if busy else win.destroy())
    for button in body.winfo_children():
        if isinstance(button, ttk.Button):
            button.original_state = button.cget("state")
    section.pack_configure(before=next(b for b in body.winfo_children() if isinstance(b, ttk.Button)))
    if getattr(app, "available_update", None):
        show(app.available_update, None)
