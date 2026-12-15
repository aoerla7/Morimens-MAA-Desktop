import argparse
import cv2
import sys
import time
from core.errors import MuMuActionInterrupted, MuMuStop, UpdateNeeded
from core.navigation import (
    ACTIVITIES,
    Activity,
    MATCH_THRESHOLD,
    Navigation,
    PACKS,
    PACK_ERRORS,
    TULU,
    XINGHAI,
)
from datetime import datetime
from farm_core import DBG
from mumu_farm import MuMuFarmWorker
from platforms.mumu.device import GAME_PACKAGE, MuMuADB
from recognition.screen import FrameView, REF_H, REF_W


BIUBIU_TEMPLATE_SCALES = (1.0, .97, 1.03, .96, 1.04)
BIUBIU_PACKAGE = "com.njh.biubiu"
MUMU_VPN_PACKAGE = "com.mumu.acc"


class Startup(Navigation):
    def game_in_foreground(self):
        return self.foreground_package() == GAME_PACKAGE

    def screen_state(self, frame, *, update_detected=None):
        if self.desktop(frame):
            return "安卓桌面"
        package = self.foreground_package()
        if package == BIUBIU_PACKAGE:
            return "biubiu 加速页"
        if package != GAME_PACKAGE:
            return None
        return self.game_screen(frame, update_detected=update_detected)

    def fallback_recognizer(self):
        return MuMuFarmWorker(1, self.log, lambda _: None)._recognize_checked

    def prepare_entry(self, start):
        if start == "安卓桌面":
            self.start_boost()
            self.open_game()
            start = "游戏主界面"
        if start == "biubiu 加速页":
            self.continue_boost()
            self.open_game()
            start = "游戏主界面"
        if start == "游戏登录页":
            if not self.acceleration_confirmed():
                self.state = start
                raise MuMuStop("游戏登录页无法确认正在加速，保留画面并停止。")
            self.open_game()
            start = "游戏主界面"

        return start

    def capture(self):
        self.device.assert_instance()
        self.last_raw_frame = self.device.android_screenshot()
        self.frame_connection_revision = self.device.connection_revision
        view = FrameView.from_image(self.last_raw_frame, (REF_W, REF_H), allow_portrait=True)
        if view != self.frame_view:
            self.log(f"启动画面 {view.width}×{view.height}，自动换算识别和操作坐标。")
        self.frame_view = view
        self.last_frame = view.image(self.last_raw_frame)
        return self.last_frame

    def click(self, point, game=False):
        self.device.assert_instance()
        if game:
            self.device.assert_game()
        if self.frame_connection_revision != self.device.connection_revision:
            raise MuMuActionInterrupted("ADB 已恢复，点击前需要重新核对画面。")
        if self.can_click is not None and not self.can_click():
            raise MuMuStop("点击前收到暂停或停止指令，已保留当前画面。")
        point = self.frame_view.point(*point)
        self.device.command("shell", "input", "tap", *point)
        self.log(f"状态={self.state}，画面连续两次确认，点击 {point}")

    def android_home(self):
        self.device.assert_instance()
        if self.can_click is not None and not self.can_click():
            raise MuMuStop("返回安卓桌面前收到暂停或停止指令。")
        self.device.command("shell", "input", "keyevent", "KEYCODE_HOME")

    def desktop(self, frame):
        if frame.shape[:2] == (REF_H, REF_W) and self.locate(frame, "desktop_game"):
            return self.locate(frame, "desktop_biubiu")
        return None

    def boost(self, frame, row, scale):
        height, width = frame.shape[:2]
        _, row_y = row
        # 搜索带包含按钮的完整高度，中心仍须与目标游戏行对齐。
        area = (width // 2, max(0, row_y - 45), width, min(height, row_y + 45))
        button = self.locate(frame, "biubiu_boost", area, scale=scale)
        if button and abs(button[1] - row_y) < 20:
            return button
        return None

    def start_boost(self):
        self.click(self.wait_for("安卓桌面上的 biubiu 和忘却前夜", self.desktop, 12))
        self.continue_boost()

    def foreground_package(self):
        try:
            component = self.device.foreground_component()
            return component.partition("/")[0] if component else None
        except MuMuStop as error:
            if str(error) != "ADB 未返回可核对的前台 Activity。":
                raise
            # 安卓切换 Activity 时可能短暂没有可核对的前台。
            return None

    def active_vpn(self, package):
        status = self.device.command("shell", "dumpsys", "connectivity")
        return f"ni{{VPN CONNECTED extra: VPN:{package}}}".encode() in status

    def acceleration_confirmed(self):
        return self.active_vpn(BIUBIU_PACKAGE) or self.active_vpn(MUMU_VPN_PACKAGE)

    def biubiu_page(self, frame):
        if frame.shape[:2] != (REF_W, REF_H):
            return None
        if self.locate(frame, "biubiu_progress_game", (65, 42, 440, 126)) and self.locate(
                frame, "biubiu_progress_engine", (400, 240, 700, 341)):
            return "progress", None
        height, width = frame.shape[:2]
        found_row = False
        for scale in BIUBIU_TEMPLATE_SCALES:
            row = self.locate(frame, "biubiu_game_row", (0, 0, width // 2, height), scale=scale)
            if row:
                found_row = True
                if point := self.boost(frame, row, scale):
                    return "boost", point
        if found_row and self.active_vpn(BIUBIU_PACKAGE):
            return "active", None
        return None

    def continue_boost(self):
        def identify(frame):
            package = self.foreground_package()
            if package == GAME_PACKAGE:
                return "opening", None
            if package == BIUBIU_PACKAGE:
                result = self.biubiu_page(frame)
                if result:
                    if result[0] == "progress":
                        return None
                    return result
                if self.acceleration_confirmed():
                    return "active", None
            if self.desktop(frame) and self.active_vpn(BIUBIU_PACKAGE):
                return "opening", None
            return None

        action, point = self.wait_for("biubiu 加速或开始打开游戏", identify, 55)
        if action == "boost":
            if self.foreground_package() != BIUBIU_PACKAGE:
                raise MuMuStop("biubiu 已离开安卓前台。")
            self.click(point)
        elif action == "active":
            if self.foreground_package() != BIUBIU_PACKAGE or not self.acceleration_confirmed():
                raise MuMuStop("无法复核 biubiu 正在加速。")
            self.android_home()
            self.log("已确认 biubiu 正在加速，返回桌面以识别游戏图标。")

    def game_login_button(self, frame):
        if self.locate(frame, "login_repair_icon", (1790, 322, 1920, 461)):
            return self.locate(frame, "enter_university", (790, 890, 1128, 1004), low_resolution=True)
        return None

    def login_screen(self, frame, handled):
        if frame.shape[:2] != (REF_H, REF_W):
            return None
        if self.locate(frame, "mumu_vpn_conflict"):
            if "vpn" not in handled:
                confirm = self.locate(frame, "mumu_vpn_confirm")
                if confirm:
                    return "vpn", confirm
            return None
        if self.game_in_foreground():
            if self.update_prompt.matches(frame):
                raise UpdateNeeded("识别到游戏更新提示。")
            if self.resume_point(frame):
                return "resume", None
            if self.locate(frame, "lobby"):
                return "lobby", None
            enter = self.game_login_button(frame)
            if enter:
                if not self.acceleration_confirmed():
                    return None
                return "login", enter
            if self.screen_state(frame, update_detected=False) in ("战斗中", "结算页", "编队页", "助战页", "选卡页",
                                            "活动页", "关卡列表", "关卡详情"):
                return "entered", None
        if "desktop" not in handled and self.acceleration_confirmed():
            point = self.desktop_game_button(frame)
            if point:
                return "desktop", point
        return None

    def open_game(self):
        handled = set()
        for _ in range(3):
            action, point = self.wait_for(
                "加速后进入忘却前夜", lambda frame: self.login_screen(frame, handled), 90
            )
            if action in ("resume", "entered"):
                return
            if action == "lobby":
                if not self.acceleration_confirmed():
                    raise MuMuStop("已到游戏主页，但无法确认正在加速。")
                return
            if action == "vpn":
                self.log("确认 MuMu 会员加速的 VPN 冲突提示，按授权断开并继续。")
            self.click(point, game=action != "desktop")
            if action == "login":
                return
            handled.add(action)

    def finish_resource_update(self, deadline):
        handled = set()

        def identify(frame):
            package = self.foreground_package()
            if package == GAME_PACKAGE:
                point = None if self.update_prompt.matches(frame) else self.game_login_button(frame)
                if point:
                    return "进入大学", point
            elif package == BIUBIU_PACKAGE:
                boost = self.biubiu_page(frame)
                if boost and boost[0] == "boost" and "开始加速" not in handled:
                    return "开始加速", boost[1]
                if (not boost or boost[0] == "active") and "已加速" not in handled:
                    if self.acceleration_confirmed():
                        return "已加速", None
            else:
                point = self.desktop(frame)
                if point and "打开 biubiu" not in handled:
                    return "打开 biubiu", point
                if (point and "打开游戏" not in handled
                        and ("开始加速" in handled or "已加速" in handled)
                        and self.acceleration_confirmed()):
                    return "打开游戏", self.locate(frame, "desktop_game")
            return None

        while time.monotonic() < deadline:
            action, point = self.wait_for("资源更新及进入大学", identify, update_deadline=deadline)
            if identify(self.capture()) != (action, point):
                continue
            if time.monotonic() >= deadline:
                break
            self.log(f"状态=资源更新，动作={action}")
            try:
                if action == "已加速":
                    self.android_home()
                else:
                    self.click(point, game=action == "进入大学")
            except MuMuActionInterrupted:
                continue
            if action == "进入大学":
                return
            handled.add(action)
        raise MuMuStop("资源更新等待超时，未能进入大学，保存现场并停止。")

    def relaunch_battle(self):
        package = self.foreground_package()
        if package == GAME_PACKAGE and self.device.game_process_running():
            return
        boost_page = self.biubiu_page(self.capture()) if package == BIUBIU_PACKAGE else None
        if boost_page and boost_page[0] == "progress":
            self.continue_boost()
        elif self.acceleration_confirmed():
            self.android_home()
            icon = self.wait_for("MuMu 桌面上的忘却前夜", self.desktop_game_button, 25)
            self.click(icon)
        elif package == BIUBIU_PACKAGE:
            if boost_page:
                self.continue_boost()
            else:
                if self.can_click is not None and not self.can_click():
                    raise MuMuStop("恢复加速前收到暂停或停止指令。")
                self.device.assert_instance()
                if self.foreground_package() != BIUBIU_PACKAGE:
                    return
                self.log("biubiu 停在未识别的页面且加速未连接，从桌面重新打开加速器。")
                self.device.command("shell", "am", "force-stop", BIUBIU_PACKAGE)
                self.android_home()
                self.start_boost()
        else:
            self.android_home()
            self.start_boost()
        self.open_game()

    def desktop_game_button(self, frame):
        if self.desktop(frame) and self.foreground_package() not in (GAME_PACKAGE, BIUBIU_PACKAGE):
            return self.locate(frame, "desktop_game")
        return None

    def swipe(self, coordinates):
        self.device.assert_instance()
        self.device.assert_game()
        if self.frame_connection_revision != self.device.connection_revision:
            raise MuMuActionInterrupted("ADB 已恢复，滑动前需要重新核对画面。")
        if self.can_click is not None and not self.can_click():
            raise MuMuStop("滑动前收到暂停或停止指令。")
        coordinates = self.frame_view.point(*coordinates[:2]) + self.frame_view.point(*coordinates[2:])
        self.device.command("shell", "input", "swipe", *coordinates, 450)
        self.log(f"状态={self.state}，滑动列表 {coordinates}")
        time.sleep(1)

    def run(self):
        self.open_stage()
        self.log(f"已停在「{self.target}」详情页，等待确认。")

    def report_stop(self, error):
        self.log(f"状态={self.state}，判定依据={error}，动作=停止点击")
        try:
            self.device.assert_instance()
            frame = self.device.android_screenshot()
            tag = "stopped"
        except MuMuStop as capture_error:
            self.log(f"当前画面无法获取：{capture_error}")
            frame = self.last_raw_frame
            tag = "stopped_historical"
        if frame is not None:
            self.log(f"截图：{self.save(tag, frame)}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--activity", choices=ACTIVITIES, default=TULU.name if TULU.name in ACTIVITIES else None)
    parser.add_argument("--stage", type=int, default=2)
    rounds = parser.add_mutually_exclusive_group()
    rounds.add_argument("--rounds", type=int)
    rounds.add_argument("--farm-once", dest="rounds", action="store_const", const=1)
    args = parser.parse_args()
    if args.activity not in ACTIVITIES:
        parser.error("请指定开放中的活动。")
    if not 1 <= args.stage <= len(ACTIVITIES[args.activity].stages):
        parser.error("请选择已开放的关卡。")
    DBG.mkdir(exist_ok=True)
    log_path = DBG / "startup_run.log"

    def log(message):
        line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}"
        print(line, flush=True)
        with log_path.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")

    startup = None
    try:
        if args.rounds is not None:
            from mumu_farm import MUMU_CUSTOM

            worker = MuMuFarmWorker(args.rounds, log, lambda _: None, mode=MUMU_CUSTOM,
                                     activity=ACTIVITIES[args.activity], stage=args.stage)
            worker.loop()
            return 0 if worker.done == args.rounds else 1
        startup = Startup(MuMuADB(log=log), log, activity=ACTIVITIES[args.activity], stage=args.stage)
        startup.run()
    except (RuntimeError, OSError, cv2.error, ValueError) as error:
        if startup is None:
            log(f"状态=连接模拟器，判定依据={error}，动作=停止，当前画面无法获取")
        else:
            startup.report_stop(error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
