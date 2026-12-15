import numpy as np
import time
from core.errors import (
    MuMuActionInterrupted,
    MuMuAndroidRecoveryTimeout,
    MuMuOffline,
    MuMuStop,
    MuMuTransportError,
    UpdateNeeded,
)
from farm_core import RUNNING
from platforms.mumu.device import ADB_OFFLINE_WAIT, GAME_PACKAGE


MAX_BATTLE_RESTARTS = 3

MAX_CONTINUOUS_RECOVERIES = 5

RECOVER_TIMEOUT = 20 * 60
ANDROID_RECOVER_TIMEOUT = 45
MAX_COLD_STARTS = 3
UPDATE_TIMEOUT = 15 * 60


class AndroidRecovery:
    def recover(self, reason, owned_battle, challenge_clicked=False, *, initial=False):
        """任何闪退、离开前台或更新后，把游戏送回可继续的画面。

        返回 "battle" 表示仍在本轮战斗或结算里，可沿用本轮归属；
        返回 "entry" 表示已重新导航并核对关卡入口，本轮战斗归属作废。
        """
        if self.hard_stop:
            raise MuMuStop("收到停止指令，结束恢复。")
        if not initial:
            self.recover_events += 1
            self.log(f"状态=恢复中，判定依据={reason}，动作=第 {self.recover_events} 次衔接")
            if self.recover_events >= MAX_CONTINUOUS_RECOVERIES:
                raise MuMuStop(f"连续异常已达 {MAX_CONTINUOUS_RECOVERIES} 次上限，保存现场并停止。")
        self.step_label = "异常恢复"
        self.set_status(state=RUNNING, step=self.step_label)
        deadline = time.monotonic() + RECOVER_TIMEOUT
        if not initial:
            self.current_frame = False
            self.save_screen("recovering")
        if self.startup is None:
            self.prepare_startup("异常恢复")
        self.startup.recovery_deadline = deadline
        starts = 0
        previous = None
        unknown_frames = 0
        reopened = initial and owned_battle
        attempted_update = False
        android_deadline = None

        def wait_current_android(error):
            nonlocal android_deadline, previous, unknown_frames
            if android_deadline is None:
                android_deadline = min(deadline, time.monotonic() + ANDROID_RECOVER_TIMEOUT)
            self.wait_for_android(android_deadline, str(error))
            previous, unknown_frames = None, 0

        if not initial and self.current_frame and self.last_frame is not None and not np.any(self.last_frame):
            wait_current_android("恢复时获取到安卓黑屏")
        team_pages = ("编队页", "助战页")
        round_pages = ("选卡页", "战斗中", "续战提示", "复活确认", "调查失败", "调查终止")
        while time.monotonic() < deadline:
            if self.hard_stop:
                raise MuMuStop("收到停止指令，结束恢复。")
            if self.pause and not self.wait_if_paused():
                raise MuMuStop("恢复期间收到停止指令。")
            try:
                self.device.assert_instance()
                raw = self.device.android_screenshot()
                if not np.any(raw):
                    self.last_frame, self.current_frame = raw, True
                    raise MuMuTransportError("恢复时获取到安卓黑屏。")
                frame = self.normalize_frame(raw)
                update_detected = self.update_prompt.matches(frame)
                if update_detected and self.device.foreground_game():
                    raise UpdateNeeded("识别到游戏更新提示。")
                phase = self.startup.screen_state(frame, update_detected=update_detected)
                if phase is None:
                    unknown_frames += 1
                    if unknown_frames >= 2:
                        package = self.startup.foreground_package()
                        if package in (None, GAME_PACKAGE) and not self.device.game_process_running():
                            phase = "游戏进程退出"
                else:
                    unknown_frames = 0
                if phase is None or phase != previous:
                    previous = phase
                    time.sleep(1)
                    continue
                if attempted_update and phase == "游戏登录页":
                    time.sleep(1)
                    continue
                # 用户已选择目标并按下开始，首次接手从当前可识别步骤继续。
                takeover = (initial and not owned_battle
                            and not challenge_clicked and phase in (*team_pages, *round_pages))
                adopting = takeover and phase in round_pages
                if takeover:
                    target = f"{self.startup.activity.name} · 第 {self.stage} 关 · {self.startup.target}"
                    self.log(f"从「{phase}」接手，所选目标={target}。")
                if phase in ("安卓桌面", "biubiu 加速页", "游戏登录页", "游戏进程退出"):
                    starts += 1
                    if starts > MAX_COLD_STARTS:
                        raise MuMuStop("本次恢复的启动次数已到上限，保存现场并停止。")
                    try:
                        self._restore_game(phase, owned_battle)
                    except (UpdateNeeded, MuMuOffline, MuMuTransportError):
                        raise
                    except MuMuStop as error:
                        self.device.assert_instance()
                        if ("超时" not in str(error) or self.hard_stop
                                or self.startup.foreground_package() == GAME_PACKAGE
                                or time.monotonic() >= deadline):
                            raise
                        self.recover_events += 1
                        self.log(f"状态={phase}，判定依据={error}，动作=保存现场并重新判断启动入口")
                        self.current_frame = False
                        self.save_screen("launch_retry")
                        if self.recover_events >= MAX_CONTINUOUS_RECOVERIES:
                            raise MuMuStop("连续异常已达 5 次上限，停止点击。") from error
                    reopened, previous = True, None
                    continue
                if phase == "续战提示":
                    if not (owned_battle or adopting) or self.round_counted or self.round_failed:
                        raise MuMuStop("已识别续战提示，缺少已核对且尚未完成的本轮记录，保留现场。")
                    self.round_started = True
                    self.save_round(True)
                    resumed = self.startup.continue_previous_battle()
                    if resumed == "s6_wancheng":
                        self.count_round("续战后确认成功结算", True)
                    return "adopted_battle" if adopting else "battle"
                if phase in ("活动页", "关卡列表", "关卡详情", "挑战页", "游戏主界面"):
                    if reopened and owned_battle and self.round_started and not self.round_failed:
                        self.count_round("重新进入游戏，已确认没有续战提示", owned_battle)
                    if self.done < self.total_runs:
                        self.startup.open_stage()
                        self.log(f"已重新核对「{self.startup.activity.name}」和「{self.startup.target}」。")
                    self.save_round(False)
                    return "entry"
            except UpdateNeeded:
                if attempted_update:
                    raise MuMuStop("本次恢复中更新提示再次出现，保留现场。")
                try:
                    self.handle_update(deadline)
                except MuMuActionInterrupted:
                    previous = None
                    continue
                attempted_update, reopened, previous = True, True, None
                continue
            except MuMuActionInterrupted:
                previous = None
                continue
            except (MuMuOffline, MuMuTransportError) as error:
                wait_current_android(error)
                continue
            if phase in team_pages and (challenge_clicked or owned_battle or takeover):
                return "team"
            if adopting:
                self.round_started = phase == "战斗中"
                self.round_failed = phase in ("复活确认", "调查失败", "调查终止")
                self.save_round(not self.round_failed)
                return "adopted_battle"
            if phase in ("编队页", "助战页", "选卡页", "复活确认", "调查失败", "调查终止"):
                if not owned_battle:
                    raise MuMuStop(f"恢复到「{phase}」，无法确认属于本轮，停止点击。")
                return "battle"
            if phase == "结算页":
                if owned_battle:
                    self.count_round("恢复后确认成功结算", owned_battle)
                self.log("已恢复到结算页，继续推进。")
                return "battle"
            if phase == "战斗中":
                if owned_battle:
                    if not self.round_started:
                        self.round_started = True
                        self.save_round(True)
                    return "battle"
                self.log("已接手在途战斗，只读等待「完成调查」。")
                return "battle"
            time.sleep(1)
        raise MuMuStop("本次恢复超过 20 分钟仍未衔接，保存现场并停止。")

    def wait_for_android(self, deadline, reason):
        self.log(f"状态=等待安卓恢复，判定依据={reason}，动作=最多等待 {ANDROID_RECOVER_TIMEOUT} 秒。")
        reconnect_after = time.monotonic() + ADB_OFFLINE_WAIT
        reconnected = False
        previous = None
        last_error = None
        while time.monotonic() < deadline:
            if self.hard_stop:
                raise MuMuStop("收到停止指令，结束恢复。")
            if not self.pause:
                try:
                    component, frame = self.device.android_recovery_probe(deadline)
                except (MuMuOffline, MuMuTransportError) as error:
                    previous = None
                    self.current_frame = False
                    detail = str(error)
                    if detail != last_error:
                        self.log(f"状态=等待安卓恢复，判定依据={detail}，动作=继续复查。")
                        last_error = detail
                    if not reconnected and time.monotonic() >= reconnect_after:
                        try:
                            reconnected = self.device.reconnect_during_recovery(deadline)
                        except MuMuTransportError as reconnect_error:
                            self.log(f"状态=等待安卓恢复，判定依据={reconnect_error}，动作=复查同一实例。")
                else:
                    if frame is not None:
                        self.last_frame, self.current_frame = frame, True
                    if component and component == previous and time.monotonic() < deadline:
                        self.log("同一 MuMu 实例的安卓画面已稳定恢复，回到刷本恢复流程。")
                        return
                    previous = component
            else:
                previous = None
            time.sleep(max(0, min(1, deadline - time.monotonic())))
        raise MuMuAndroidRecoveryTimeout("等待安卓恢复超时，保留现场。")

    def _restore_game(self, phase, owned_battle):
        if self.device.game_process_running():
            if phase == "游戏登录页":
                self.startup.open_game()
            else:
                component = self.device.bring_to_front()
                self.log(f"游戏进程仍在，已用 {component} 拉回前台。")
            return
        if owned_battle:
            self.round_restarts += 1
            if self.round_restarts > MAX_BATTLE_RESTARTS:
                raise MuMuStop("同一局启动恢复次数已到上限，停止点击。")
        self.startup.relaunch_battle()

    def handle_update(self, recovery_deadline):
        self.step_label = "更新处理"
        self.set_status(state=RUNNING, step=self.step_label)
        frame = self.normalize_frame(self.device.screenshot())
        point = self.update_prompt.button(frame) if self.update_prompt.matches(frame) else None
        if point is None:
            raise MuMuStop("更新弹窗未找到可核实的「确定」按钮，已停止点击并保存画面。")
        frame = self.normalize_frame(self.device.screenshot())
        fresh_point = self.update_prompt.button(frame) if self.update_prompt.matches(frame) else None
        if fresh_point != point:
            raise MuMuStop("更新弹窗复核失败，已停止点击并保存画面。")
        if time.monotonic() >= recovery_deadline:
            raise MuMuStop("恢复已超时，保留更新提示现场。")
        if not self._tap(*fresh_point, "确定"):
            raise MuMuStop("更新点击前收到暂停或停止指令。")
        deadline = min(recovery_deadline, time.monotonic() + UPDATE_TIMEOUT)
        self.log(f"已确认更新提示，按授权点击「确定」@ {fresh_point}")
        self.startup.finish_resource_update(deadline)
