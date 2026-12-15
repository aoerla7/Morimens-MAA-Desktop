import cv2
import numpy as np
from farm_core import CONFIDENCE, FarmWorker
from recognition.auto import faded_auto, locate_auto
from recognition.matching import _find_at_scale, _resize
from recognition.screen import FrameView, MODE_TEMPLATES, REF_H, REF_W


SEARCH_AREAS = {
    "s1_zhuzhan": (.82, .37, .99, .55),
    "s2_xuanze_header": (.04, .00, .23, .14),
    "s2_list_refresh": (.50, .85, .77, .98),
    "s3_shangchang": (.67, .84, .96, .99),
    "s4_diaocha": (.74, .83, .99, .99),
    "s4b_choice": (.19, .085, .81, .22),
    "s4_assist_selected": (.84, .36, .995, .57),
    "s5_auto": (.00, .57, .17, .79),
    "s6_wancheng": (.65, .74, .99, .999),
    "s7_tiaozhan": (.68, .75, .999, .999),
}
GUARDS = {
    "s2_xuanze_header": "s2_list_refresh",
    "s4_diaocha": "s4_assist_selected",
}

def _find_in_area(frame, name, template, *, clipped=None):
    left, top, right, bottom = SEARCH_AREAS[name]
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = round(w * left), round(h * top), round(w * right), round(h * bottom)
    region = frame[y0:y1, x0:x1]
    if name != "s5_auto":
        rect, score = _find_at_scale(region, template, 1)
        if rect is None:
            return None, score
        x, y, tw, th = rect
        return (x + x0, y + y0, tw, th), score
    return locate_auto(frame, template, region, x0, y0, clipped)


class UpdatePrompt:
    """通过弹窗标题或提示正文识别已留档的更新提示。"""
    def __init__(self):
        self.title = cv2.cvtColor(FarmWorker._imread(MODE_TEMPLATES / "update_title.png"), cv2.COLOR_BGR2GRAY)
        self.body = cv2.cvtColor(FarmWorker._imread(MODE_TEMPLATES / "update_body.png"), cv2.COLOR_BGR2GRAY)
        self.cache = {}

    def matches(self, frame):
        height, width = frame.shape[:2]
        # 只检查弹窗标题和正文可能出现的画面中间区域。
        title_area = frame[round(height * .18):round(height * .39), round(width * .35):round(width * .65)]
        body_area = frame[round(height * .39):round(height * .64), round(width * .19):round(width * .81)]
        scale = height / 1440
        key = round(scale, 4)
        if key not in self.cache:
            factors = (scale * .87, scale, scale * 1.13)
            self.cache[key] = ([_resize(self.title, s) for s in factors],
                               [_resize(self.body, s) for s in factors])
        titles, bodies = self.cache[key]
        title_gray = cv2.cvtColor(title_area, cv2.COLOR_BGR2GRAY)
        if any(_find_at_scale(title_gray, tpl, 1)[1] >= .84 for tpl in titles):
            return True
        body_gray = cv2.cvtColor(body_area, cv2.COLOR_BGR2GRAY)
        return any(_find_at_scale(body_gray, tpl, 1)[1] >= .85 for tpl in bodies)

    def button(self, frame):
        """在更新弹窗里定位已留档的「确定」按钮，返回点击点。"""
        path = MODE_TEMPLATES / "update_confirm.png"
        if not path.is_file():
            return None
        height, width = frame.shape[:2]
        scale = height / REF_H
        key = ("button", round(scale, 4))
        if key not in self.cache:
            self.cache[key] = _resize(cv2.cvtColor(FarmWorker._imread(path), cv2.COLOR_BGR2GRAY),
                                      scale)
        template = self.cache[key]
        x0, y0 = round(width * .30), round(height * .56)
        x1, y1 = round(width * .70), round(height * .80)
        region = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        if template.shape[0] > region.shape[0] or template.shape[1] > region.shape[1]:
            return None
        scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < .93:
            return None
        h, w = template.shape[:2]
        return x0 + x + w // 2, y0 + y + h // 2


