"""首次确认一次管理员权限，之后通过计划任务直接以管理员身份启动。

程序本体改为普通权限入口（asInvoker）：双击时先检查是否已经是管理员；
不是则查询/创建当前用户的 HighestAvailable 计划任务并用它拉起自己。
任务只在首次或程序位置变化后需要确认一次 UAC，之后双击不再询问。
"""
import ctypes
from ctypes import wintypes as wt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

TASK_PREFIX = "MorimensMAA-Admin"
TASK_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"
SHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/schtasks.exe"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SETUP_FLAG = "--install-admin-task"
MB_YESNO = 0x04
MB_ICONQUESTION = 0x20
MB_SETFOREGROUND = 0x10000
IDYES = 6


class Launch:
    """计划任务里的启动命令。"""

    def __init__(self, command, arguments="", directory=""):
        self.command = str(command)
        self.arguments = str(arguments)
        self.directory = str(directory)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def launch_spec(executable=None, argv=None, frozen=None):
    """当前程序的启动方式。打包版直接运行 EXE；源码用 pythonw 运行脚本。"""
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    executable = sys.executable if executable is None else executable
    argv = sys.argv if argv is None else argv
    if frozen:
        exe = Path(executable)
        return Launch(exe, "", str(exe.parent))
    script = Path(argv[0]).resolve()
    pythonw = Path(executable).with_name("pythonw.exe")
    runner = pythonw if pythonw.is_file() else Path(executable)
    return Launch(runner, subprocess.list2cmdline([str(script)]), str(script.parent))


def task_name(user=None, launch=None):
    user = user or os.environ.get("USERNAME", "")
    safe = "".join(c for c in user if c.isalnum() or c in "-_.")[:40] or "user"
    suffix = ""
    if launch is not None:
        # 正式版与测试版、或移动后的程序各自使用不同任务，互不覆盖。
        key = "\0".join((os.path.normcase(os.path.abspath(launch.command)),
                         launch.arguments.strip(),
                         os.path.normcase(os.path.abspath(launch.directory))))
        suffix = "-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]
    return f"{TASK_PREFIX}-{safe}{suffix}"


class _SidAndAttributes(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wt.DWORD)]


class _TokenUser(ctypes.Structure):
    _fields_ = [("User", _SidAndAttributes)]


def current_user_sid():
    """当前用户 SID，用作计划任务主体，避免依赖本地化用户名格式。"""
    advapi = ctypes.windll.advapi32
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = wt.HANDLE
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    advapi.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
    advapi.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                           wt.DWORD, ctypes.POINTER(wt.DWORD)]
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.LPWSTR)]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    token = wt.HANDLE()
    try:
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            return ""
        size = wt.DWORD()
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        if not size.value:
            return ""
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            return ""
        sid = ctypes.cast(buffer, ctypes.POINTER(_TokenUser)).contents.User.Sid
        text = wt.LPWSTR()
        if not sid or not advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            return ""
        try:
            return text.value or ""
        finally:
            kernel.LocalFree(text)
    except Exception:
        return ""
    finally:
        if token.value:
            kernel.CloseHandle(token)


def current_identity():
    """计划任务 UserId 使用 SID；取不到时退回用户名。"""
    return current_user_sid() or os.environ.get("USERNAME", "")


