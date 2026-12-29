import cv2
import time
from core.humanize import action_delay, click_point, interruptible_wait
from core.errors import ActionInterrupted, FarmStop
from core.catalog import TULU
from core.navigation import MATCH_THRESHOLD, Navigation
from farm_core import FarmWorker
from paths import STEAM_TEMPLATES as TEMPLATES
from platforms.steam.device import CLIENT_STEAM, CLIENT_TW


# 主界面两个常驻按钮：密境课室、弥萨格商店。1080P 原生截图比 720P 采样的模板更锐利，
# 直接匹配密境课室只有 0.927，双方轻度模糊后复核，并要求两个按钮同时命中。
LOBBY_AREA = (1300, 820, 1560, 960)
SHOP_AREA = (1570, 800, 1870, 970)
# 登录页右栏：Steam 版只有 公告、修复 两项；台服版有 公告、协议、修复、客服、用户中心、
# 设置、退出 七项，修复排第三、位置更低，不能沿用 Steam 版的搜索区域和图标坐标。
LOGIN_NOTICE_AREA = (1800, 70, 1920, 225)
LOGIN_REPAIR_AREA = (1800, 210, 1920, 360)
TW_LOGIN_REPAIR_AREA = (1800, 350, 1920, 480)
LOGIN_ENTER_AREA = (790, 890, 1128, 1004)
LOGIN_ICON_TOPS = {
    CLIENT_STEAM: (("login_notice", 33, 29, 132), ("login_repair", 39, 26, 263)),
    CLIENT_TW: (("login_notice", 33, 29, 132), ("login_repair", 39, 26, 398)),
}
LOGIN_COLUMN_HEIGHT = {CLIENT_STEAM: 360, CLIENT_TW: 480}


