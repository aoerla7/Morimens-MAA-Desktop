"""PC biubiu 仅负责加速。路径和区服只读，游戏由 steam_farm 启动。"""
import configparser
import ctypes
from ctypes import wintypes as wt
import os
from pathlib import Path
from paths import STEAM_TEMPLATES as TEMPLATES
import subprocess
import time
import winreg

import cv2
import numpy as np
import psutil

from farm_core import FarmWorker
from core.errors import MuMuStop

user = ctypes.windll.user32
INSTALL_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\biubiu"
SHELL = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"


def _candidates():
    for proc in psutil.process_iter(["name"]):
        if (proc.info["name"] or "").lower() == "biubiu.exe":
            try:
                yield Path(proc.exe())
            except psutil.Error:
                continue
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, INSTALL_KEY, 0, winreg.KEY_READ | view) as key:
                    icon = winreg.QueryValueEx(key, "DisplayIcon")[0]
                    yield Path(icon.split("\0")[0].split(",")[0].strip('"'))
            except OSError:
                continue
    for root in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if os.environ.get(root):
            yield Path(os.environ[root]) / "biubiu/biubiu.exe"


def find_biubiu():
    # 正式版以管理员身份运行，执行快捷方式或注册表指向的程序前核对发布者。
    exe = next((p for p in _candidates() if p.name.lower() == "biubiu.exe" and p.is_absolute() and p.is_file()), None)
    script = r"""
$ErrorActionPreference='Stop'
$env:PSModulePath="$PSHOME\Modules"
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$p=$env:BIUBIU_CANDIDATE
if (!$p) {
    $ws=New-Object -ComObject WScript.Shell
    foreach($dir in 'CommonPrograms','Programs','DesktopDirectory','CommonDesktopDirectory') {
        $root=[Environment]::GetFolderPath($dir)
        if (!$root) {continue}
        foreach($link in Get-ChildItem -LiteralPath $root -Filter '*biubiu*.lnk' -Recurse -ErrorAction SilentlyContinue) {
            $path=$ws.CreateShortcut($link.FullName).TargetPath
            if ($path -like '*\biubiu.exe' -and (Test-Path -LiteralPath $path -PathType Leaf)) {$p=$path;break}
        }
        if ($p) {break}
    }
}
if (!$p) {exit 0}
$s=Get-AuthenticodeSignature -LiteralPath $p
if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'CN="?Guangzhou Ningjinghai Information Technology Co\., Ltd\.') {exit 2}
[Console]::WriteLine($p)
"""
    try:
        result = subprocess.run([str(SHELL), "-NoProfile", "-NonInteractive", "-Command", script],
                                env=dict(os.environ, BIUBIU_CANDIDATE=str(exe or "")),
                                capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise MuMuStop("无法检查 biubiu 安装信息。") from error
    if result.returncode:
        raise MuMuStop("未能确认 biubiu 安装路径或发布者，未启动。")
    path = result.stdout.decode("utf-8-sig").strip()
    return Path(path) if path else None


def main_window(exe):
    handles = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(h, _):
        title = ctypes.create_unicode_buffer(128)
        user.GetWindowTextW(h, title, len(title))
        if title.value.lower() != "biubiu加速器":
            return True
        rect = wt.RECT()
        user.GetWindowRect(h, ctypes.byref(rect))
        if not user.IsIconic(h) and rect.right - rect.left < 600:
            return True
        pid = wt.DWORD()
        user.GetWindowThreadProcessId(h, ctypes.byref(pid))
        try:
            if Path(psutil.Process(pid.value).exe()) == exe:
                handles.append(h)
        except psutil.Error:
            pass
        return True

    user.EnumWindows(visit, 0)
    if len(handles) > 1:
        raise MuMuStop("发现多个 biubiu 窗口，无法确定目标。")
    return handles[0] if handles else None


def capture(h):
    r = wt.RECT()
    if not user.GetClientRect(h, ctypes.byref(r)) or not (600 <= r.right <= 5000 and 380 <= r.bottom <= 3200):
        return None
    width, height = r.right, r.bottom
    g = ctypes.windll.gdi32
    base = user.GetDC(h)
    if not base:
        return None
    mem = g.CreateCompatibleDC(base)
    bitmap = g.CreateCompatibleBitmap(base, width, height)
    original = g.SelectObject(mem, bitmap) if mem and bitmap else None
    try:
        if not original or not user.PrintWindow(h, mem, 3):
            return None
        arr = np.empty((height, width, 4), np.uint8)
        if g.GetBitmapBits(bitmap, arr.nbytes, ctypes.c_void_p(arr.ctypes.data)) != arr.nbytes:
            return None
        return arr[:, :, :3].copy()
    finally:
        if original:
            g.SelectObject(mem, original)
        if bitmap:
            g.DeleteObject(bitmap)
        if mem:
            g.DeleteDC(mem)
        user.ReleaseDC(h, base)


class Booster:
    def __init__(self, worker, exe):
        self.worker = worker
        self.exe = exe
        self.hwnd = None
        self.templates = {key: FarmWorker._imread(TEMPLATES / f"biubiu_{key}.png")
                          for key in ("game", "icon", "boost", "running", "latency", "stop")}

    def identify(self, image):
        # 将不同 DPI 的窗口换算至采集尺寸，再在对应区域内找按钮。
        if image is None or abs(image.shape[1] / image.shape[0] - 1364 / 840) > .05:
            return None
        frame = cv2.resize(image, (1364, 840))

        def match(key, left, top, right, bottom):
            tpl = self.templates[key]
            roi = frame[top:bottom, left:right]
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED))
            if score < .93:
                return None
            return (left + x + tpl.shape[1] // 2, top + y + tpl.shape[0] // 2)

        title = match("game", 150, 400, 490, 510)
        if match("stop", 290, 535, 510, 675):
            if title and match("running", 120, 530, 355, 680) and match("latency", 750, 260, 1050, 455):
                return "ready", None
            return None
        if title:
            boost = match("boost", 210, 520, 535, 670)
            if boost and abs(boost[0] - title[0]) < 50:
                return "boost", boost
            return None
        icon = match("icon", 65, 363, 175, 747)
        return ("select", icon) if icon else None

    def check_auto_launch(self):
        # 禁止加速后由 biubiu 自动启动用户另外设置的客户端。
        config = configparser.ConfigParser(interpolation=None, strict=False)
        path = Path(os.environ["LOCALAPPDATA"]) / "biubiu/config/local_game.ini"
        try:
            with path.open(encoding="utf-8-sig") as f:
                config.read_file(f)
        except (OSError, UnicodeError, configparser.Error) as error:
            raise MuMuStop("无法核对 biubiu 自动启动设置，未点击加速。") from error
        if config.get("11004651", "AUTO_LAUNCH_AFTER_ACC", fallback=None) != "0":
            raise MuMuStop("未确认 biubiu 的加速后自动启动已关闭，避免误开其他客户端，已停止。")

    def click(self, point, frame):
        x, y = point
        pos = round(x * frame.shape[1] / 1364) | (round(y * frame.shape[0] / 840) << 16)
        if self.worker.hard_stop or self.worker.pause or main_window(self.exe) != self.hwnd:
            raise MuMuStop("biubiu 操作已中断。")
        user.PostMessageW(self.hwnd, 0x200, 0, pos)
        time.sleep(.1)
        if (self.worker.hard_stop or self.worker.pause or not user.IsWindowVisible(self.hwnd)
                or user.IsIconic(self.hwnd) or not user.PostMessageW(self.hwnd, 0x201, 1, pos)):
            raise MuMuStop("未向 biubiu 发送点击。")
        time.sleep(.1)
        if not user.PostMessageW(self.hwnd, 0x202, 0, pos):
            raise MuMuStop("biubiu 未接收完整点击。")

    def ensure(self):
        w = self.worker
        h = main_window(self.exe)
        if w.hard_stop or not w.wait_if_paused():
            raise MuMuStop("已停止启动。")
        if not h or not user.IsWindowVisible(h) or user.IsIconic(h):
            # 托盘状态直接 ShowWindow 可能只显示旧画面，使用客户端自身的单实例唤醒。
            try:
                subprocess.Popen([str(self.exe)], cwd=str(self.exe.parent))
            except OSError as error:
                raise MuMuStop(f"无法启动 biubiu：{error}") from error
        deadline = time.monotonic() + 55
        previous = None
        clicked = set()
        while time.monotonic() < deadline and not w.hard_stop and w.wait_if_paused():
            time.sleep(.45)
            self.hwnd = h = main_window(self.exe)
            if not h or user.IsIconic(h) or not user.IsWindowVisible(h):
                previous = None
                continue
            frame = capture(h)
            if frame is not None:
                w.last_frame = frame
            state = self.identify(frame)
            if not state or previous != (h, state):
                previous = (h, state)
                continue
            action, point = state
            if action == "ready":
                w.log("已确认 biubiu 正在加速《忘却前夜》，保持当前区服和启动路径。")
                return
            if action in clicked or "boost" in clicked:
                continue
            if action == "boost":
                self.check_auto_launch()
            w.log("biubiu 已核对《忘却前夜》，点击立即加速。" if action == "boost"
                  else "在 biubiu 我的游戏中选择《忘却前夜》。")
            self.click(point, frame)
            clicked.add(action)
            previous = None
        raise MuMuStop("未确认 biubiu 加速成功，请检查登录、游戏列表或加速提示。未启动游戏。")

    def minimize(self):
        h = self.hwnd
        if h and main_window(self.exe) == h and user.IsWindowVisible(h) and not user.IsIconic(h):
            user.ShowWindowAsync(h, 6)
            for _ in range(25):
                if user.IsIconic(h) or not user.IsWindowVisible(h):
                    self.worker.log("Steam 游戏已启动，biubiu 已最小化。")
                    return
                time.sleep(.1)
            self.worker.log("未能确认 biubiu 最小化，保留加速。")
