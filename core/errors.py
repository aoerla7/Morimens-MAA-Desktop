class FarmStop(RuntimeError):
    """停止点击并提醒用户检查现场。"""


class UpdateNeeded(FarmStop):
    """识别到游戏更新提示，交给恢复流程按授权处理。"""


class InputWaitTimeout(FarmStop):
    """等待用户输入结束已超时，直接留图停止，不启动游戏恢复。"""


class DeviceOffline(FarmStop):
    """ADB 报告当前设备离线。"""


class ActionInterrupted(FarmStop):
    """连接已恢复，画面变化前不得重发动作。"""


class MuMuTransportError(FarmStop):
    """同一实例暂时无法响应命令，或安卓系统尚在启动。"""


class DeviceRecoveryTimeout(FarmStop):
    """同一实例在短时恢复窗口内仍未就绪。"""

# 旧入口继续捕获同一种异常。
MuMuStop = FarmStop
MuMuActionInterrupted = ActionInterrupted
MuMuOffline = DeviceOffline
MuMuAndroidRecoveryTimeout = DeviceRecoveryTimeout
