# -*- coding: utf-8 -*-
"""后台刷本共用的模板匹配、任务状态和暂停控制。"""
import ctypes
import re
import sys
import time
from core.timing import RoundTimer
import traceback
from datetime import datetime
from pathlib import Path

# 保留进程的物理像素坐标设置，避免双屏显示缩放导致错位。
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    ctypes.windll.user32.SetProcessDPIAware()

from recognition.matching import CONFIDENCE, _imread, _resize, _find_at_scale
from recognition.auto import auto_state

FROZEN = getattr(sys, "frozen", False)


def _writable_root():
    """可写目录：打包后是 exe 所在文件夹，源码运行时是脚本文件夹"""
    if FROZEN:
        return Path(sys.executable).parent
    return Path(__file__).parent


ROOT = _writable_root()
DBG = ROOT / "debug"
try:
    DBG.mkdir(exist_ok=True)
except Exception:
    pass

BATTLE_TIMEOUT = 1080  # 点完 AUTO 后等「完成调查」，18 分钟（覆盖 15 分钟战斗 + 结算动画）
AUTO_TIMEOUT = 240     # 点完调查后等 AUTO 出现，含加载和开场动画，4 分钟
STEP_TIMEOUT = 120     # 其他步骤等按钮出现，2 分钟
VERIFY_TIMEOUT = 60    # 点击后验证「画面是否推进」的窗口，1 分钟

# 界面状态码
IDLE, RUNNING, PAUSED, FINISHED, ABORTED = "待机", "运行中", "已暂停", "完成", "已停止"

# 现场截图只留最近这些，更早的或超过天数的在每次启动时清理。
# 只匹配本程序自己命名的时间戳截图，配置、进度和其他文件一律不动。
SHOT_KEEP = 50
SHOT_DAYS = 7
SHOT_NAME = re.compile(r"_\d{8}_\d{6}_\d{6}\.png$")


def prune_screenshots(folder=None, *, keep=SHOT_KEEP, days=SHOT_DAYS):
    """清理 debug 下过期的现场截图，返回 (删除张数, 释放字节)。"""
    folder = DBG if folder is None else Path(folder)
    if not folder.is_dir():
        return 0, 0
    shots = []
    for path in folder.iterdir():
        if path.is_file() and SHOT_NAME.search(path.name):
            try:
                info = path.stat()
            except OSError:
                continue
            shots.append((info.st_mtime, info.st_size, path))
    shots.sort(reverse=True)   # 新的在前，保留最近 keep 张
    cutoff = time.time() - days * 86400
    removed = freed = 0
    for index, (mtime, size, path) in enumerate(shots):
        if index < keep and mtime >= cutoff:
            continue
        try:
            path.unlink()
        except OSError:
            continue
        removed += 1
        freed += size
    return removed, freed


class FarmWorker:
    """后台任务共用状态。设备操作和执行循环由子类负责。"""

    def __init__(self, total_runs, log_cb, status_cb, *, steps, template_dir):
        self.timer = RoundTimer()
        self.total_runs = total_runs
        self.steps = steps
        self.log_cb = log_cb
        self.status_cb = status_cb
        self.hard_stop = False   # 紧急停：立即停
        self.pause = False       # 暂停：当前步结束后挂起
        self.done = 0
        self.state = RUNNING
        self.step_label = "-"
        self.scale = 1.0
        self._base = {name: self._imread(template_dir / f"{name}.png") for name, _, _ in self.steps}
        self._cache = {}
        self._label_of = {name: label for name, label, _ in self.steps}

    # ---------- 基础 ----------
    @staticmethod
    def _imread(path):
        img = _imread(path)
        if img is None:
            raise RuntimeError(f"模板读取失败：{path}")
        return img

    def log(self, msg):
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
        self.log_cb(line)
        # 注意：不在这里写 run_log.txt —— 界面的 _log 回调已经落盘，
        # 两边都写会导致每行日志重复两遍（2026-12-07 实测确认）

    def set_status(self, **kw):
        self.status_cb(kw)

    def _tpl(self, name, scale):
        key = (name, round(scale, 4))
        t = self._cache.get(key)
        if t is None:
            base = self._base[name]
            t = base if abs(scale - 1.0) < 1e-6 else _resize(base, scale)
            self._cache[key] = t
        return t

    @staticmethod
    def is_bright(screen, rect, template):
        x, y, w, h = rect
        return screen[y:y + h, x:x + w].mean() >= template.mean() * 0.88

    auto_state = staticmethod(auto_state)

    def request_pause_toggle(self):
        self.pause = not self.pause

    def wait_if_paused(self):
        """在安全点挂起；返回 False 表示挂起期间被要求停止"""
        if self.pause:
            self.state = PAUSED
            self.set_status(state=PAUSED, timing=self.timer.pause("manual", True))
            while self.pause and not self.hard_stop:
                time.sleep(0.3)
            if self.hard_stop:
                return False
            self.state = RUNNING
            self.set_status(state=RUNNING, timing=self.timer.pause("manual", False))
        return True

    def handle_error(self, error):
        self.log("发生异常，脚本已停止：")
        self.log(traceback.format_exc(limit=3))
