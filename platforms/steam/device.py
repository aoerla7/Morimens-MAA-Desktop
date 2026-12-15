import ctypes
import os
import re
import subprocess
import winreg
from contextlib import contextmanager
from ctypes import wintypes as wt
from pathlib import Path
import psutil
import time

from core.errors import ActionInterrupted, FarmStop, InputWaitTimeout, MuMuStop
from paths import prepare_maa


CLIENT_STEAM = "steam"
CLIENT_TW = "tw"
CLIENT_NAMES = {CLIENT_STEAM: "Steam 版", CLIENT_TW: "台服版"}
STEAM_APPID = "3052450"
TW_MARKERS = ("忘卻前夜.url", "uninst.exe", "ejoysdk_pc_ad.ini")
SHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
SHORTCUT_SCRIPT = r"""
$ErrorActionPreference='Stop'
$env:PSModulePath="$PSHOME\Modules"
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$ws=New-Object -ComObject WScript.Shell
foreach($dir in 'Programs','CommonPrograms','DesktopDirectory','CommonDesktopDirectory'){
    $root=[Environment]::GetFolderPath($dir)
    if(!$root){continue}
    foreach($link in Get-ChildItem -LiteralPath $root -Filter '*.lnk' -Recurse -ErrorAction SilentlyContinue){
        $p=$ws.CreateShortcut($link.FullName).TargetPath
        if($p -like '*\Morimens.exe' -and (Test-Path -LiteralPath $p -PathType Leaf)){[Console]::WriteLine($p)}
    }
}
"""


user = ctypes.windll.user32
MOUSE_WAIT_LIMIT = 600
WS_CAPTION = 0x00C00000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_APPWINDOW = 0x00040000
BACKGROUND_FLAGS = WS_EX_NOACTIVATE | WS_EX_APPWINDOW
PSEUDO_FLAGS = 0x80000 | 0x20  # WS_EX_LAYERED | WS_EX_TRANSPARENT
SWP_STAY_BACKGROUND = 0x0004 | 0x0010  # SWP_NOZORDER | SWP_NOACTIVATE
SWP_NO_SIZE = 0x0001
WINDOW_SIZE = (1280, 720)
SUPPORTED_WINDOW_SIZES = (WINDOW_SIZE, (1920, 1080))


class MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("screen", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]


class WindowPlacement(ctypes.Structure):
    _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT),
                ("ptMinPosition", wt.POINT), ("ptMaxPosition", wt.POINT),
                ("rcNormalPosition", wt.RECT)]


user.GetWindowPlacement.argtypes = [wt.HWND, ctypes.POINTER(WindowPlacement)]
user.SetWindowPlacement.argtypes = [wt.HWND, ctypes.POINTER(WindowPlacement)]


def window_dpi(hwnd):
    # 跨屏时窗口按所在显示器的缩放换算尺寸，取不到就返回 None。
    try:
        return int(user.GetDpiForWindow(hwnd))
    except (AttributeError, OSError):
        return None


def bounds(rect):
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def monitor_work_area(hwnd):
    info = MonitorInfo()
    info.size = ctypes.sizeof(info)
    user.MonitorFromWindow.restype = wt.HANDLE
    monitor = user.MonitorFromWindow(wt.HWND(hwnd), 2)
    if not monitor or not user.GetMonitorInfoW(wt.HANDLE(monitor), ctypes.byref(info)):
        raise FarmStop("无法确定游戏所在的显示器。")
    return bounds(info.work)


def game_window_rect(window, client, work):
    """使用当前屏的物理像素和实测边框，保留副屏的负坐标。"""
    x, y, ow, oh = window
    left, top, mw, mh = work
    width = ow - client[0] + WINDOW_SIZE[0]
    height = oh - client[1] + WINDOW_SIZE[1]
    return (max(left, min(x, left + mw - width)),
            max(top, min(y, top + mh - height)), width, height)


def cursor_sample():
    pt = wt.POINT()
    if not user.GetCursorPos(ctypes.byref(pt)) or any(
            user.GetAsyncKeyState(key) & 0x8000 for key in (1, 2, 4, 5, 6)):
        return None
    return pt.x, pt.y


