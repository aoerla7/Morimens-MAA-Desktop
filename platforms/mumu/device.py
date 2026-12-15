import cv2
import json
import numpy as np
import os
import re
import subprocess
import sys
import time
from core.errors import (
    MuMuActionInterrupted,
    MuMuAndroidRecoveryTimeout,
    MuMuOffline,
    MuMuStop,
    MuMuTransportError,
)
from pathlib import Path


GAME_PACKAGE = "com.qookkagames.z1.gw.hk"

ADB_OFFLINE_WAIT = 3
ADB_RECONNECT_CHECKS = 4

def validate_mumu_root(value):
    """接受安装目录、其上级 MuMu 文件夹，或 nx_main 工具目录。"""
    if not isinstance(value, (str, os.PathLike)) or not value:
        return None
    candidate = Path(os.path.expandvars(str(value).strip().strip('"')))
    if not candidate.is_absolute():
        return None
    if candidate.name.casefold() == "nx_main":
        candidate = candidate.parent
    try:
        for path in (candidate, *sorted(candidate.glob("MuMuPlayer*"))):
            tools_dir = path / "nx_main"
            if (tools_dir / "adb.exe").is_file() and (tools_dir / "MuMuManager.exe").is_file():
                return path.resolve()
    except (OSError, ValueError):
        pass
    return None


def registered_mumu_paths():
    if sys.platform != "win32":
        return
    import winreg

    uninstall = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"

    def value(key, name):
        try:
            result, _ = winreg.QueryValueEx(key, name)
            return result if isinstance(result, str) else ""
        except OSError:
            return ""

    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            access = winreg.KEY_READ | view
            try:
                with winreg.OpenKey(hive, uninstall, 0, access) as entries:
                    for index in range(winreg.QueryInfoKey(entries)[0]):
                        try:
                            name = winreg.EnumKey(entries, index)
                            with winreg.OpenKey(entries, name, 0, access) as entry:
                                title = value(entry, "DisplayName").casefold()
                                if "mumu" not in title and "木木模拟器" not in title:
                                    continue
                                yield value(entry, "InstallLocation")
                                icon = re.match(r'^"?(.+?\.exe)(?=[",]|$)',
                                                value(entry, "DisplayIcon").strip(), re.IGNORECASE)
                                if icon:
                                    parent = Path(os.path.expandvars(icon[1])).parent
                                    yield parent
                                    yield parent.parent
                        except OSError:
                            continue
            except OSError:
                continue


def find_mumu_root(saved_root=None):
    for candidate in (os.environ.get("MORIMENS_MUMU_ROOT"), saved_root):
        if root := validate_mumu_root(candidate):
            return root
    for candidate in registered_mumu_paths():
        if root := validate_mumu_root(candidate):
            return root
    for name in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if base := os.environ.get(name):
            base = Path(base)
            netease = base / "Netease"
            for candidate in (base / "MuMu", netease / "MuMu", netease, base):
                if root := validate_mumu_root(candidate):
                    return root
    return None


