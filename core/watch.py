import cv2
from prebattle_notice import read_notice


class BattleWatch:
    """只在战斗画面无法辨认时检查。不同帧连续确认，绝不代点网络弹窗。"""

    def __init__(self):
        self.next_check = self.next_ocr = 0
        self.previous = self.still_since = self.reason = None
        self.reported = False

    def check(self, worker, frame, now):
        if now < self.next_check:
            return
        self.next_check = now + 5
        sample = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA)
        if self.previous is None or cv2.absdiff(sample, self.previous).mean() > .5:
            self.still_since = now
            self.reported = False
        elif not self.reported and now - self.still_since >= 90:
            self.reported = True
            worker.log("状态=战斗中，画面约90秒无明显变化，留图并继续复核。")
            worker.save_screen("battle_still", try_capture=False)
        self.previous = sample
        reason = None
        if worker.startup and worker.startup.game_login_button(frame):
            reason = "返回游戏登录页"
        elif now >= self.next_ocr:
            text = read_notice(frame)
            if any(word in text for word in (
                    "网络连接失败", "网络连接异常", "网络连接中断", "网络连接已断开",
                    "与服务器断开连接", "服务器连接中断", "连接服务器失败", "登录已失效",
                    "網路連線異常", "網路連線失敗", "與伺服器連線中斷", "連線已中斷")):
                reason = "网络连接异常或登录失效"
            self.next_ocr = now + (5 if reason else 30)
        if reason and reason == self.reason:
            return reason
        self.reason = reason