def maa_backend():
    prepare_maa()
    from maa.controller import Win32Controller
    from maa.define import MaaWin32InputMethodEnum, MaaWin32ScreencapMethodEnum
    return Win32Controller, MaaWin32ScreencapMethodEnum.PrintWindow, MaaWin32InputMethodEnum.PostMessageWithWindowPos


def class_name(hwnd):
    name = ctypes.create_unicode_buffer(128)
    user.GetClassNameW(hwnd, name, len(name))
    return name.value


def windows(parent=None):
    handles = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(hwnd, _):
        if user.IsWindowVisible(hwnd):
            handles.append(hwnd)
        return True

    if parent:
        user.EnumChildWindows(parent, visit, 0)
    else:
        user.EnumWindows(visit, 0)
    return handles


def pid_of(hwnd):
    pid = wt.DWORD()
    user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def is_steam_install(exe):
    exe = Path(exe)
    return (exe.name.lower() == "morimens.exe"
            and (exe.parent.parent.parent / f"appmanifest_{STEAM_APPID}.acf").is_file())


def is_tw_install(exe):
    exe = Path(exe)
    return (exe.name.lower() == "morimens.exe" and not is_steam_install(exe)
            and any((exe.parent / marker).is_file() for marker in TW_MARKERS))


def client_kind(exe):
    if is_steam_install(exe):
        return CLIENT_STEAM
    if is_tw_install(exe):
        return CLIENT_TW
    return None


def _steam_roots():
    roots = []
    settings = (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
    )
    for hive, path, value in settings:
        try:
            with winreg.OpenKey(hive, path) as key:
                text = winreg.QueryValueEx(key, value)[0]
        except OSError:
            continue
        if text:
            root = Path(text)
            if root not in roots:
                roots.append(root)
    return roots


def steam_libraries():
    libraries = []
    pattern = re.compile(r'"path"\s+"([^"]+)"', re.I)
    for steam in _steam_roots():
        for vdf in (steam / "steamapps/libraryfolders.vdf", steam / "config/libraryfolders.vdf"):
            try:
                text = vdf.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for raw in pattern.findall(text):
                library = Path(raw.replace("\\\\", "\\"))
                if library not in libraries:
                    libraries.append(library)
        if steam not in libraries:
            libraries.append(steam)
    return libraries


def find_steam_client():
    for library in steam_libraries():
        apps = library / "steamapps"
        try:
            text = (apps / f"appmanifest_{STEAM_APPID}.acf").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        match = re.search(r'"installdir"\s+"([^"]+)"', text, re.I)
        exe = apps / "common" / (match.group(1) if match else "Morimens") / "Morimens.exe"
        if is_steam_install(exe):
            return exe
    return None


def _tw_registry_paths(name="", publisher="", icon="", location="", uninstall=""):
    text = f"{name} {publisher}".lower()
    if not any(word in text for word in ("忘卻前夜", "忘却前夜", "morimens", "sialia")):
        return []
    result = []
    values = [icon, location]
    if uninstall:
        raw = uninstall.split("\0")[0].split('"')[1:2] or uninstall.split()[0:1]
        if raw:
            values.append(str(Path(raw[0].strip('"')).parent / "Morimens.exe"))
    for raw in values:
        if not raw:
            continue
        path = raw.split("\0")[0].split(",")[0].strip().strip('"')
        candidate = Path(path)
        if candidate.is_dir():
            candidate = candidate / "Morimens.exe"
        elif candidate.name.lower() != "morimens.exe":
            continue
        result.append(candidate)
    return result


def _registry_tw_candidates():
    found = []
    key_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                root = winreg.OpenKey(hive, key_path, 0, winreg.KEY_READ | view)
            except OSError:
                continue
            with root:
                index = 0
                while True:
                    try:
                        name = winreg.EnumKey(root, index)
                    except OSError:
                        break
                    index += 1
                    try:
                        with winreg.OpenKey(root, name, 0, winreg.KEY_READ | view) as key:
                            def read(field):
                                try:
                                    return str(winreg.QueryValueEx(key, field)[0])
                                except OSError:
                                    return ""
                            paths = _tw_registry_paths(read("DisplayName"), read("Publisher"),
                                                       read("DisplayIcon"), read("InstallLocation"),
                                                       read("UninstallString"))
                    except OSError:
                        continue
                    for path in paths:
                        if (path.is_absolute() and path.is_file() and is_tw_install(path)
                                and path not in found):
                            found.append(path)
    return found