def build_task_xml(launch, user):
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="{TASK_NS}">
  <RegistrationInfo>
    <Description>忘却前夜maa小助手免确认管理员启动</Description>
  </RegistrationInfo>
  <Triggers />
  <Principals>
    <Principal id="Author">
      <UserId>{escape(user)}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>false</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(launch.command)}</Command>
      <Arguments>{escape(launch.arguments)}</Arguments>
      <WorkingDirectory>{escape(launch.directory)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _child(node, name):
    for item in list(node):
        if item.tag.rsplit("}", 1)[-1] == name:
            return item
    return None


def read_task(text):
    """解析导出的计划任务 XML；格式不符返回 None。"""
    if not text:
        return None
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        try:
            body = text.split("?>", 1)[1] if text.lstrip().startswith("<?xml") else text
            root = ET.fromstring(body.strip())
        except ET.ParseError:
            return None
    actions = _child(root, "Actions")
    exec_node = _child(actions, "Exec") if actions is not None else None
    if exec_node is None:
        return None
    principals = _child(root, "Principals")
    principal = _child(principals, "Principal") if principals is not None else None
    settings = _child(root, "Settings")
    action = _child(root, "Actions")

    def value(node, name):
        item = _child(node, name) if node is not None else None
        return (item.text or "").strip() if item is not None else ""

    return {
        "command": value(exec_node, "Command"),
        "arguments": value(exec_node, "Arguments"),
        "directory": value(exec_node, "WorkingDirectory"),
        "user": value(principal, "UserId"),
        "logon_type": value(principal, "LogonType"),
        "run_level": value(principal, "RunLevel"),
        "enabled": value(settings, "Enabled"),
        "context": action.get("Context", "") if action is not None else "",
    }


def _clean_path(value):
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        text = text[1:-1]
    return text


def _same_path(left, right):
    left, right = _clean_path(left), _clean_path(right)
    if not left or not right:
        return not left and not right
    return os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))


def _same_user(task_user, user):
    if not user or not task_user:
        return True
    left, right = task_user.lower(), user.lower()
    if left == right:
        return True
    # Windows 查询任务时可能把 SID 显示为 域\用户名。
    return os.environ.get("USERNAME") and left.rsplit("\\", 1)[-1] == os.environ["USERNAME"].lower()


def task_mismatch(task, launch, user):
    """返回任务与当前程序不一致的原因列表；空列表表示匹配。"""
    if not task:
        return ["找不到可解析的计划任务"]
    reasons = []
    if task["run_level"].lower() != "highestavailable":
        reasons.append(f"运行级别为 {task['run_level'] or '空'}，应为 HighestAvailable")
    if task["enabled"].lower() == "false":
        reasons.append("计划任务已禁用")
    if task["logon_type"] and task["logon_type"].lower() != "interactivetoken":
        reasons.append(f"登录类型为 {task['logon_type'] or '空'}，应为 InteractiveToken")
    if not _same_user(task["user"], user):
        reasons.append(f"用户为 {task['user'] or '空'}，应为 {user}")
    if not _same_path(task["command"], launch.command):
        reasons.append(f"命令为 {task['command']!r}，应为 {launch.command!r}")
    if task["arguments"].strip() != launch.arguments.strip():
        reasons.append(f"参数为 {task['arguments']!r}，应为 {launch.arguments!r}")
    if not _same_path(task["directory"], launch.directory):
        reasons.append(f"工作目录为 {task['directory']!r}，应为 {launch.directory!r}")
    return reasons


def task_matches(task, launch, user):
    if not task:
        return False
    return not task_mismatch(task, launch, user)


def decode_output(data):
    if not data:
        return ""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in data[:40]:
        return data.decode("utf-16", errors="replace")
    for encoding in ("utf-8-sig", "mbcs"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("mbcs", errors="replace")


def _run(args, timeout=15):
    try:
        return subprocess.run([str(a) for a in args], capture_output=True, timeout=timeout,
                              creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None


def query_task(name):
    result = _run([SHELL, "/Query", "/TN", name, "/XML"])
    if not result or result.returncode != 0:
        return None
    return decode_output(result.stdout)


def task_check(name, launch, user):
    """查询并核对计划任务，返回 (是否匹配, 失败原因)。"""
    raw = query_task(name)
    if not raw:
        return False, "查询计划任务失败或任务不存在"
    task = read_task(raw)
    if not task:
        return False, "计划任务 XML 无法解析"
    reasons = task_mismatch(task, launch, user)
    return (not reasons, "；".join(reasons))


def task_valid(name, launch, user):
    return task_check(name, launch, user)[0]


def _setup_log_path():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).with_name("admin_setup.log")
    return Path(sys.argv[0]).resolve().with_name("admin_setup.log")


def _write_setup_log(text):
    try:
        with open(_setup_log_path(), "a", encoding="utf-8") as stream:
            stream.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}\n")
    except (OSError, ValueError):
        pass