class SteamStartup(Navigation):
    paced_navigation = False

    def open_stage(self, *, paced=False):
        self.paced_navigation = paced
        try:
            super().open_stage()
        finally:
            self.paced_navigation = False

    def prepare_entry(self, start):
        if start == "游戏登录页":
            raise FarmStop("客户端尚未进入游戏主界面。")
        return start

    def __init__(self, worker):
        super().__init__(worker.device, worker.log, ready=lambda: not worker.hard_stop and worker.wait_if_paused(),
                         activity=worker.activity or TULU, stage=worker.stage, recognize_farm=worker._recognize_checked)
        self.worker = worker
        self.active_time = worker.active_time
        self.guard = self.retry_navigation = None
        for name in ("lobby", "lobby_right", "login_notice", "login_repair",
                     "login_notice_tight", "login_repair_tight", "login_enter_tight",
                     "web_logo", "web_modes", "web_login"):
            self.templates[name] = FarmWorker._imread(TEMPLATES / (name + ".png"))

    def soft_match(self, frame, name, area):
        """双方轻度模糊后比较，抵消 720P 模板与 1080P 原生截图的锐度差。"""
        template = self.templates[name]
        left, top, right, bottom = area
        part = frame[top:bottom, left:right]
        if template.shape[0] > part.shape[0] or template.shape[1] > part.shape[1]:
            return 0.0, None
        scores = cv2.matchTemplate(cv2.GaussianBlur(part, (5, 5), 0),
                                   cv2.GaussianBlur(template, (5, 5), 0), cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        return score, (left + x + template.shape[1] // 2, top + y + template.shape[0] // 2)

    def locate(self, frame, name, area=None, *, low_resolution=True):
        point = super().locate(frame, name, area, low_resolution=low_resolution)
        if name != "lobby":
            return point
        native = self.device.size == (1920, 1080)
        if point is None:
            if not native:
                return None
            score, point = self.soft_match(frame, "lobby", LOBBY_AREA)
            if score < MATCH_THRESHOLD:
                return None
        # 所有主界面入口使用同一对按钮，避免后续又用普通匹配否决模糊复核。
        if super().locate(frame, "lobby_right", SHOP_AREA, low_resolution=True):
            return point
        if native and self.soft_match(frame, "lobby_right", SHOP_AREA)[0] >= MATCH_THRESHOLD:
            return point
        return None

    def capture(self):
        self.last_frame = self.worker._shot()
        self.last_raw_frame = self.worker.last_frame
        self.frame_view = self.worker.frame_view
        return self.last_frame

    def stopped(self):
        return self.worker.hard_stop or self.worker.pause or self.worker.update_expired()

    def wait_for(self, state, identify, timeout=None, *, update_deadline=None):
        # 只在下一页仍未出现、上一按钮连续两帧仍位于原处时补点。
        retry, self.retry_navigation = self.retry_navigation, None
        attempts = matches = 0
        due = self.active_time() + 3

        def probe(frame):
            nonlocal attempts, matches, due
            result = identify(frame)
            if result is not None or not retry or attempts >= 2 or self.active_time() < due:
                matches = 0
                return result
            guard, point = retry
            matches = matches + 1 if guard(frame) else 0
            if matches >= 2:
                matches = 0
                self.worker.save_screen("navigation_retry", try_capture=False)
                if self.send_checked(guard, point):
                    attempts += 1
                    self.log(f"等待「{state}」仍在原界面，复核后补点 {point}（{attempts}/2）")
                due = self.active_time() + 3
            return None

        expected = super().wait_for(state, probe, timeout, update_deadline=update_deadline)
        self.guard = lambda frame: identify(frame) == expected
        return expected

    def send_checked(self, guard, point=None, swipe=None, *, button=None):
        deadline = self.active_time() + 30
        while not self.worker.update_expired() and self.ready() and self.active_time() < deadline:
            try:
                if not self.worker.wait_mouse(self.stopped, guard):
                    return False
                if not guard(self.capture()):
                    return False
                if swipe:
                    self.device.swipe(self.frame_view.point(*swipe[:2]),
                                      self.frame_view.point(*swipe[2:]), self.stopped)
                    return True
                target = click_point(button, point) if button is not None else point
                return self.device.tap(*self.frame_view.point(*target), self.stopped)
            except ActionInterrupted:
                continue
        raise FarmStop("客户端导航已停止或鼠标持续忙碌，未执行操作。")

    def click(self, point, game=True, *, button=None):
        if self.paced_navigation:
            started = self.active_time()
            if not interruptible_wait(action_delay(), self.worker.pacing_ready):
                raise FarmStop("客户端导航已停止。")
            if self.recovery_deadline is not None:
                self.recovery_deadline += self.active_time() - started
        if not self.paced_navigation:
            button = None
        if not game or not self.guard or not self.send_checked(self.guard, point, button=button):
            raise FarmStop("客户端导航画面已变化或已停止。")
        if self.state not in ("游戏登录页", "继续上一场战斗提示"):
            self.retry_navigation = self.guard, point
        self.log(f"状态={self.state}，连续确认后点击 {point}")
        time.sleep(.65)

    def swipe(self, coordinates):
        if not self.guard or not self.send_checked(self.guard, swipe=coordinates):
            raise FarmStop("列表画面已变化或已停止。")
        self.log(f"状态={self.state}，客户端滑动 {coordinates}")
        time.sleep(1)

    def game_in_foreground(self):
        # 截图已绑定特定 Steam 窗口，不要求它成为桌面前台。
        return self.device.alive()

    def _login_layout(self):
        # 每次识别时读取当前客户端版本：重连后 worker.client 可能已更新。
        return CLIENT_TW if self.worker.client == CLIENT_TW else CLIENT_STEAM

    def game_login_button(self, frame):
        point = self._match_login_button(frame)
        if point is not None or self.device.size != (1920, 1080):
            return point
        # 按原 Steam 模板的 720p 采样方式复核右栏。只取图标中心，避开动态背景。
        layout = self._login_layout()
        height = LOGIN_COLUMN_HEIGHT[layout]
        strip = cv2.resize(frame[:height, 1800:], (80, height * 2 // 3), interpolation=cv2.INTER_AREA)
        strip = cv2.cvtColor(cv2.resize(strip, (120, height)), cv2.COLOR_BGR2GRAY)
        for name, x, y, top in LOGIN_ICON_TOPS[layout]:
            icon = self.templates[name][y-18:y+18, x-18:x+18]
            gray = cv2.cvtColor(icon, cv2.COLOR_BGR2GRAY)
            scores = cv2.matchTemplate(strip[top-30:top+30, 28:88], gray, cv2.TM_CCOEFF_NORMED)
            if cv2.minMaxLoc(scores)[1] < MATCH_THRESHOLD:
                return None
        point = self.locate(frame, "enter_university", LOGIN_ENTER_AREA)
        if point is not None:
            return point
        label = cv2.cvtColor(self.templates["enter_university"][6:-6, 14:-14], cv2.COLOR_BGR2GRAY)
        left, top, right, bottom = LOGIN_ENTER_AREA
        area = cv2.cvtColor(frame[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
        scores = cv2.matchTemplate(area, label, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score >= MATCH_THRESHOLD:
            return left + x + label.shape[1] // 2, top + y + label.shape[0] // 2

    def _match_login_button(self, frame):
        # 登录页背景随动画明暗变化，保留原模板，并用不含大块背景的图标复核。
        def find(name, compact, area):
            return self.locate(frame, name, area) or self.locate(frame, compact, area)

        layout = self._login_layout()
        repair_area = TW_LOGIN_REPAIR_AREA if layout == CLIENT_TW else LOGIN_REPAIR_AREA
        if (find("login_notice", "login_notice_tight", LOGIN_NOTICE_AREA)
                and find("login_repair", "login_repair_tight", repair_area)):
            return find("enter_university", "login_enter_tight", LOGIN_ENTER_AREA)
        return None

    def web_button(self, frame):
        if (self.locate(frame, "web_logo", (740, 320, 1180, 490))
                and self.locate(frame, "web_modes", (770, 635, 1150, 728))):
            return self.locate(frame, "web_login", (805, 566, 1115, 665))

    def screen_state(self, frame, *, update_detected=None):
        if self.web_button(frame):
            return "已选账号登录"
        if not self.game_in_foreground():
            return None
        return self.game_screen(frame, update_detected=update_detected)

    def enter_game(self, timeout=120):
        self.guard = self.retry_navigation = None
        deadline = self.active_time() + timeout
        attempts = {"游戏登录页": 0, "已选账号登录": 0}
        previous = None
        last_action = -6
        while self.active_time() < deadline and self.ready():
            frame = self.capture()
            phase = self.screen_state(frame)
            if not phase or previous != phase:
                previous = phase
                time.sleep(.5)
                continue
            if phase not in attempts:
                return phase
            if self.active_time() - last_action < 6:
                time.sleep(.6)
                continue
            if attempts[phase] >= 3:
                raise FarmStop("登录未推进，请确认加速器、网络和游戏账号。")
            self.state = phase
            if phase == "已选账号登录":
                try:
                    if not self.worker.wait_mouse(self.stopped, self.web_button):
                        continue
                    button = self.web_button(self.capture())
                    if not button:
                        continue
                    self.device.login_webview(*self.frame_view.point(*button), self.stopped)
                except ActionInterrupted:
                    continue
                self.log("已确认内嵌账号页，点击当前账号登录。")
            else:
                point = self.game_login_button(frame)
                self.guard = lambda fresh: self.game_login_button(fresh) == point
                self.click(point)
            attempts[phase] += 1
            last_action = self.active_time()
            previous = None
        raise FarmStop("等待客户端登录或可识别画面超时，或收到停止指令。")