def _shortcut_tw_candidates():
    try:
        result = subprocess.run([str(SHELL), "-NoProfile", "-NonInteractive", "-Command", SHORTCUT_SCRIPT],
                                capture_output=True, timeout=15,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode:
        return []
    found = []
    for line in result.stdout.decode("utf-8-sig", errors="ignore").splitlines():
        path = Path(line.strip())
        if (path.is_absolute() and path.is_file() and is_tw_install(path)
                and path not in found):
            found.append(path)
    return found


def find_tw_client():
    candidates = _registry_tw_candidates()
    if not candidates:
        candidates = _shortcut_tw_candidates()
    return candidates[0] if candidates else None


def installed_clients():
    clients = {}
    steam = find_steam_client()
    if steam:
        clients[CLIENT_STEAM] = steam
    tw = find_tw_client()
    if tw:
        clients[CLIENT_TW] = tw
    return clients


def choose_client(installed, preferred=None):
    """优先上次用过的版本，否则默认 Steam 版，再退到台服版。"""
    if preferred in installed and installed[preferred]:
        return preferred, installed[preferred]
    for flavor in (CLIENT_STEAM, CLIENT_TW):
        if installed.get(flavor):
            return flavor, installed[flavor]
    return None, None


def select_client(preferred=None, forced=None):
    """自动按偏好选择；指定 forced 时只返回该版本（未安装返回 None）。"""
    installed = installed_clients()
    if forced in CLIENT_NAMES:
        exe = installed.get(forced)
        return (forced, exe) if exe else (None, None)
    return choose_client(installed, preferred)


def game_window():
    found = []
    for hwnd in windows():
        if class_name(hwnd) != "UnityWndClass":
            continue
        try:
            proc = psutil.Process(pid_of(hwnd))
            exe = Path(proc.exe())
        except psutil.Error:
            continue
        if client_kind(exe):
            found.append((hwnd, proc, exe))
    if len(found) > 1:
        raise FarmStop("存在多个《忘却前夜》游戏窗口，无法确定控制目标。")
    return found[0] if found else None


class SteamFrameUnavailable(FarmStop):
    """加载期间暂时没有可识别的游戏帧。"""


class SteamDevice:
    def __init__(self, log, stopped=lambda: False):
        self.log = log
        self.stopped = stopped
        self.controller = None
        self.proc = None
        self.hwnd = None
        self.exe = None
        self.size = None
        self.idle_cursor = None
        self.geometry = None
        self.origin = self.screen_origin = None
        self.dpi = None
        self.hidden = False
        self.fullscreen_waiting = False
        self.added_flags = 0

    def pseudo_minimized(self):
        flags, alpha = wt.DWORD(), wt.BYTE()
        return bool(user.GetWindowLongW(self.hwnd, -20) & PSEUDO_FLAGS == PSEUDO_FLAGS
                    and user.GetLayeredWindowAttributes(self.hwnd, None, ctypes.byref(alpha), ctypes.byref(flags))
                    and flags.value & 2 and alpha.value == 0)

    def can_click(self):
        return (self.alive() and not user.IsIconic(self.hwnd)
                and user.GetForegroundWindow() != self.hwnd and self.pseudo_minimized())

    def background_hidden(self):
        # 真最小化或 Maa 伪最小化且不在前台时，游戏都由脚本在后台控制。
        return (self.alive() and user.GetForegroundWindow() != self.hwnd
                and (user.IsIconic(self.hwnd) or self.pseudo_minimized()))

    def sync_activation(self, hidden):
        # 透明伪最小化窗口仍可能在其他窗口最小化或关闭时被系统交给前台，
        # Maa 随后会自行撤销伪最小化，游戏就弹回前台。
        # 后台期间加禁止激活并保留任务栏入口，用户仍可点任务栏打开查看。
        # 仅撤销本次会话自己加的标志，避免覆盖游戏原有样式。
        if not hidden and not self.added_flags:
            return
        if not self.alive():
            self.added_flags = 0
            return
        h = self.hwnd
        style = user.GetWindowLongW(h, -20)
        if hidden:
            self.added_flags |= BACKGROUND_FLAGS & ~style
            target = style | BACKGROUND_FLAGS
        else:
            target = style & ~self.added_flags
        if target != style:
            user.SetWindowLongW(h, -20, ctypes.c_int(target))
            if user.GetWindowLongW(h, -20) & BACKGROUND_FLAGS != target & BACKGROUND_FLAGS:
                raise FarmStop("切换后台窗口保护失败，请检查权限。")
        if not hidden:
            self.added_flags = 0

    def clear_residue(self):
        # 上次异常退出可能留下透明、鼠标穿透、禁止激活或任务栏保护状态，绑定前统一清掉。
        if not self.alive():
            return
        style = user.GetWindowLongW(self.hwnd, -20)
        drop = style & (PSEUDO_FLAGS | BACKGROUND_FLAGS)
        if not drop:
            return
        user.SetWindowLongW(self.hwnd, -20, ctypes.c_int(style & ~drop))
        if user.GetWindowLongW(self.hwnd, -20) & drop:
            raise FarmStop("未能清除残留的透明或后台保护窗口样式，请重新启动游戏。")
        self.log("已清除游戏窗口残留的透明、鼠标穿透和后台保护状态。")

    def placement(self):
        # 最小化时 GetWindowRect 只给任务栏图标位置，正常尺寸要用窗口位置记录读。
        if not self.alive():
            return None
        info = WindowPlacement()
        info.length = ctypes.sizeof(info)
        if not user.GetWindowPlacement(self.hwnd, ctypes.byref(info)):
            return None
        return bounds(info.rcNormalPosition)

    def remember_window(self):
        for _ in range(5):
            dpi = window_dpi(self.hwnd)
            origin = self.placement()
            # placement 是工作区坐标，SetWindowPos 需要屏幕坐标。任务栏在左侧或顶部时两者不同。
            outer = self.window_rect()
            if (origin and dpi and not user.IsIconic(self.hwnd)
                    and self.client_size() == self.size and outer[2:] == origin[2:]
                    and window_dpi(self.hwnd) == dpi):
                self.origin, self.screen_origin, self.dpi = origin, outer, dpi
                self.log(f"游戏窗口当前为 {origin[2]}×{origin[3]}，位置 {origin[:2]}。")
                return
            time.sleep(.1)
        raise FarmStop("未能记录游戏窗口正常尺寸和缩放，停止接管。")

    def hide_for_repair(self):
        # 修复期间临时隐藏，避免窗口在用户面前闪一下。返回是否由本方法加的样式。
        if self.pseudo_minimized():
            return False
        style = user.GetWindowLongW(self.hwnd, -20)
        user.SetWindowLongW(self.hwnd, -20, ctypes.c_int(style | PSEUDO_FLAGS))
        if not user.SetLayeredWindowAttributes(self.hwnd, 0, 0, 2) or not self.pseudo_minimized():
            user.SetWindowLongW(self.hwnd, -20, ctypes.c_int(style))
            raise FarmStop("无法临时隐藏游戏窗口，停止还原。")
        return True

    def restore_window(self):
        # Maa 退出伪最小化时先最小化窗口、再只还原位置，Windows 会把任务栏图标尺寸
        # 记成正常尺寸，下次还原变成 160×40。按绑定时的实测值改回来。
        target = self.origin
        if not target or not self.alive():
            return
        left, top, width, height = self.screen_origin
        minimized = bool(user.IsIconic(self.hwnd))
        if (self.placement() == target and window_dpi(self.hwnd) == self.dpi
                and (minimized or self.client_size() == self.size)):
            return
        hidden = self.hide_for_repair() if minimized else False
        try:
            if not user.SetWindowPos(self.hwnd, 0, left, top, 0, 0, SWP_STAY_BACKGROUND | SWP_NO_SIZE):
                raise FarmStop("无法移动游戏窗口，停止还原。")
            if minimized:
                # 最小化时窗口沿用原显示器的缩放，按现在的屏写尺寸会被换算错。
                user.ShowWindowAsync(self.hwnd, 4)  # SW_SHOWNOACTIVATE，不进前台
                for _ in range(20):
                    if not user.IsIconic(self.hwnd):
                        break
                    time.sleep(.05)
            # 只有回到原屏缩放且退出最小化后才写尺寸，防止 Windows 再次换算。
            for _ in range(4):
                for _ in range(20):
                    if not user.IsIconic(self.hwnd) and self.dpi and window_dpi(self.hwnd) == self.dpi:
                        break
                    time.sleep(.05)
                else:
                    raise FarmStop("窗口未展开或未恢复原屏缩放，未写入尺寸。")
                if not user.SetWindowPos(self.hwnd, 0, left, top, width, height, SWP_STAY_BACKGROUND):
                    raise FarmStop("无法调整游戏窗口大小，未能还原窗口尺寸。")
                time.sleep(.15)
                if (self.window_rect() == self.screen_origin and self.client_size() == self.size
                        and window_dpi(self.hwnd) == self.dpi):
                    break
            else:
                raise FarmStop(f"未能把游戏窗口还原成 {width}×{height}，请手动调整窗口大小。")
        finally:
            if minimized and self.alive() and not user.IsIconic(self.hwnd):
                user.ShowWindowAsync(self.hwnd, 7)
                for _ in range(20):
                    if user.IsIconic(self.hwnd):
                        break
                    time.sleep(.05)
            if hidden and self.alive():
                style = user.GetWindowLongW(self.hwnd, -20)
                user.SetWindowLongW(self.hwnd, -20, ctypes.c_int(style & ~PSEUDO_FLAGS))
                if user.GetWindowLongW(self.hwnd, -20) & PSEUDO_FLAGS:
                    raise FarmStop("未能解除临时隐藏样式。")
        if minimized and not user.IsIconic(self.hwnd):
            raise FarmStop("还原后重新最小化失败。")
        if self.placement() != target or window_dpi(self.hwnd) != self.dpi:
            raise FarmStop(f"未能把游戏窗口还原成 {width}×{height}，请手动调整窗口大小。")
        self.log(f"已把游戏窗口还原成 {width}×{height}，位置 {left},{top}。")

    def window_rect(self):
        rect = wt.RECT()
        if not self.alive() or not user.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            raise FarmStop("无法读取游戏窗口位置。")
        return bounds(rect)

    def client_size(self):
        r = wt.RECT()
        if not self.alive() or not user.GetClientRect(self.hwnd, ctypes.byref(r)):
            raise FarmStop("无法读取游戏画面尺寸。")
        return r.right, r.bottom

    def prepare_window(self):
        self.fullscreen_waiting = False
        try:
            self._prepare_window()
        finally:
            self.fullscreen_waiting = False

    def _prepare_window(self):
        h = self.hwnd
        deadline = time.monotonic() + 60
        restored = False
        fullscreen_since = None
        attempts, next_resize, stable = 0, 0, None
        stable_size = None
        while time.monotonic() < deadline and not self.stopped():
            if not self.alive():
                raise FarmStop("调整窗口时游戏已退出。")
            now = time.monotonic()
            style = user.GetWindowLongW(h, -16)
            if style and not style & WS_CAPTION:
                if fullscreen_since is None:
                    fullscreen_since = now
                if now - fullscreen_since >= 3 and not self.fullscreen_waiting:
                    self.fullscreen_waiting = True
                    deadline = now + 300
                    self.log("检测到全屏，请在游戏设置中选择窗口模式并最小化，5 分钟内自动继续。")
                stable = None
                time.sleep(.2)
                continue
            if not style:
                stable = fullscreen_since = None
                time.sleep(.2)
                continue
            if self.fullscreen_waiting:
                self.log("已检测到窗口模式，继续准备，最小化游戏后开始识别。")
                self.fullscreen_waiting = False
                deadline = now + 60
            fullscreen_since = None
            if user.IsIconic(h):
                return
            if user.IsZoomed(h):
                if not restored:
                    user.ShowWindowAsync(h, 4)
                    restored = True
            else:
                w, height = self.client_size()
                if (w, height) in SUPPORTED_WINDOW_SIZES:
                    if stable is None or stable_size != (w, height):
                        stable_size, stable = (w, height), now
                    if now - stable >= .5:
                        self.size = stable_size
                        self.log(f"已确认游戏窗口画面 {w}×{height}，最小化后可从任务栏重新打开。")
                        return
                    time.sleep(.1)
                    continue
                if min(w, height) > 0 and now >= next_resize and attempts < 3:
                    target = game_window_rect(self.window_rect(), (w, height), monitor_work_area(h))
                    if not user.SetWindowPos(h, 0, *target, 0x4014):
                        raise FarmStop("无法调整游戏窗口大小。")
                    attempts += 1
                    next_resize = now + 1
            stable = None
            time.sleep(.1)
        if self.stopped():
            raise FarmStop("已停止窗口调整。")
        style = user.GetWindowLongW(h, -16)
        if not style:
            raise FarmStop("无法确认游戏窗口样式，停止调整。")
        if not style & WS_CAPTION:
            raise FarmStop("等待切换窗口模式超时，请在游戏设置中选择窗口模式后再启动。")
        raise FarmStop(f"未能稳定在 1280×720 或 1920×1080 窗口，当前为 {self.client_size()}。")

    def close(self):
        if self.controller is None:
            return
        minimized = self.alive() and self.pseudo_minimized()
        try:
            if minimized:
                user.ShowWindowAsync(self.hwnd, 7)
                # 最小化动画未结束时解除隐藏，可能把图标大小保存为还原尺寸。
                deadline = time.monotonic() + 3
                while self.alive() and not user.IsIconic(self.hwnd) and time.monotonic() < deadline:
                    time.sleep(.05)
                time.sleep(.25)
            if not self.controller.post_inactive().wait().succeeded and self.alive():
                raise FarmStop("Maa 未能正常结束后台接管。")
        finally:
            self.controller = None
            self.hidden = False
            try:
                self.restore_window()
                if minimized and self.alive() and not user.IsIconic(self.hwnd):
                    raise FarmStop("停止后游戏窗口未重新最小化。")
            finally:
                try:
                    self.sync_activation(False)
                finally:
                    self.clear_residue()

    def wait_idle(self, stopped, on_busy):
        # 等前台拖动结束，再截新图复核。绝不锁鼠标或移动指针。
        start = since = time.monotonic()
        last = None
        next_check = start + .6
        self.idle_cursor = None
        while not stopped():
            if not self.can_click():
                if not self.alive():
                    raise FarmStop("等待鼠标时游戏进程已退出。")
                # 交给下一次截图等待最小化，旧的鼠标采样不能再用于点击。
                return True
            now = time.monotonic()
            if now - start >= MOUSE_WAIT_LIMIT:
                raise InputWaitTimeout("鼠标已连续忙碌 10 分钟，未点击，任务已停止。")
            sample = cursor_sample()
            if sample is None or sample != last:
                since, last = now, sample
            elif now - since >= .2:
                self.idle_cursor = sample
                return True
            if now >= next_check:
                if not on_busy(start, now):
                    return False
                # 截图期间没有采样，必须重新确认连续静止 0.2 秒。
                last = None
                next_check = time.monotonic() + 1
            time.sleep(.025)
        raise ActionInterrupted("已暂停或停止。")

    def bind(self, target):
        hwnd, proc, exe = target
        if self.exe and self.exe != exe:
            raise FarmStop("客户端安装位置变化，停止重新连接。")
        self.close()
        self.added_flags = 0
        self.hwnd, self.proc, self.exe = hwnd, proc, exe
        self.size = None
        self.geometry = self.idle_cursor = None
        self.origin = self.screen_origin = self.dpi = None
        if not self.alive():
            raise FarmStop("游戏窗口已退出。")
        self.clear_residue()
        # 已最小化时先让 PrintWindow 接管，避免为校正尺寸把游戏弹出来。
        self.prepare_window()
        minimized = bool(user.IsIconic(hwnd))
        if minimized:
            self.wait_background()
        self.hidden = False
        controller, capture, message = maa_backend()
        ctrl = controller(hwnd, capture, message, message)
        if not ctrl.post_connection().wait().succeeded or not ctrl.set_screenshot_use_raw_size(True):
            raise FarmStop("MaaFramework 无法连接游戏客户区。")
        self.controller = ctrl
        if minimized or user.IsIconic(hwnd):
            self.capture_job()
            if user.IsIconic(hwnd):
                raise FarmStop("无法接管最小化窗口，请打开游戏后再开始。")
            self.prepare_window()
        self.remember_window()
        self.log(f"MaaFramework 已连接客户端 · PID {proc.pid} · PrintWindow / PostMessageWithWindowPos")

    def alive(self):
        return (self.proc is not None and self.proc.is_running() and user.IsWindow(self.hwnd)
                and pid_of(self.hwnd) == self.proc.pid and class_name(self.hwnd) == "UnityWndClass")

    def check_window(self):
        if not self.alive():
            raise FarmStop("游戏窗口已退出或发生变化。")
        if user.IsZoomed(self.hwnd) or not user.GetWindowLongW(self.hwnd, -16) & WS_CAPTION:
            raise FarmStop("运行中窗口模式已改变，请重新开始。")
        return self.client_size()

    @contextmanager
    def prevent_activation(self):
        try:
            self.sync_activation(True)
            yield
        finally:
            self.sync_activation(self.background_hidden())

    def wait_background(self):
        # 启动、UAC 返回和最小化动画期间，前台可能短暂为空或仍是游戏。
        # 这时不能触发 PrintWindow 的窗口还原。
        deadline = time.monotonic() + 12
        previous = since = None
        while user.IsIconic(self.hwnd):
            if self.stopped() or not self.alive():
                raise FarmStop("已停止等待游戏窗口。")
            now = time.monotonic()
            foreground = user.GetForegroundWindow()
            if not foreground or foreground == self.hwnd or foreground != previous:
                previous, since = foreground, now
            elif now - since >= .8:
                return
            if now >= deadline:
                raise FarmStop("桌面前台未稳定，未还原最小化的游戏窗口。")
            time.sleep(.05)

    def capture_job(self):
        if user.IsIconic(self.hwnd):
            self.wait_background()
        with self.prevent_activation():
            return self.controller.post_screencap().wait()

    def accept_frame(self, frame):
        # 本次绑定使用同一客户区尺寸，不能把旧帧坐标套到新尺寸上。
        size = self.check_window()
        if size != self.size or size not in SUPPORTED_WINDOW_SIZES:
            raise FarmStop(f"游戏窗口尺寸已从 {self.size} 变为 {size}，请重新开始。")
        w, height = size
        if (frame is None or frame.shape != (height, w, 3)
                or frame[::8, ::8].std() <= 3):
            return False
        self.hidden = self.pseudo_minimized()
        self.geometry = self.window_rect()
        return True

    def screenshot(self):
        # 先请求截图，让 PrintWindow 自己处理最小化与恢复。
        for _ in range(6):
            if self.stopped() or not self.alive():
                raise FarmStop("客户端截图已停止或窗口退出。")
            job = self.capture_job()
            frame = job.get() if job.succeeded else None
            if not user.IsIconic(self.hwnd) and self.accept_frame(frame):
                return frame
            time.sleep(.3)
        raise SteamFrameUnavailable(f"无法取得与游戏窗口 {self.size} 一致的画面，请检查游戏窗口或重新开始。")

    def input_ready(self, stopped):
        if stopped():
            return False
        if (not self.hidden or not self.can_click() or self.check_window() != self.size
                or self.window_rect() != self.geometry):
            raise ActionInterrupted("游戏窗口位置或大小变化，重新识别。")
        if self.idle_cursor is None or cursor_sample() != self.idle_cursor:
            raise ActionInterrupted("复核期间鼠标移动，取消本次操作。")
        return not stopped()

    def align_click(self, point, stopped):
        # 窗口带标题栏，跨屏后边框宽度也可能变化。按客户区实测坐标校正。
        for _ in range(5):
            if stopped() or not self.can_click() or cursor_sample() != self.idle_cursor:
                raise ActionInterrupted("定位时游戏已打开或鼠标移动，重新识别。")
            pt = wt.POINT(*point)
            if not user.ClientToScreen(self.hwnd, ctypes.byref(pt)):
                raise FarmStop("无法读取游戏客户区位置。")
            dx, dy = self.idle_cursor[0] - pt.x, self.idle_cursor[1] - pt.y
            w, h = self.client_size()
            if not dx and not dy and (w, h) == self.size:
                return
            x, y, ow, oh = self.window_rect()
            if not user.SetWindowPos(self.hwnd, 0, x + dx, y + dy,
                                     ow + self.size[0] - w, oh + self.size[1] - h, 0x4014):
                raise FarmStop("无法在后台对齐游戏客户区。")
            time.sleep(.2)
        raise FarmStop("后台点击位置未稳定，取消操作。")

    def send_input(self, point, stopped, submit):
        with self.prevent_activation():
            return self._send_input(point, stopped, submit)

    def _send_input(self, point, stopped, submit):
        try:
            self.align_click(point, stopped)
            if stopped() or not self.can_click() or cursor_sample() != self.idle_cursor:
                raise ActionInterrupted("窗口已显示或鼠标正在使用，取消点击。")
            sent = submit().wait().succeeded
            # PostMessage 返回只表示已投递，保留位置让后台游戏处理按下和抬起。
            until = time.monotonic() + 1.4
            while sent and self.can_click() and time.monotonic() < until:
                time.sleep(.05)
            return sent
        finally:
            # inactive 会解除伪最小化。只在游戏仍隐藏时校正跨屏产生的偏移。
            for _ in range(3):
                if not self.can_click() or self.window_rect() == self.geometry:
                    break
                if not user.SetWindowPos(self.hwnd, 0, *self.geometry, 0x4014):
                    raise FarmStop("后台点击后无法还原窗口位置。")
                time.sleep(.2)

    def tap(self, x, y, stopped):
        if not self.input_ready(stopped):
            return False
        if not self.send_input((x, y), stopped, lambda: self.controller.post_click(x, y)):
            raise FarmStop("后台点击未成功，没有改用桌面鼠标。")
        return True

    def swipe(self, start, end, stopped):
        if not self.input_ready(stopped) or not self.send_input(start, stopped,
                lambda: self.controller.post_swipe(*start, *end, 450)):
            raise FarmStop("客户端滑动已停止或未成功。")

    def login_webview(self, x, y, stopped):
        # 游戏内嵌的账号页独立接收鼠标消息，只允许点击已选账号的登录按钮。
        targets = [h for h in windows(self.hwnd) if class_name(h) == "Chrome_RenderWidgetHostHWND"]
        if len(targets) != 1 or not self.input_ready(stopped):
            raise FarmStop("无法唯一确认已选账号登录窗口，请手动登录。")
        target = targets[0]
        pt, rect = wt.POINT(x, y), wt.RECT()
        user.MapWindowPoints(self.hwnd, target, ctypes.byref(pt), 1)
        if (not user.GetClientRect(target, ctypes.byref(rect)) or not user.IsChild(self.hwnd, target)
                or not (0 < pt.x < rect.right and 0 < pt.y < rect.bottom)):
            raise FarmStop("登录按钮不在游戏账号窗口内。")
        coord = pt.x | (pt.y << 16)
        user.PostMessageW(target, 0x200, 0, coord)
        time.sleep(.04)
        if not self.can_click():
            raise ActionInterrupted("已打开游戏，取消登录点击。")
        if stopped() or not user.IsChild(self.hwnd, target) or not user.PostMessageW(target, 0x201, 1, coord):
            raise FarmStop("未能发送登录操作。")
        time.sleep(.08)
        if not user.PostMessageW(target, 0x202, 0, coord):
            raise FarmStop("未能确认登录操作。")