def _recent_setup_log(max_age=180):
    try:
        path = _setup_log_path()
        if time.time() - path.stat().st_mtime > max_age:
            return ""
        lines = path.read_text("utf-8").splitlines()
        return lines[-1].strip() if lines else ""
    except (OSError, ValueError):
        return ""


def _result_path():
    """本次提权辅助进程的结果文件，和 admin_setup.log 同目录。"""
    return _setup_log_path().with_name("admin_result.json")


def _write_result(path, data):
    try:
        path = Path(path)
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, path)
    except (OSError, TypeError, ValueError):
        pass


def _read_result(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _discard_result(path):
    try:
        Path(path).unlink()
    except OSError:
        pass


def install_task(name, launch, user):
    xml = build_task_xml(launch, user)
    path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-16", suffix=".xml", delete=False) as stream:
            stream.write(xml)
            path = stream.name
        result = _run([SHELL, "/Create", "/TN", name, "/XML", path, "/F"])
        if result and result.returncode == 0:
            _write_setup_log(f"创建计划任务成功：{name}")
            return True, ""
        if not result:
            detail = "无法运行 schtasks"
        else:
            output = " ".join(x for x in (decode_output(result.stderr).strip(),
                                           decode_output(result.stdout).strip()) if x)
            detail = f"rc={result.returncode} {output}".strip()
        _write_setup_log(f"创建计划任务失败：{name}；{detail}")
        return False, detail
    except OSError as exc:
        _write_setup_log(f"创建计划任务异常：{name}；{exc}")
        return False, str(exc)
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass


def run_task(name):
    result = _run([SHELL, "/Run", "/TN", name])
    return bool(result and result.returncode == 0)


class _ShellExecuteInfoW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("fMask", wt.ULONG),
        ("hwnd", wt.HWND),
        ("lpVerb", wt.LPCWSTR),
        ("lpFile", wt.LPCWSTR),
        ("lpParameters", wt.LPCWSTR),
        ("lpDirectory", wt.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", ctypes.c_void_p),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wt.LPCWSTR),
        ("hkeyClass", ctypes.c_void_p),
        ("dwHotKey", wt.DWORD),
        ("hIconOrMonitor", ctypes.c_void_p),
        ("hProcess", wt.HANDLE),
    ]


def request_install(launch):
    """以 UAC 提权启动辅助进程创建/更新计划任务。

    成功返回 (进程句柄, "")，用户取消或无法启动返回 (None, 原因)。
    调用方等待进程结束后再读取 admin_result.json 确认结果。
    """
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_ShellExecuteInfoW)]
        shell32.ShellExecuteExW.restype = wt.BOOL
        params = (launch.arguments + " " if launch.arguments else "") + SETUP_FLAG
        info = _ShellExecuteInfoW()
        info.cbSize = ctypes.sizeof(info)
        info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
        info.lpVerb = "runas"
        info.lpFile = launch.command
        info.lpParameters = params
        info.lpDirectory = launch.directory or None
        info.nShow = 0
        if not shell32.ShellExecuteExW(ctypes.byref(info)):
            error = ctypes.get_last_error()
            if error == 1223:
                return None, "已取消管理员授权"
            return None, f"无法弹出管理员确认（错误 {error}）"
        if not info.hProcess:
            return None, "未获得管理员任务创建进程"
        return info.hProcess, ""
    except Exception as exc:
        return None, f"无法启动管理员任务创建进程：{exc}"


def wait_process(handle, timeout_ms=180000):
    """等待提权辅助进程结束并关闭句柄，返回退出码；超时或失败返回 None。"""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    kernel.WaitForSingleObject.restype = wt.DWORD
    kernel.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
    kernel.GetExitCodeProcess.restype = wt.BOOL
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    kernel.CloseHandle.restype = wt.BOOL
    try:
        waited = kernel.WaitForSingleObject(handle, timeout_ms)
        code = None
        if waited == 0:
            value = wt.DWORD()
            if kernel.GetExitCodeProcess(handle, ctypes.byref(value)):
                code = int(value.value)
        return code
    except Exception:
        return None
    finally:
        try:
            kernel.CloseHandle(handle)
        except Exception:
            pass