class MuMuADB:
    def __init__(self, root=None, *, log=None, on_offline=None):
        root = find_mumu_root() if root is None else validate_mumu_root(root)
        if root is None:
            raise MuMuStop("找不到 MuMu 管理工具。请指定包含 nx_main 的 MuMu 安装目录。")
        self.adb = root / "nx_main" / "adb.exe"
        manager = self.adb.with_name("MuMuManager.exe")
        try:
            info = json.loads(self._run([manager, "info", "-v", "all"], timeout=5))
            candidates = [i for i in info.values() if i.get("is_android_started")]
        except (ValueError, AttributeError) as error:
            raise MuMuStop("无法读取 MuMu 实例列表。请检查模拟器是否已启动。") from error
        if len(candidates) != 1:
            raise MuMuStop(f"当前有 {len(candidates)} 台正在运行的 MuMu。请只保留要挂机的一台。")
        target = candidates[0]
        port = target.get("adb_port")
        if target.get("adb_host_ip") != "127.0.0.1" or type(port) is not int or not 1 <= port <= 65535:
            raise MuMuStop("MuMu 没有提供有效的本机 ADB 地址。")
        self.serial = f"127.0.0.1:{port}"
        self.index = target.get("index", "?")
        self.identity = (target.get("pid"), target.get("created_timestamp"))
        self.manager = manager
        self.log = log
        self.on_offline = on_offline
        self.connection_revision = 0
        try:
            self._run([self.adb, "connect", self.serial], timeout=5)
        except MuMuOffline:
            self._repair_link()
        else:
            if not self._device_online():
                self._repair_link()

    @staticmethod
    def _run(args, timeout=4):
        operation = " ".join((Path(args[0]).name, *(str(arg) for arg in args[1:])))
        try:
            result = subprocess.run([str(x) for x in args], capture_output=True, check=True,
                                    timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired as error:
            raise MuMuTransportError(f"MuMu 命令超时（{operation}，{timeout:g} 秒）。") from error
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or b"").decode("utf-8", errors="replace").strip()
            if re.search(r"\bdevice(?:\s+['\"][^'\"]+['\"])?\s+offline\b", detail, re.IGNORECASE):
                raise MuMuOffline(f"MuMu ADB 设备离线（{detail[:180]}）。") from error
            if re.search(r"(?:^|\n)(?:error:\s*)?(?:closed|connection reset(?: by peer)?)\s*$",
                         detail, re.IGNORECASE):
                raise MuMuTransportError(f"MuMu 连接中断（{operation}：{detail[:180]}）。") from error
            raise MuMuStop(f"MuMu ADB 操作失败（{detail[:180] or error.returncode}），请检查模拟器。") from error
        except OSError as error:
            raise MuMuStop(f"无法运行 MuMu ADB（{error}）。") from error
        return result.stdout

    def _target_command(self, *args, timeout=4):
        return self._run([self.adb, "-s", self.serial, *args], timeout=timeout)

    @staticmethod
    def _missing_device(error):
        detail = str(error).lower()
        return "device" in detail and any(text in detail for text in ("not found", "no devices", "no such device"))

    def _device_online(self, *, timeout=4):
        try:
            return self._target_command("get-state", timeout=timeout).strip() == b"device"
        except MuMuOffline:
            return False
        except MuMuStop as error:
            if self._missing_device(error):
                return False
            raise

    def _repair_link(self):
        self.connection_revision += 1
        if self.log:
            self.log(f"状态=ADB 离线，判定依据={self.serial} 连接未就绪，动作=等待 {ADB_OFFLINE_WAIT} 秒复查。")
        if self.on_offline:
            self.on_offline()
        time.sleep(ADB_OFFLINE_WAIT)
        self.assert_instance()
        if not self._device_online():
            if self.log:
                self.log(f"状态=ADB 离线，判定依据=等待后仍未在线，动作=仅重连 {self.serial}。")
            try:
                self._run([self.adb, "disconnect", self.serial], timeout=5)
            except MuMuStop as error:
                if not self._missing_device(error):
                    raise
            self._run([self.adb, "connect", self.serial], timeout=5)
            for check in range(ADB_RECONNECT_CHECKS):
                if check:
                    time.sleep(1)
                self.assert_instance()
                if self._device_online():
                    break
            else:
                raise MuMuOffline(f"MuMu ADB（{self.serial}）重连后仍离线，请检查模拟器。")
        if self.log:
            self.log(f"状态=ADB 已在线，判定依据={self.serial} 状态复查通过，动作=重新识别画面。")

    def command(self, *args):
        try:
            return self._target_command(*args)
        except MuMuOffline:
            self._repair_link()
            # 只重试读取。有副作用的命令需要根据新画面重新决定。
            if (args[:2] in (("shell", "dumpsys"), ("shell", "ps"), ("exec-out", "screencap"))
                    or args[:4] == ("shell", "cmd", "package", "resolve-activity")):
                return self._target_command(*args)
            raise MuMuActionInterrupted("ADB 已恢复，操作需要重新核对画面。") from None

    def foreground_component(self):
        data = self.command("shell", "dumpsys", "activity", "activities")
        return self._read_foreground(data)

    @staticmethod
    def _read_foreground(data, *, required=True):
        text = data.decode("utf-8", errors="replace")
        resumed = [line for line in text.splitlines() if "topResumedActivity" in line]
        if not resumed and required:
            raise MuMuStop("ADB 未返回可核对的前台 Activity。")
        for line in resumed:
            for token in line.split():
                if "/" in token and "." in token.partition("/")[0]:
                    return token
        return None

    def foreground_game(self):
        component = self.foreground_component()
        return component if component and component.startswith(f"{GAME_PACKAGE}/") else None

    def launch_component(self):
        """从设备自身解析游戏启动入口，不硬编码 Activity。"""
        text = self.command("shell", "cmd", "package", "resolve-activity", "--brief",
                            GAME_PACKAGE).decode("utf-8", errors="replace")
        for line in reversed(text.splitlines()):
            line = line.strip()
            if "/" in line and line.startswith(f"{GAME_PACKAGE}/"):
                return line
        return None

    def bring_to_front(self):
        """进程仍在但不在前台时，用解析出的入口把游戏拉回前台。"""
        component = self.launch_component()
        if not component:
            raise MuMuStop("无法解析《忘却前夜》的启动入口，停止自动拉回。")
        self.assert_instance()
        self.command("shell", "am", "start", "-n", component)
        return component

    def game_process_running(self):
        lines = self.command("shell", "ps", "-A", "-o", "NAME").decode("utf-8", errors="replace").split()
        if len(lines) < 2 or lines[0] != "NAME":
            raise MuMuStop("ADB 未返回可核对的安卓进程列表。")
        return GAME_PACKAGE in lines[1:]

    def assert_game(self):
        if not self.foreground_game():
            raise MuMuStop("《忘却前夜》已离开 MuMu 前台。请检查是否更新、退出或切到其他应用。")

    def screenshot(self):
        self.assert_instance()
        self.assert_game()
        return self.android_screenshot()

    def android_screenshot(self):
        data = self.command("exec-out", "screencap", "-p")
        return self._decode_screenshot(data)

    @staticmethod
    def _decode_screenshot(data):
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise MuMuStop("MuMu 没有返回 PNG 画面。")
        frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            raise MuMuStop("MuMu 截图损坏，请检查模拟器。")
        return frame

    def assert_instance(self, *, allow_booting=False, timeout=4):
        if allow_booting and None in self.identity:
            raise MuMuStop("无法确认还是原来的 MuMu 实例，保留现场。")
        try:
            instances = json.loads(self._run([self.manager, "info", "-v", "all"], timeout=timeout))
            target = instances.get(str(self.index))
        except (AttributeError, ValueError) as error:
            raise MuMuStop("无法复核 MuMu 实例。") from error
        if not isinstance(target, dict) or (target.get("pid"), target.get("created_timestamp")) != self.identity:
            raise MuMuStop("MuMu 实例已重启或端口已变，请重新开始。")
        host, port = target.get("adb_host_ip"), target.get("adb_port")
        valid_endpoint = bool(host) and type(port) is int and 1 <= port <= 65535
        if (valid_endpoint and f"{host}:{port}" != self.serial
                or not valid_endpoint and target.get("is_android_started")):
            raise MuMuStop("MuMu 实例已重启或端口已变，请重新开始。")
        if not target.get("is_android_started"):
            if allow_booting:
                return False
            raise MuMuTransportError("同一 MuMu 实例的安卓系统尚未就绪。")
        return True

    @staticmethod
    def recovery_command_timeout(deadline, limit=4):
        left = deadline - time.monotonic()
        if left <= 0:
            raise MuMuAndroidRecoveryTimeout("等待安卓恢复超时，保留现场。")
        return min(left, limit)

    def android_recovery_probe(self, deadline):
        timeout = self.recovery_command_timeout
        if not self.assert_instance(allow_booting=True, timeout=timeout(deadline)):
            return None, None
        if not self._device_online(timeout=timeout(deadline)):
            raise MuMuOffline(f"MuMu ADB（{self.serial}）尚未在线。")
        data = self._target_command("exec-out", "screencap", "-p", timeout=timeout(deadline))
        if not data:
            return None, None
        frame = self._decode_screenshot(data)
        if not np.any(frame):
            return None, frame
        data = self._target_command("shell", "dumpsys", "activity", "activities",
                                    timeout=timeout(deadline))
        return self._read_foreground(data, required=False), frame

    def reconnect_during_recovery(self, deadline):
        timeout = self.recovery_command_timeout
        if not self.assert_instance(allow_booting=True, timeout=timeout(deadline)):
            return False
        self.connection_revision += 1
        if self.log:
            self.log(f"状态=等待安卓恢复，动作=仅重连当前 MuMu 端口 {self.serial}。")
        for action in ("disconnect", "connect"):
            try:
                self._run([self.adb, action, self.serial], timeout=timeout(deadline, 5))
            except MuMuAndroidRecoveryTimeout:
                raise
            except MuMuStop as error:
                if self.log:
                    self.log(f"状态=等待安卓恢复，判定依据={error}，动作=继续复查。")
        return True

    def tap(self, x, y, stopped):
        revision = self.connection_revision
        self.assert_instance()
        self.assert_game()
        if stopped():
            return False
        if revision != self.connection_revision:
            raise MuMuActionInterrupted("ADB 已恢复，点击前需要重新核对画面。")
        self.command("shell", "input", "tap", x, y)
        return True
