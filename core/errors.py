class FarmStop(RuntimeError):
    """停止点击并提醒用户检查现场。"""


class UpdateNeeded(FarmStop):
    """识别到游戏更新提示，交给恢复流程按授权处理。"""


class InputWaitTimeout(FarmStop):
    """等待用户输入结束已超时，直接留图停止，不启动游戏恢复。"""


class ActionInterrupted(FarmStop):
    """用户操作或等待期间画面变化，需要重新核对才能继续。"""