def confirm_setup():
    text = ("首次使用需要管理员权限。\n\n"
            "点「是」后系统会弹出一次管理员确认，用来创建免确认的管理员启动任务；\n"
            "完成后本次和以后双击都会直接以管理员身份运行，不再询问。\n\n"
            "是否继续？")
    try:
        answer = ctypes.windll.user32.MessageBoxW(None, text, "忘却前夜maa小助手",
                                                  MB_YESNO | MB_ICONQUESTION | MB_SETFOREGROUND)
        return answer == IDYES
    except Exception:
        return False


def ensure_admin(report=None):
    """已提权返回 True；已转交给管理员实例返回 None；无法提权返回 False。

    report 为可选回调，接收失败原因，供界面日志排查。

    提权辅助进程负责创建计划任务并写 admin_result.json；这里等待进程结束后读取
    结果，再核对任务是否指向当前程序。不再用固定 60 秒盲等创建任务。
    """
    def note(text):
        if report is not None:
            try:
                report(text)
            except Exception:
                pass

    if is_admin():
        return True
    launch = launch_spec()
    name = task_name(launch=launch)
    user = current_identity()
    valid, problem = task_check(name, launch, user)
    if valid:
        if run_task(name):
            return None
        note("管理员任务已登记，但启动失败")
    if not confirm_setup():
        note("已取消首次管理员确认")
        return False
    result_path = _result_path()
    _discard_result(result_path)
    handle, error = request_install(launch)
    if handle is None:
        note(error or "管理员授权被取消或无法弹出")
        return False
    exit_code = wait_process(handle)
    data = _read_result(result_path)
    if data is not None and data.get("task") in (None, name):
        _discard_result(result_path)
        if not data.get("ok"):
            detail = str(data.get("error") or "未知错误")
            note(f"管理员任务创建失败：{detail}")
            _write_setup_log(f"管理员任务创建失败：{name}；{detail}")
            return False
        valid, problem = task_check(name, launch, user)
        if not valid:
            # 计划任务刚登记，给查询一点传播时间。
            for _ in range(5):
                time.sleep(0.2)
                valid, problem = task_check(name, launch, user)
                if valid:
                    break
        if not valid:
            detail = problem or "任务不匹配"
            note(f"管理员任务已创建但校验不通过：{detail}")
            _write_setup_log(f"管理员任务校验不通过：{name}；{detail}")
            return False
        if run_task(name):
            return None
        note("管理员任务已创建，但启动失败")
        return False
    # 结果文件缺失时仍核对系统里是否已经有可用任务。
    valid, problem = task_check(name, launch, user)
    if valid:
        if run_task(name):
            return None
        note("管理员任务已登记，但启动失败")
        return False
    if exit_code is None:
        note("等待管理员任务创建进程超时")
    elif exit_code == 0:
        note("管理员任务创建进程结束，但未找到结果且任务不存在")
    else:
        note(f"管理员任务创建失败（退出码 {exit_code}）")
    detail = _recent_setup_log()
    if detail:
        note(detail)
    if problem:
        note(problem)
    return False


def install_from_cli():
    """提权后的辅助进程：登记计划任务、写入结果文件，随后退出。"""
    launch = launch_spec()
    name = task_name(launch=launch)
    user = current_identity()
    try:
        ok, error = install_task(name, launch, user)
    except Exception as exc:
        ok, error = False, str(exc)
    _write_result(_result_path(), {"task": name, "ok": bool(ok), "error": error})
    detail = f"；{error}" if error else ""
    _write_setup_log(f"管理员任务登记{'成功' if ok else '失败'}：{name}{detail}")
    return 0 if ok else 1
