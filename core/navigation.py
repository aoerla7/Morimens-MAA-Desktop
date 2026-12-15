import cv2
import time
from core.catalog import ACTIVITIES, Activity, PACK_ERRORS, PACKS, TULU, XINGHAI
from core.errors import FarmStop, UpdateNeeded
from datetime import datetime
from farm_core import DBG, FarmWorker
from recognition.battle import UpdatePrompt
from recognition.screen import MODE_TEMPLATES, REF_H, REF_W


MATCH_THRESHOLD = .93
LOBBY_ACTIVITY_POINT = (230, 720)
FARM_PAGES = {
    "s1_zhuzhan": "编队页",
    "s4_diaocha": "编队页",
    "covenant_confirm": "密契调查确认",
    "s2_xuanze_header": "助战页",
    "s3_shangchang": "助战页",
    "s4b_choice": "选卡页",
    "s6_wancheng": "结算页",
    "s7_tiaozhan": "挑战页",
    "revive_cancel": "复活确认",
    "defeat_retry": "调查失败",
    "failure_exit": "调查终止",
}


class Navigation:
    def __init__(self, device, log, ready=None, can_click=None, *, activity=TULU, stage=2,
                 recognize_farm=None):
        if not 1 <= stage <= len(activity.stages):
            raise FarmStop("当前活动没有所选关卡。")
        self.device = device
        self.log = log
        self.ready = ready
        self.can_click = can_click
        self.templates = {}
        self.update_prompt = UpdatePrompt()
        self.last_frame = None
        self.last_raw_frame = None
        self.frame_view = None
        self.frame_connection_revision = None
        self.state = "安卓桌面"
        self.activity = activity
        self.pages = None
        if activity.name in PACKS:
            try:
                from activity_ocr import ActivityPages
                self.pages = ActivityPages(PACKS[activity.name], log)
            except Exception as error:
                raise FarmStop(f"活动文字识别加载失败，请检查 models/ocr 文件夹。{error}") from error
        self.set_target_stage(stage)
        self.map_verified = False
        self.recovery_deadline = None
        self.recognize_farm = recognize_farm

    def set_target_stage(self, stage):
        self.stage = stage
        self.target = self.activity.target_name(stage)

    def locate(self, frame, name, area=None, *, low_resolution=False, scale=1.0):
        if name not in self.templates:
            path = MODE_TEMPLATES / f"startup_{name}.png"
            self.templates[name] = FarmWorker._imread(path)
        template = self.templates[name]
        if scale != 1.0:
            key = (name, scale)
            if key not in self.templates:
                self.templates[key] = cv2.resize(
                    template, None, fx=scale, fy=scale,
                    interpolation=cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR,
                )
            template = self.templates[key]
        left = top = 0
        if area is not None:
            left, top, right, bottom = area
            frame = frame[top:bottom, left:right]
        height, width = template.shape[:2]
        if height > frame.shape[0] or width > frame.shape[1]:
            return None
        scores = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < MATCH_THRESHOLD and low_resolution:
            key = (name, scale, "720p")
            if key not in self.templates:
                # 模拟 720p 截图缩放回模板尺寸时丢失的细节，保留原匹配阈值。
                small = cv2.resize(template, (round(width * 2 / 3), round(height * 2 / 3)),
                                   interpolation=cv2.INTER_AREA)
                self.templates[key] = cv2.resize(small, (width, height), interpolation=cv2.INTER_LINEAR)
            scores = cv2.matchTemplate(frame, self.templates[key], cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score >= MATCH_THRESHOLD:
            return left + x + width // 2, top + y + height // 2
        return None

    def activity_match(self, frame, name, area):
        return self.locate(frame, self.activity.template_prefix + name, area)

    def wait_for(self, state, identify, timeout=None, *, update_deadline=None):
        clock = getattr(self, 'active_time', time.monotonic)
        self.state = state
        deadline = update_deadline if update_deadline is not None else clock() + timeout
        previous = None
        while clock() < deadline:
            if self.recovery_deadline is not None and clock() >= self.recovery_deadline:
                raise FarmStop("本次恢复超过 20 分钟，保存现场并停止。")
            if self.ready is not None:
                checked_at = clock()
                if not self.ready():
                    raise FarmStop("启动流程已停止。")
                if update_deadline is None:
                    deadline += clock() - checked_at
            if update_deadline is not None and clock() >= update_deadline:
                break
            if self.recovery_deadline is not None and clock() >= self.recovery_deadline:
                raise FarmStop("本次恢复超过 20 分钟，保存现场并停止。")
            result = identify(self.capture())
            if update_deadline is not None and clock() >= update_deadline:
                break
            if result is not None and result == previous:
                return result
            previous = result
            time.sleep(.6)
        if update_deadline is not None:
            raise FarmStop("资源更新等待超时，未能进入大学，保存现场并停止。")
        raise FarmStop(f"等待「{state}」超时。")

    def battle_resume_button(self, frame):
        if not self.game_in_foreground():
            return None
        if self.update_prompt.matches(frame):
            raise UpdateNeeded("识别到游戏更新提示。")
        return self.resume_point(frame)

    def resume_point(self, frame):
        if not (self.locate(frame, "resume_title", (385, 285, 1535, 560))
                and self.locate(frame, "resume_body", (380, 420, 1540, 750))):
            return None
        return self.locate(frame, "resume_right", (935, 610, 1520, 912))

    def continue_previous_battle(self):
        point = self.wait_for("继续上一场战斗提示", self.battle_resume_button, 90)
        self.log(f"已核对续战提示。截图：{self.save('resume_prompt', self.last_raw_frame)}")
        if self.battle_resume_button(self.capture()) != point:
            raise FarmStop("续战提示已变化，停止点击。")
        self.click(point, game=True)

        def battle_ready(frame):
            if frame.shape[:2] != (REF_H, REF_W) or not self.game_in_foreground():
                return None
            if self.update_prompt.matches(frame):
                raise UpdateNeeded("续战时识别到游戏更新提示。")
            state, _ = self.recognize_farm(frame)
            if state in ("battle_on", "battle_off", "s6_wancheng",
                         "revive_cancel", "defeat_retry", "failure_exit"):
                return state
            return None

        resumed = self.wait_for("续战后的 AUTO 或结算画面", battle_ready, 120)
        self.log(f"已恢复同一局，画面={resumed}。截图：{self.save('battle_resumed', self.last_raw_frame)}")
        return resumed

    def farm_dialog(self, frame):
        title_area = (780, 270, 1140, 360)
        if self.locate(frame, "covenant_title", title_area, low_resolution=True):
            # 不截取会随助战变化的角色名，只核对固定提示、问句和右侧确认。
            if (self.locate(frame, "covenant_effect", (375, 395, 1550, 530), low_resolution=True)
                    and self.locate(frame, "covenant_question", (735, 495, 1185, 630), low_resolution=True)):
                point = self.locate(frame, "covenant_confirm", (1090, 690, 1390, 789), low_resolution=True)
                if point:
                    return "covenant_confirm", point
            return None
        body_area = (550, 415, 1370, 505)
        left_area = (490, 690, 860, 787)
        if self.locate(frame, "revive_title", title_area) and self.locate(frame, "revive_body", body_area):
            point = self.locate(frame, "revive_cancel", left_area)
            return ("revive_cancel", point) if point else None
        if self.locate(frame, "defeat_title", title_area) and self.locate(frame, "defeat_body", body_area):
            point = self.locate(frame, "defeat_retry", left_area)
            return ("defeat_retry", point) if point else None
        if self.locate(frame, "failure_result_title", (1320, 112, 1700, 200)):
            point = self.locate(frame, "failure_result_exit", (1460, 930, 1845, 1040))
            return ("failure_exit", point) if point else None
        return None

    def activity_menu(self, frame):
        return self.locate(frame, "activity_menu", (120, 25, 270, 100))

    def event_action(self, frame):
        if not self.activity_menu(frame):
            return None
        if self.pages:
            return self.pages.event(frame, self.stage)
        if self.activity_match(frame, "event_title", (1250, 140, 1890, 317)):
            entry = self.activity_match(frame, "event_entry", (1400, 888, 1880, 1040))
            return ("entry", entry) if entry else ("unavailable", None)
        icon = self.activity_match(frame, "event_icon", (15, 107, 330, 1022))
        return ("event", icon) if icon else ("scroll", None)

    def stage_list(self, frame):
        if self.pages:
            return self.pages.stage_list(frame)
        if self.activity_match(frame, "map_title", (0, 30, 375, 126)):
            return self.activity_match(frame, "map_body", (0, 170, 420, 480))
        return None

    def stage_card(self, frame, stage):
        if self.pages:
            return self.pages.card(frame, stage)
        area = (12, 680, 1863, 815) if self.activity.scroll_cards else (12, 206, 1863, 291)
        return self.activity_match(frame, self.activity.card_template(stage), area)

    def detail_header(self, frame, stage):
        if self.pages:
            return self.pages.header(frame, stage)
        return self.activity_match(frame, f"detail_header_{stage}", (8, 45, 435, 119))

    def close_button(self, frame):
        return self.locate(frame, "stage_close", (1800, 0, 1920, 110))

    def stage_details(self, frame, stage=None):
        stage = self.stage if stage is None else stage
        if self.pages:
            close = self.close_button(frame)
            return close if close and self.pages.verified(frame, stage) else None
        title = "madness_title" if self.activity.difficulty else "detail_title"
        if self.detail_header(frame, stage) and self.activity_match(
                frame, f"{title}_{stage}", (630, 141, 1190, 220)):
            return self.close_button(frame)
        return None

    def madness_stage(self, frame):
        if self.activity.difficulty != "癫狂":
            return None
        matches = [stage for stage in range(1, len(self.activity.stages) + 1)
                   if self.stage_details(frame, stage)]
        return matches[0] if len(matches) == 1 else None

    def activity_page(self, frame):
        if self.stage_list(frame):
            return "关卡列表"
        if self.activity_menu(frame):
            return "活动页"
        return None

    def fallback_recognizer(self):
        raise FarmStop("未提供战斗识别方法，停止选关。")

    def game_screen(self, frame, *, update_detected=None):
        if update_detected is None:
            update_detected = self.update_prompt.matches(frame)
        if update_detected:
            raise UpdateNeeded("识别到游戏更新提示。")
        if self.resume_point(frame):
            return "续战提示"
        activity_page = self.activity_page(frame)
        if activity_page:
            return activity_page
        if self.locate(frame, "lobby"):
            return "游戏主界面"
        if self.known_detail(frame):
            return "关卡详情"
        if self.game_login_button(frame):
            return "游戏登录页"
        dialog = self.farm_dialog(frame)
        if dialog:
            return FARM_PAGES[dialog[0]]
        if frame.shape[:2] == (REF_H, REF_W):
            if self.recognize_farm is None:
                self.recognize_farm = self.fallback_recognizer()
            state, _ = self.recognize_farm(frame)
            if state.startswith("battle_"):
                return "战斗中"
            return FARM_PAGES.get(state)
        return None

    def known_detail(self, frame):
        if any(self.detail_header(frame, stage) for stage in range(1, len(self.activity.stages) + 1)):
            return self.close_button(frame)
        return None

    def open_activity(self):
        scrolls = iter(((160, 820, 160, 420),) * 3 + ((160, 400, 160, 825),) * 5)
        while True:
            action, point = self.wait_for(self.activity.name, self.event_action, 25)
            if action == "event":
                self.click(point, game=True)

                def activity_entry(frame):
                    result = self.event_action(frame)
                    return result[1] if result and result[0] == "entry" else None

                point = self.wait_for(f"{self.activity.name}的关卡入口", activity_entry, 25)
                action = "entry"
            if action == "entry":
                self.click(point, game=True)
                return
            coordinates = next(scrolls, None)
            if action == "unavailable" or coordinates is None:
                raise FarmStop(f"无法确认「{self.activity.name}」入口可用。")
            self.swipe(coordinates)

    def find_stage_card(self):
        def identify(frame):
            if not self.stage_list(frame):
                return None
            point = self.stage_card(frame, self.stage)
            if point:
                return "card", point
            if not self.activity.scroll_cards:
                # 关卡同屏，等待画面稳定，不滑动卡片。
                return None
            visible = [index for index in range(1, len(self.activity.stages) + 1)
                       if self.stage_card(frame, index)]
            if visible:
                if visible[0] <= self.stage <= visible[-1]:
                    raise FarmStop(f"所选第 {self.stage} 关位于可见范围内，但无法确认卡片。")
                return ("earlier" if self.stage < visible[0] else "later"), None
            return None

        for _ in range(4):
            action, point = self.wait_for(f"第 {self.stage} 关卡片", identify, 15)
            if action == "card":
                return point
            self.swipe((560, 786, 1470, 786) if action == "earlier" else (1500, 786, 620, 786))
        raise FarmStop(f"滑动后仍无法识别第 {self.stage} 关。")

    def select_madness(self):
        def identify(frame):
            if not self.detail_header(frame, self.stage):
                return None
            if self.stage_details(frame):
                return "selected", None
            option = self.activity_match(frame, f"madness_option_{self.stage}", (70, 130, 607, 1002))
            if option:
                return "option", option
            if self.close_button(frame):
                return "scroll", None
            return None

        for _ in range(4):
            action, point = self.wait_for(self.target, identify, 25)
            if action == "selected":
                return
            if action == "option":
                self.click(point, game=True)
                self.wait_for(self.target, self.stage_details, 25)
                return
            self.swipe((295, 878, 295, 307))
        raise FarmStop(f"无法在该关详情中确认「{self.target}」。")

    def open_stage(self):
        self.map_verified = False
        if self.pages:
            self.pages.card_count = None
        start = self.wait_for("可接手界面", self.screen_state, 20)
        self.log(f"接手位置={start}，目标={self.activity.name} 第 {self.stage} 关 {self.target}")
        if start in (*FARM_PAGES.values(), "战斗中"):
            self.state = start
            raise FarmStop(f"已识别「{start}」，无法确认是哪一局，保留画面并停止。")

        start = self.prepare_entry(start)
        if start == "游戏主界面":
            def lobby(frame):
                if self.game_in_foreground():
                    if self.update_prompt.matches(frame):
                        raise UpdateNeeded("识别到游戏更新提示。")
                    if self.resume_point(frame):
                        raise FarmStop("已识别续战提示，需要核对本轮记录。")
                    return self.locate(frame, "lobby")
                return None

            self.wait_for("游戏主界面", lobby, 75)
            self.click(LOBBY_ACTIVITY_POINT, game=True)
            start = "活动页"
        if start == "关卡详情":
            if self.stage_details(self.last_frame):
                self.wait_for(self.target, self.stage_details, 15)
                self.map_verified = True
                self.log(f"已核对当前「{self.activity.name}」第 {self.stage} 关「{self.target}」。")
                return
            self.click(self.wait_for("返回活动", self.known_detail, 15), game=True)
            start = self.wait_for("活动页或关卡列表", self.activity_page, 25)
        if start == "活动页":
            self.open_activity()
        self.click(self.find_stage_card(), game=True)
        if self.activity.difficulty:
            self.select_madness()
        else:
            self.wait_for(self.target, self.stage_details, 25)
        if self.pages:
            self.pages.card_count = None
        self.map_verified = True
        self.log(f"已核对「{self.activity.name}」第 {self.stage} 关「{self.target}」。截图："
                 f"{self.save('difficulty', self.last_raw_frame)}")

    def save(self, tag, frame):
        DBG.mkdir(exist_ok=True)
        path = DBG / f"startup_{tag}_{datetime.now():%Y%m%d_%H%M%S_%f}.png"
        cv2.imencode(".png", frame)[1].tofile(str(path))
        return path
