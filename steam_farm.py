import ctypes
import os
from pathlib import Path
import subprocess
import time
from core.battle import BattleWorker
from core.errors import ActionInterrupted, FarmStop, InputWaitTimeout, UpdateNeeded
from farm_core import RUNNING
from platforms.steam.device import (CLIENT_NAMES, CLIENT_STEAM, CLIENT_TW, SteamDevice,
                                    SteamFrameUnavailable, client_kind, find_tw_client,
                                    game_window, maa_backend, select_client, user)
from platforms.steam.startup import SteamStartup
from steam_biubiu import Booster, find_biubiu


STEAM_REGULAR = "常规活动"
STEAM_CUSTOM = "自定义活动"

STEAM_GAME = "steam://rungameid/3052450"


class SteamWorker(BattleWorker):
    update_attempted = False
    update_until = None
    adopt_regular_battle = True
    # 只有这些操作可在同一画面稳定不变时重试。AUTO 必须再次识别为关闭。
    retryable_steps = {"s1_zhuzhan", "s3_shangchang", "assist_close", "s6_wancheng", "battle_off"}

    def wait_mouse(self, stopped, matches):
        """只有鼠标阻塞的时间不计入操作时限。进程、截图与页面变化照常检查。"""
        def check(start, now):
            if self.mouse_since is None:
                self.mouse_since = start
                self.log("前台鼠标正在移动或按下，等待空闲后重新核对画面。")
                self.set_status(timing=self.timer.pause("mouse", True))
            elapsed = int(now - start)
            self.set_status(step=f"等待鼠标空闲  {elapsed // 60:02}:{elapsed % 60:02} / 10:00")
            # 避免在此进入查看窗口的嵌套等待。可见时由外层 _shot 接管。
            frame = super(SteamWorker, self)._shot()
            return matches(frame)

        try:
            if self.device.wait_idle(stopped, check) is False:
                self.log("等待期间画面变化，取消原操作并重新识别。")
                return False
            if self.mouse_since is not None and self.device.idle_cursor is not None:
                self.log("鼠标已空闲，重新核对画面。")
            return True
        finally:
            if self.mouse_since is not None:
                self.mouse_seconds += time.monotonic() - self.mouse_since
                self.mouse_since = None
                self.set_status(step=self.step_label, timing=self.timer.pause("mouse", False))

    def _advance(self, state, rect):
        expected = "s2_xuanze_header" if state in ("assist_refresh", "assist_close") else state
        def stopped():
            return self.hard_stop or self.pause or (
                self.auto_deadline is not None and self.active_time() >= self.auto_deadline)

        if not self.wait_mouse(stopped, lambda frame: self._recognize_checked(frame)[0] == expected):
            raise ActionInterrupted("等待期间画面变化。")
        return super()._advance(state, rect)

    def handle_error(self, error):
        if self.hard_stop and isinstance(error, FarmStop):
            self.log("已按指令停止客户端操作。")
            return
        super().handle_error(error)

    def __init__(self, total_runs, log_cb, status_cb, *, mode, activity=None, stage=1,
                 client=None, client_mode="auto", humanize=False):
        if mode not in (STEAM_REGULAR, STEAM_CUSTOM) or (mode == STEAM_CUSTOM and activity is None):
            raise FarmStop("请先选择客户端后台模式和对应活动。")
        super().__init__(total_runs, log_cb, status_cb,
                         mode=mode, custom=mode == STEAM_CUSTOM,
                         activity=activity, stage=stage, humanize=humanize)
        self.viewing_seconds = self.mouse_seconds = 0.0
        self.mouse_since = None
        self.client_mode = client_mode if client_mode in CLIENT_NAMES else "auto"
        self.client = self.client_mode if self.client_mode in CLIENT_NAMES else (
            client if client in CLIENT_NAMES else None)
        self.client_exe = None

    def active_time(self):
        now = self.mouse_since if self.mouse_since is not None else time.monotonic()
        return now - self.viewing_seconds - self.mouse_seconds

    def pacing_ready(self):
        if not self.hard_stop and not self.device.background_hidden():
            self._shot()
        return super().pacing_ready()

    def _shot(self):
        # 可见、被其他窗口挡住、失去焦点都不等于用户已最小化。
        started = None
        try:
            while not self.hard_stop:
                if self.update_expired():
                    raise FarmStop("客户端更新等待已满 10 分钟。")
                if not self.device.alive():
                    raise FarmStop("游戏进程已退出。")
                if user.IsIconic(self.device.hwnd) or self.device.can_click():
                    frame = super()._shot()
                    if self.device.can_click():
                        if not self.pause:
                            if started is not None:
                                self.log("游戏已最小化，重新识别当前画面后继续。")
                                self.set_status(step=self.step_label, state=RUNNING)
                            return frame
                        if not self.wait_if_paused():
                            break
                        time.sleep(.2)
                        continue
                self.device.sync_activation(False)
                if started is None:
                    started = time.monotonic()
                    self.log("游戏可见，暂停点击。请最小化游戏以继续刷本。")
                    self.set_status(step="等待最小化游戏", state=RUNNING,
                                    timing=self.timer.pause("window", True))
                if not self.wait_if_paused():
                    break
                time.sleep(.2)
            raise FarmStop("已停止等待游戏最小化。")
        finally:
            if started is not None:
                self.viewing_seconds += time.monotonic() - started
                self.set_status(timing=self.timer.pause("window", False))

    def prepare_startup(self, step):
        self.step_label = step
        self.set_status(step=step, state=RUNNING)
        self.device = SteamDevice(self.log, lambda: self.hard_stop or self.update_expired())
        target = game_window()
        if target:
            self._use_window(target, log=True)
            self.device.bind(target)
        else:
            self.start_game()
        self.startup = SteamStartup(self)

    def _use_window(self, target, *, log=False):
        exe = Path(target[2])
        flavor = client_kind(exe) or self.client
        if self.client_mode in CLIENT_NAMES and flavor in CLIENT_NAMES and flavor != self.client_mode:
            raise FarmStop(
                f"当前选择{CLIENT_NAMES[self.client_mode]}，但检测到{CLIENT_NAMES[flavor]}正在运行。"
                f"请先关闭它，或把「客户端版本」切换为自动 / {CLIENT_NAMES[flavor]}。")
        self.client, self.client_exe = flavor, exe
        if log and flavor:
            self.log(f"已识别客户端：{CLIENT_NAMES[flavor]}（{exe}）")

    def _detect_client(self):
        if (self.client and self.client_exe and Path(self.client_exe).is_file()
                and client_kind(Path(self.client_exe)) == self.client):
            return
        forced = self.client_mode if self.client_mode in CLIENT_NAMES else None
        flavor, exe = select_client(None if forced else self.client, forced)
        if flavor is None:
            if forced:
                raise FarmStop(f"当前选择{CLIENT_NAMES[forced]}，但未找到本机安装的客户端，"
                               "请切换客户端版本或检查客户端安装。")
            raise FarmStop("未找到本机安装的《忘却前夜》客户端（Steam 版或台服版）。")
        self.client, self.client_exe = flavor, exe
        self.log(f"已识别客户端：{CLIENT_NAMES[flavor]}（{exe}）")

    def launch_game(self):
        if self.client == CLIENT_TW:
            exe = Path(self.client_exe) if self.client_exe else find_tw_client()
            if not exe or not exe.is_file():
                raise FarmStop("未找到台服《忘却前夜》客户端，无法启动。")
            self.client_exe = exe
            self.log(f"直接启动台服《忘却前夜》：{exe}")
            try:
                subprocess.Popen([str(exe)], cwd=str(exe.parent))
            except OSError as error:
                raise FarmStop(f"无法启动台服客户端：{error}") from error
            return
        self.log("通过 Steam 启动《忘却前夜》。")
        os.startfile(STEAM_GAME)

    def start_game(self):
        self.set_status(step="检查 biubiu 加速", state=RUNNING)
        target = game_window()
        if target:
            self._use_window(target, log=True)
        else:
            self._detect_client()
        exe = find_biubiu()
        booster = None
        if not target and exe:
            self.log(f"已找到 PC biubiu：{exe}")
            booster = Booster(self, exe)
            booster.ensure()
            target = game_window()
        elif not target:
            self.log("未找到 PC biubiu，跳过加速，直接启动游戏。")
        if self.hard_stop or not self.wait_if_paused():
            raise FarmStop("已停止启动游戏。")
        launched = not target
        if launched:
            self.set_status(step="等待启动游戏", state=RUNNING)
            self.launch_game()
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline and not self.hard_stop and self.wait_if_paused():
                target = game_window()
                if target:
                    break
                time.sleep(.5)
        if not target or self.hard_stop:
            raise FarmStop("未等到游戏窗口或已停止，请检查客户端登录及安装状态。")
        self._use_window(target)
        if booster:
            booster.minimize()
        self.device.bind(target)
        if launched and self.custom:
            self.minimize_launched_game()
        elif launched:
            self.log("常规活动请手动登录并进入目标编队，最小化游戏后开始刷本。")
        self.set_status(step=self.step_label, state=RUNNING)

    def minimize_launched_game(self):
        # 只最小化脚本拉起的游戏一次。用户随后打开时仍由 _shot 暂停。
        h = self.device.hwnd
        if self.hard_stop or self.update_expired() or self.pause or user.IsIconic(h) or self.device.can_click():
            return
        if not self.device.alive() or not user.ShowWindowAsync(h, 6):
            raise FarmStop("启动后无法最小化游戏，未发送登录点击。")
        until = time.monotonic() + 5
        while self.device.alive() and not user.IsIconic(h) and not self.hard_stop:
            if self.update_expired() or time.monotonic() >= until:
                raise FarmStop("启动后游戏未进入最小化状态，已停止。")
            time.sleep(.05)
        self.log("已请求最小化本次由脚本启动的游戏窗口。")

    def resume_scope(self):
        return ["steam", str(self.device.exe), self.device.proc.create_time(), self.startup.activity.name,
                self.stage, self.startup.target, self.total_runs]

    def capture_scene(self):
        if self.device is None or not self.device.alive():
            raise FarmStop("游戏窗口不可用。")
        if self.device.controller is not None:
            return self.device.screenshot()
        # 启动阶段切换窗口失败时，仍然保存原始画面，不能用它作点击依据。
        if user.IsIconic(self.device.hwnd):
            raise FarmStop("控制器未连接且游戏已最小化。")
        controller, _, message = maa_backend()
        from maa.define import MaaWin32ScreencapMethodEnum as Capture
        probe = controller(self.device.hwnd, Capture.FramePool, message, message)
        if probe.post_connection().wait().succeeded and probe.set_screenshot_use_raw_size(True):
            job = probe.post_screencap().wait()
            frame = job.get() if job.succeeded else None
            if frame is not None and frame.size and frame[::8, ::8].std() > 3:
                return frame
        raise FarmStop("无法读取启动阶段的游戏窗口画面。")

    def loop(self):
        # 仅在工作线程切换 DPI 上下文。
        set_dpi = user.SetThreadDpiAwarenessContext
        set_dpi.restype = ctypes.c_void_p
        previous = set_dpi(ctypes.c_void_p(-4))
        try:
            super().loop()
        finally:
            try:
                if self.device is not None:
                    self.device.close()
            except FarmStop as error:
                self.notice = f"恢复原窗口失败：{error}"
                self.log(self.notice)
                self.current_frame = False
                self.save_screen("restore_failed", try_capture=False)
            finally:
                if previous:
                    set_dpi(ctypes.c_void_p(previous))

    def handle_game_update(self):
        if self.update_attempted:
            raise FarmStop("本次任务已处理过更新，提示再次出现，停止以免重复重启。")
        self.update_attempted = True
        self.step_label = "确认游戏更新"
        self.set_status(step=self.step_label, state=RUNNING)
        self.startup.retry_navigation = self.startup.guard = None
        prompt = self.update_prompt

        def locate(frame):
            return prompt.button(frame) if prompt.matches(frame) else None

        # 仅在这次复核期间允许更新帧返回。仍走原有最小化、鼠标、暂停和点击保护。
        self.confirming_update = True
        try:
            point = locate(self.startup.capture())
            if not point or not self.startup.send_checked(lambda f: locate(f) == point, point):
                raise FarmStop("更新弹窗或确定按钮复核失败，停止点击。")
        finally:
            self.confirming_update = False
        self.log("状态=游戏更新，判定依据=更新弹窗和确定按钮连续匹配，动作=已点确定，等待退出和进入大学，最多 10 分钟。")
        self.step_label = "等待游戏更新及进入大学（最多 10 分钟）"
        self.set_status(step=self.step_label, state=RUNNING)
        self.update_until = time.monotonic() + 600
        self.startup.recovery_deadline = None
        try:
            self.wait_updated_game()
        except FarmStop as error:
            if self.update_expired():
                raise FarmStop("客户端更新等待已满 10 分钟，未能进入大学。") from error
            raise
        finally:
            self.update_until = None
        self.step_label = "客户端登录与恢复"
        self.set_status(step=self.step_label, state=RUNNING)
        self.startup.recovery_deadline = self.active_time() + 300

    def wait_if_paused(self):
        if self.update_until is None:
            return super().wait_if_paused()
        while self.pause and not self.hard_stop and not self.update_expired():
            time.sleep(.2)
        return not self.hard_stop and not self.update_expired()

    def update_expired(self):
        return self.update_until is not None and time.monotonic() >= self.update_until

    def wait_updated_game(self):
        old = self.device.proc
        launched = bound = False
        loading_logged = False
        while not self.hard_stop and not self.update_expired():
            if self.pause:
                time.sleep(.2)
                continue
            if not bound:
                if old.is_running():
                    time.sleep(.5)
                    continue
                self.current_frame = False
                target = game_window()
                if not target:
                    # 给游戏自行重启留出时间。整个更新过程只允许请求启动一次。
                    if not launched:
                        time.sleep(2)
                        if self.hard_stop or self.pause or self.update_expired():
                            continue
                        if not game_window():
                            self.log("确认旧进程退出，重新启动客户端一次。")
                            self.launch_game()
                        launched = True
                    time.sleep(.5)
                    continue
                self._use_window(target)
                self.device.bind(target)
                self.startup.map_verified = False
                self.minimize_launched_game()
                bound = True
                self.log("已连接更新后的游戏窗口，等待进入大学。")
            if not self.device.alive():
                raise FarmStop("更新后游戏再次退出，停止重复启动。")
            try:
                frame = self.startup.capture()
            except UpdateNeeded:
                raise FarmStop("更新后再次出现更新提示，停止重复点击。") from None
            except SteamFrameUnavailable as error:
                if not self.device.alive() or self.hard_stop or self.update_expired():
                    raise
                if not loading_logged:
                    self.log(f"状态=更新加载，判定依据={error}，动作=等待有效画面，不点击。")
                    loading_logged = True
                time.sleep(.5)
                continue
            if self.hard_stop or self.update_expired():
                break
            point = self.startup.game_login_button(frame)
            if point and not self.update_expired():
                if self.startup.send_checked(lambda f: self.startup.game_login_button(f) == point, point):
                    self.log("已复核并点击进入大学，继续原任务。")
                    time.sleep(1)
                    return
            time.sleep(.5)
        raise FarmStop("已停止更新。" if self.hard_stop else "客户端更新等待已满 10 分钟，未能进入大学。")

    def _rebind(self):
        # 只在已经绑定过的客户端退出后重新启动游戏，不接管加速器。
        self.device.close()
        launched = False
        deadline = self.active_time() + 120
        while self.active_time() < deadline and not self.hard_stop:
            if not self.wait_if_paused():
                break
            target = game_window()
            if target:
                self._use_window(target)
                self.device.bind(target)
                if launched:
                    self.minimize_launched_game()
                self.startup.map_verified = False
                return
            if not launched and not self.device.proc.is_running():
                self.log("已确认游戏进程退出，重新启动客户端。")
                self.launch_game()
                launched = True
            time.sleep(1)
        raise FarmStop("未能重新连接游戏窗口，或已停止。")

    def recover(self, reason, owned_battle, challenge_clicked=False, *, initial=False):
        self.step_label = "客户端登录与恢复"
        self.set_status(step=self.step_label, state=RUNNING)
        self.startup.recovery_deadline = self.active_time() + 300
        saved_frame = None
        while True:
            # 上限必须在可重试的异常处理之外，否则进程已退出时会不断重试并保存同一帧。
            if self.hard_stop:
                raise FarmStop("已停止客户端恢复。")
            if not initial and self.recover_events >= 3:
                raise FarmStop("连续恢复次数已达上限。")
            if self.active_time() >= self.startup.recovery_deadline:
                raise FarmStop("客户端恢复超时。")
            try:
                if not initial:
                    self.recover_events += 1
                    self.log(f"状态=客户端恢复，判定依据={reason}，动作=第 {self.recover_events}/3 次检查窗口")
                    if self.last_frame is not None and self.last_frame is not saved_frame:
                        self.save_screen("recovering", try_capture=False)
                        saved_frame = self.last_frame
                if not self.device.alive() or self.device.controller is None:
                    self._rebind()
                    if owned_battle:
                        self.save_round(True)
                phase = self.startup.enter_game()
                self.log(f"客户端接手位置={phase}，目标={self.startup.target}")
                if phase == "续战提示":
                    if not owned_battle or self.round_counted or self.round_failed:
                        raise FarmStop("当前续战与所选任务无法核对，请手动处理。")
                    self.round_started = True
                    self.save_round(True)
                    if self.startup.continue_previous_battle() == "s6_wancheng":
                        self.count_round("客户端续战后成功结算", True)
                    return "battle"
                if phase == "结算页":
                    if owned_battle:
                        self.count_round("客户端恢复后确认结算", True)
                    return "battle"
                if phase in ("战斗中", "选卡页") and owned_battle:
                    return "battle"
                if initial and phase in ("战斗中", "选卡页"):
                    self.round_started = phase == "战斗中"
                    self.save_round(True)
                    self.log("接手当前战斗，结算后重新核对关卡，本局不自动重挑。")
                    return "adopted_battle"
                if phase in ("编队页", "助战页") and (initial or (challenge_clicked and not owned_battle)):
                    if initial:
                        self.save_round(False)
                        self.log("接手当前编队，本局不自动重挑。")
                        return "adopted_team"
                    return "team"
                if phase in ("游戏主界面", "活动页", "关卡列表", "关卡详情"):
                    if owned_battle and not self.round_counted:
                        if not initial:
                            raise FarmStop("自动恢复时上局结果不明确，未重复开战。核对后可重新开始。")
                        self.log("手动重新启动，上一局未见结算，不计完成。清除在途记录并重新选关。")
                        self.save_screen("unconfirmed_round", try_capture=False)
                        self.save_round(False)
                        self.round_started = False
                    if initial and not owned_battle and self.humanize:
                        self.startup.open_stage(paced=True)
                    else:
                        self.startup.open_stage()
                    self.save_round(False)
                    return "entry"
                raise FarmStop(f"当前为{phase}，无法核对目标，请返回活动或关卡详情页再启动。")
            except UpdateNeeded:
                self.handle_game_update()
                if owned_battle:
                    self.save_round(True)
                # 更新不是一次新的闪退，不重复扣减恢复次数。
                if not initial:
                    self.recover_events -= 1
                reason = "游戏更新完成"
            except InputWaitTimeout:
                raise
            except FarmStop as error:
                if self.hard_stop or self.device.alive() or self.active_time() >= self.startup.recovery_deadline:
                    raise
                reason, initial = str(error), False
                time.sleep(1)