class BattleRecognition:
    allow_bars = False

    def normalize_frame(self, frame):
        self.last_frame, self.current_frame = frame, True
        view = FrameView.from_image(frame, (REF_W, REF_H), allow_portrait=True, allow_bars=self.allow_bars)
        if view != self.frame_view:
            self.log(f"{self.mode}画面 {view.width}×{view.height}，自动换算识别和操作坐标。")
        self.frame_view = view
        self.frame_size, self.scale = (view.ref_width, view.ref_height), 1.0
        return view.image(frame)

    mumu_frame = normalize_frame  # 旧回放入口
    allow_clipped_auto = False

    def _log_clipped(self):
        if not self.clipped_logged:
            self.clipped_logged = True
            self.log("战斗画面被游戏放大裁切，AUTO 已按可见部分定位。")

    def find(self, name, conf=CONFIDENCE, *, screen=None):
        # 旧 Steam 入口允许调用方显式传 None 使用默认阈值。
        if conf is None:
            conf = CONFIDENCE
        if screen is None:
            screen = self._shot()
        rect, score = _find_in_area(screen, name, self._tpl(name, self.scale),
                                    clipped=self._log_clipped if self.allow_clipped_auto else None)
        if rect is not None and score >= conf:
            return rect, screen
        if name == "s5_auto":
            return faded_auto(screen, self._tpl(name, self.scale))
        return None

    def _click_target(self, rect, offset):
        x, y, w, h = rect
        if offset:
            return round(x + offset[0] * self.scale), round(y + offset[1] * self.scale)
        return x + w // 2, y + h // 2

    def _available(self, name, frame, matches):
        rect = matches.get(name)
        if rect is None:
            return False
        x, y, w, h = rect
        actual = frame[y:y + h, x:x + w]
        return np.percentile(actual, 90) >= np.percentile(self._tpl(name, self.scale), 90) * .72

    def recognize(self, frame):
        if self.update_prompt.matches(frame):
            return "update", None
        return self._recognize_checked(frame)

    def _recognize_checked(self, frame):
        """仅用于 _shot 或启动流程已排除更新弹窗的当前帧。"""
        if self.startup is not None:
            view = frame
            dialog = self.startup.farm_dialog(view)
            if not dialog and self.awaiting_investigation:
                point = self.startup.locate(view, "covenant_confirm", (640, 625, 1530, 900),
                                            low_resolution=True)
                if point:
                    dialog = "covenant_confirm", point
            if dialog:
                state, (x, y) = dialog
                return state, (x, y, 1, 1)
        matches = {}
        for name in SEARCH_AREAS:
            if name not in self._base:
                continue
            match = self.find(name, screen=frame)
            if match:
                matches[name] = match[0]

        states = []
        for name in ("s1_zhuzhan", "s4_diaocha", "s4b_choice", "s6_wancheng", "s7_tiaozhan"):
            guard = GUARDS.get(name)
            if self._available(name, frame, matches) and (guard is None or guard in matches):
                states.append((name, matches[name]))
        assist = ("s2_xuanze_header", "s3_shangchang")
        if all(name in matches for name in assist) and "s2_list_refresh" in matches:
            name = ("s3_shangchang" if self.is_bright(frame, matches["s3_shangchang"],
                    self._tpl("s3_shangchang", self.scale)) else "s2_xuanze_header")
            guard = GUARDS.get(name)
            if self._available(name, frame, matches) and (guard is None or guard in matches):
                states.append((name, matches[name]))
        if "s5_auto" in matches:
            rect = matches["s5_auto"]
            auto = self.auto_state(frame, rect)
            states.append((f"battle_{auto}", rect))
        if len(states) == 1:
            return states[0]
        return ("ambiguous" if states else "unknown"), None
