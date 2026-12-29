import cv2
import numpy as np
import time
from core.errors import ActionInterrupted, FarmStop, InputWaitTimeout, UpdateNeeded
from core.catalog import verify_selection
from core.humanize import action_delay, click_point, interruptible_wait, victory_delay
from core.progress import RoundProgress
from core.watch import BattleWatch
from datetime import datetime
from farm_core import (
    ABORTED,
    AUTO_TIMEOUT,
    BATTLE_TIMEOUT,
    CONFIDENCE,
    DBG,
    FINISHED,
    FarmWorker,
    RUNNING,
    STEP_TIMEOUT,
    VERIFY_TIMEOUT,
    prune_screenshots,
)
from prebattle_notice import classify, notice_mask, read_notice, same_notice
from recognition.battle import BattleRecognition, GUARDS, UpdatePrompt, _find_in_area
from recognition.screen import MODE_TEMPLATES, REF_H, REF_W


MAX_FAILED_RETRIES = 3
MAX_ASSIST_REFRESHES = 5
ASSIST_SETTLE_SECONDS = 2.0
PACED_ACTIONS = {"s1_zhuzhan", "s2_xuanze_header", "s3_shangchang", "s4_diaocha",
                 "s4b_choice", "s6_wancheng", "s7_tiaozhan"}
EXTRA_ACTIONS = {"assist_refresh": "刷新助战", "assist_close": "关闭助战页",
                 "covenant_confirm": "确认战前提示"}

AUTO_CONFIRM_SECONDS = 45
AUTO_MAX_RETRIES = 3
AUTO_RETRY_INTERVAL = 4

FAILURE_ACTIONS = {
    "revive_cancel": "取消复活",
    "defeat_retry": "重新战斗",
    "failure_exit": "止步于此",
}

# 两个平台按当前画面推进。选卡是调查后的可选步骤，偏移以 1920×1080 为准。
FARM_STEPS = (
    ("s1_zhuzhan", "助战", None),
    ("s2_xuanze_header", "选择助战", (1120, 278)),
    ("s3_shangchang", "上场", None),
    ("s4_diaocha", "调查", None),
    ("s4b_choice", "选择唤醒体", (-168, 438)),
    ("s5_auto", "AUTO", None),
    ("s6_wancheng", "完成调查", None),
    ("s7_tiaozhan", "挑战", None),
)


class BattleWorker(BattleRecognition, RoundProgress, FarmWorker):
    """两种客户端共用刷本流程，窗口控制和启动由客户端代码负责。"""
    def __init__(self, total_runs, log_cb, status_cb, *, mode, custom,
                 activity=None, stage=2, humanize=False):
        if total_runs < 1:
            raise FarmStop("次数必须为正整数。")

        self.custom = custom
        self.humanize = humanize
        super().__init__(total_runs, log_cb, status_cb, steps=FARM_STEPS, template_dir=MODE_TEMPLATES)
        self.mode = mode
        for guard in GUARDS.values():
            self._base[guard] = self._imread(MODE_TEMPLATES / f"{guard}.png")
        self.refresh_template = self._base["s2_list_refresh"]
        self.device = None

        self.update_prompt = UpdatePrompt()
        self.last_frame = None
        self.clipped_logged = False
        self.auto_deadline = None
        self.notice = ""
        self.screenshot_path = None
        self.frame_size = None
        self.frame_view = None
        self.current_frame = False
        self.stage_verified = False
        # 编队接手也会设置 stage_verified，不能据此授权失败重打。
        self.retry_target = None
        self.round_counted = False
        self.recover_events = 0
        self.round_restarts = 0
        self.round_failed = False
        self.round_started = False
        self.resume_path = DBG / "steam_resume_state.json"
        self.startup = None
        self.activity = activity
        self.stage = stage
        self.bound_stage = stage if custom else None
        self.awaiting_investigation = False
        self.review_notice = None
        self.approved_notices = []
        self.confirmed_notices = []
        self.pending_notice = None

    def _shot(self):
        self.current_frame = False

        frame = self.normalize_frame(self.device.screenshot())
        if not self.confirming_update and self.update_prompt.matches(frame):
            raise UpdateNeeded("识别到游戏更新提示。")
        if frame.shape[:2] != (REF_H, REF_W):
            raise FarmStop("游戏当前未处于横屏，重新识别当前画面。")
        return frame

    def _verify_stage(self, page, frame):
        if page != "entry" or self.startup is None:
            return False
        if self.custom:
            return self.startup.map_verified and bool(self.startup.stage_details(frame))
        if self.bound_stage is None:
            self.bound_stage = self.startup.madness_stage(frame)
            if self.bound_stage is None:
                return False
            self.startup.set_target_stage(self.bound_stage)
            self.log(f"已核对常规活动目标：{self.startup.activity.name} · {self.startup.target}。")
        return bool(self.startup.stage_details(frame))

    def _tap(self, x, y, label):
        def stopped():
            return (self.hard_stop or self.pause or (self.auto_deadline is not None
                    and getattr(self, "active_time", time.monotonic)() >= self.auto_deadline))
        return self.device.tap(*self.frame_view.point(x, y), stopped=stopped)

    def _retry_allowed(self):
        startup = self.startup
        return (self.retry_target is not None and startup is not None
                and startup.activity.difficulty == "癫狂"
                and self.retry_target == (startup.activity, startup.stage, startup.target)
                and self.bound_stage == startup.stage
                and (not self.custom or (startup.map_verified and self.stage == startup.stage)))

    def _review_investigation(self, frame):
        view = frame
        mask = notice_mask(view)
        if any(same_notice(mask, old) for old in self.confirmed_notices):
            return False
        if len(self.confirmed_notices) >= 5:
            raise FarmStop("连续战前提示过多，请手动核对。")
        self.pending_notice = mask
        known = self.startup.farm_dialog(view)
        if known and known[0] == "covenant_confirm":
            return True
        if any(np.array_equal(mask, old) for old in self.approved_notices):
            return True
        self.screenshot_path = None
        self.save_screen("prebattle_notice", try_capture=False)
        if not self.screenshot_path:
            raise FarmStop("无法保存陌生提示截图，停止确认。")
        text = read_notice(view)
        kind = classify(text)
        action = {"ordinary": "确认普通调查提示", "blocked": "禁止自动确认", "unknown": "等待人工核对"}
        self.log(f"状态=战前提示，判定依据={text or '文字未识别'}，动作={action[kind]}")
        if kind == "blocked":
            raise FarmStop("战前提示可能涉及购买、资源消耗或复活，未点击确认。")
        if kind == "ordinary":
            return True
        if not self.review_notice or not self.review_notice(view.copy(), self.screenshot_path):
            raise FarmStop("陌生战前提示未获确认，已留图停止。")
        if np.count_nonzero(mask) > 500:
            self.approved_notices.append(mask)
        return True

    def _advance(self, state, rect):
        self._check_activity_step(state)
        action = "s5_auto" if state == "battle_off" else state
        if action in EXTRA_ACTIONS:
            label, offset = EXTRA_ACTIONS[action], None
        elif action in FAILURE_ACTIONS:
            label, offset = FAILURE_ACTIONS[action], None
        else:
            _, label, offset = next(entry for entry in self.steps if entry[0] == action)
        frame = self._shot()
        current, fresh_rect = self._recognize_checked(frame)
        expected = "s2_xuanze_header" if state in ("assist_refresh", "assist_close") else state
        if current != expected or max(abs(a - b) for a, b in zip(rect, fresh_rect)) > max(4, 5 * self.scale):
            return False
        if state == "covenant_confirm":
            if not self.awaiting_investigation or not same_notice(
                    self.pending_notice, notice_mask(frame)):
                return False
        if state in ("assist_refresh", "assist_close"):
            view = frame
            if state == "assist_close":
                close = self.startup.close_button(view)
                if not close:
                    return False
                cx, cy = close
            else:
                button, score = _find_in_area(view, "s2_list_refresh", self.refresh_template)
                if button is None or score < CONFIDENCE or not self.is_bright(view, button, self.refresh_template):
                    return False
                cx, cy = self._click_target(button, None)
            h, w = frame.shape[:2]
            fresh_rect = (round(cx * w / REF_W), round(cy * h / REF_H), 1, 1)
            self.save_screen("assist_not_selected", try_capture=False)
        # 手动选关的常规活动只复核挑战按钮。失败后重挑仍须核对目标。
        verify_challenge = self.custom or self.round_failed
        if state == "s7_tiaozhan":
            self.retry_target = None
            if verify_challenge and not self._verify_stage("entry", frame):
                raise FarmStop("挑战页无法核对所选活动、关卡或难度。")
            if self.custom and getattr(self.startup, "pages", None):
                # OCR 有延迟，点击前排除用户切页、弹窗和按钮位置变化。
                latest = self._shot()
                if cv2.absdiff(frame, latest).mean() > 6:
                    return False
                if self._recognize_checked(latest) != (state, fresh_rect):
                    return False
        if state == "defeat_retry" and not self._retry_allowed():
            raise FarmStop("本轮未核对活动、关卡和癫狂难度，禁止重新战斗。")
        if state == "s4_diaocha" and not (self.stage_verified or self._verify_stage("team", frame)):
            raise FarmStop("队伍页无法核对所选活动、关卡或难度。")
        x, y = self._click_target(fresh_rect, offset)
        w, h = self.frame_size
        if not (0 <= x < w and 0 <= y < h):
            raise FarmStop(f"「{label}」的坐标超出画面。")
        if self.humanize and not self.round_failed:
            x, y = click_point(state, (x, y))
        if not self._tap(x, y, label):
            return False
        if state == "s7_tiaozhan" and verify_challenge and self.startup.activity.difficulty == "癫狂":
            self.retry_target = (self.startup.activity, self.startup.stage, self.startup.target)
        if state in ("s7_tiaozhan", "s1_zhuzhan", "s2_xuanze_header", "s3_shangchang", "s4_diaocha"):
            self.timer.start()
        self.log(f"状态={state}，复核通过，点击 [{label}] @ ({x},{y})")
        return True

    def _check_activity_step(self, state):
        if not self.custom or self.activity is None:
            return
        if state == "s4b_choice" and not self.activity.has_choice:
            raise FarmStop(f"「{self.activity.name}」无需选卡，出现意外选卡页，停止点击。")
        if state in FAILURE_ACTIONS and self.activity.difficulty != "癫狂":
            raise FarmStop(f"「{self.activity.name}」出现复活或失败提示，保留现场，不自动重挑。")

    confirming_update = False
    adopt_regular_battle = False
    retryable_steps = frozenset()

    def pacing_ready(self):
        return not self.hard_stop and self.wait_if_paused()

    def loop(self):
        removed, freed = prune_screenshots(DBG)
        if removed:
            self.log(f"已清理 {removed} 张过期现场截图，释放 {freed / 1048576:.1f} MB。")
        clock = getattr(self, 'active_time', time.monotonic)
        self.retry_target = None
        after_investigation = ("s4b_choice", "battle_off", "battle_on", "s6_wancheng", *FAILURE_ACTIONS)
        transitions = {
            "s1_zhuzhan": ("s2_xuanze_header", "s3_shangchang"),
            "s2_xuanze_header": ("s3_shangchang", "assist_refresh", "assist_close"),
            "assist_refresh": ("s2_xuanze_header", "s3_shangchang"),
            "assist_close": ("s1_zhuzhan",),
            "s3_shangchang": ("s4_diaocha",),
            "s4_diaocha": ("covenant_confirm", *after_investigation),
            "covenant_confirm": ("covenant_confirm", *after_investigation),
            "s4b_choice": ("battle_off", "battle_on", "s6_wancheng", *FAILURE_ACTIONS),
            "battle_off": ("battle_on", "s6_wancheng", *FAILURE_ACTIONS),
            "s6_wancheng": ("s7_tiaozhan", "activity_return"),
            "s7_tiaozhan": ("s1_zhuzhan", "s4_diaocha"),
            "revive_cancel": ("defeat_retry", "failure_exit"),
            "defeat_retry": ("s4b_choice", "battle_off", "battle_on", "s1_zhuzhan", "s4_diaocha",
                             "s7_tiaozhan", "activity_return", *FAILURE_ACTIONS),
            "failure_exit": ("s7_tiaozhan", "activity_return"),
        }
        pending = None
        watch = None
        self.auto_deadline = None
        retry_at, retries = 0, 0
        assist_refreshes = 0
        refreshed = False
        assist_ready_at = 0.0
        owned_battle = False
        challenge_clicked = False
        auto_clicked = False
        failed_retries = 0
        interacted = False
        previous = None
        stable = 0
        last_known = None
        deadline = clock() + STEP_TIMEOUT

        def after_recover(reached):
            """恢复后重置识别状态；按落点决定是否保留本轮战斗归属。"""
            nonlocal pending, previous, stable, last_known, deadline, watch
            watch = None
            self.auto_deadline = None
            nonlocal owned_battle, challenge_clicked, auto_clicked, failed_retries, interacted
            pending, previous, stable, last_known = None, None, 0, None
            self.awaiting_investigation = False
            if reached == "entry":
                self.retry_target = None
                owned_battle = challenge_clicked = auto_clicked = False
                failed_retries = 0
                self.stage_verified = True
                deadline = clock() + STEP_TIMEOUT
            else:
                if reached in ("team", "adopted_team"):
                    if reached == "adopted_team":
                        self.retry_target = None
                        owned_battle = interacted = False
                        self.round_started = self.round_counted = False
                    self.stage_verified = True
                    challenge_clicked = True
                elif reached == "adopted_battle":
                    self.retry_target = None
                    owned_battle = challenge_clicked = interacted = True
                auto_clicked = False
                deadline = clock() + (AUTO_CONFIRM_SECONDS if reached in ("battle", "adopted_battle") else STEP_TIMEOUT)

        def recover_current(reason, initial=False):
            if not self.custom:
                if reason == "更新提示":
                    self.handle_game_update()
                    raise FarmStop("游戏已更新并点击进入大学。常规模式请手动选到目标编队后重新开始。")
                raise FarmStop(reason)
            try:
                after_recover(self.recover(reason, owned_battle, challenge_clicked, initial=initial))
            finally:
                if self.startup is not None:
                    self.startup.recovery_deadline = None

        def open_entry(*, paced=False):
            """导航到已核对的关卡入口；失败时先尝试衔接，能衔接上就交给主循环。"""
            self.retry_target = None
            if not self.custom:
                raise FarmStop("无法核对并返回所选关卡，请在游戏中进入目标关卡的编队界面。")
            try:
                if paced:
                    self.startup.open_stage(paced=True)
                else:
                    self.startup.open_stage()
            except UpdateNeeded:
                recover_current("更新提示")
                return
            except InputWaitTimeout:
                raise
            except FarmStop as error:
                if self.hard_stop:
                    raise
                recover_current(str(error))
                return
            self.stage_verified = True

        def pace(seconds):
            nonlocal deadline, retry_at
            started = clock()
            try:
                return interruptible_wait(seconds, self.pacing_ready)
            finally:
                elapsed = clock() - started
                deadline += elapsed
                retry_at += elapsed
                if self.auto_deadline is not None:
                    self.auto_deadline += elapsed

        self.log(f"{self.mode} 从当前画面开始，目标 {self.total_runs} 次")
        try:
            if self.custom:
                verify_selection(self.activity, self.stage)
            self.prepare_startup("启动并核对关卡" if self.custom else "识别当前画面")
            if not self.custom:
                self.stage_verified = True
                deadline = clock() + STEP_TIMEOUT
            else:
                owned_battle = challenge_clicked = self.load_round()
                interacted = owned_battle
                if self.done < self.total_runs:
                    recover_current("启动并核对关卡", initial=True)
            # 启动时接手的旧结算沿用原计数逻辑，跳过拟人等待。
            handled_settlement = self.done
            while not self.hard_stop and self.done < self.total_runs:
                if self.pause:
                    paused_at = clock()
                    if not self.wait_if_paused():
                        break
                    paused_for = clock() - paused_at
                    deadline += paused_for
                    retry_at += paused_for
                    if self.auto_deadline is not None:
                        self.auto_deadline += paused_for
                    previous, stable = None, 0
                try:
                    frame = self._shot()
                except UpdateNeeded:
                    recover_current("更新提示")
                    continue
                except InputWaitTimeout:
                    raise
                except FarmStop as error:
                    if self.hard_stop:
                        raise
                    recover_current(str(error))
                    continue
                state, rect = self._recognize_checked(frame)
                if (state == "unknown" and pending in ("s6_wancheng", "defeat_retry", "failure_exit")
                        and self.startup.activity_page(frame)):
                    state = "activity_return"
                if state != previous:
                    self.log(f"画面={state}，等待确认={pending or '无'}")
                stable = stable + 1 if state == previous else 1
                previous = state
                if self.auto_deadline is not None and clock() >= self.auto_deadline:
                    raise FarmStop(f"AUTO 在 {AUTO_CONFIRM_SECONDS} 秒内未确认亮起，已补点 {retries} 次，停止并留图。")
                if clock() >= deadline:
                    recover_current(f"画面={state}，等待「{pending or last_known or '可识别画面'}」超时")
                    continue
                unclear = state in ("unknown", "ambiguous", "battle_unknown")
                if unclear and (pending == "battle_off" or last_known == "battle"):
                    if watch is None:
                        watch = BattleWatch()
                        watch.next_check = clock() + 10
                    reason = watch.check(self, frame, clock())
                    if reason == "返回游戏登录页":
                        recover_current(reason)
                        continue
                    if reason:
                        raise FarmStop(f"战斗中连续两次确认{reason}，保留现场，请手动检查。")
                else:
                    watch = None
                if stable < 2 or unclear:
                    time.sleep(.7)
                    continue
                self._check_activity_step(state)
                if state == "covenant_confirm":
                    if not self.awaiting_investigation or pending not in ("s4_diaocha", "covenant_confirm"):
                        raise FarmStop("未确认本轮刚点击调查，保留战前弹窗。")
                    review_start = clock()
                    approved = self._review_investigation(frame)
                    deadline += clock() - review_start
                    if not approved:
                        time.sleep(.6)
                        continue
                elif state in after_investigation:
                    self.awaiting_investigation = False
                if state == "s2_xuanze_header" and pending in ("s2_xuanze_header", "assist_refresh"):
                    if clock() < assist_ready_at:
                        time.sleep(.5)
                        continue
                    if pending == "s2_xuanze_header":
                        if not refreshed and assist_refreshes >= MAX_ASSIST_REFRESHES:
                            raise FarmStop(f"已刷新并关闭重开助战 {assist_refreshes} 轮，上场仍未亮起。")
                        state = "assist_close" if refreshed else "assist_refresh"
                # 结算页稳定出现即视为完成一次。闪退发生在点击「完成调查」之后也不会漏计，
                # 恢复后重新看到同一结算页则因 round_counted 已置位而不会重复计数。
                if state == "s6_wancheng" and not self.round_counted:
                    self.retry_target = None
                    if not (interacted and (owned_battle or not challenge_clicked)):
                        if not challenge_clicked:
                            self.round_counted = True
                        # 接手时画面就停在上一批的结算页，只推进，不算本批完成。
                        self.log("接手时已在结算页，只推进不计完成。")
                    else:
                        self.count_round("成功结算", owned_battle)
                        if self.done >= self.total_runs:
                            break
                if self.humanize and state == "s6_wancheng" and self.done > handled_settlement:
                    handled_settlement = self.done
                    seconds = victory_delay()
                    self.log(f"战斗胜利，拟人等待 {seconds:.1f} 秒")
                    try:
                        if not pace(seconds):
                            break
                    except UpdateNeeded:
                        recover_current("更新提示")
                    except InputWaitTimeout:
                        raise
                    except FarmStop as error:
                        if self.hard_stop:
                            raise
                        recover_current(str(error))
                    continue
                auto_retry = pending == state == "battle_off"
                retry_limit = AUTO_MAX_RETRIES if auto_retry else 2
                retry = (pending == state and (auto_retry or state in self.retryable_steps)
                         and clock() >= retry_at)
                if retry and retries >= retry_limit:
                    if auto_retry:
                        # 已用完补点次数，仍允许迟到的亮起信号，绝不再点击。
                        retry = False
                    else:
                        raise FarmStop(f"「{self.step_label}」已补点两次，画面仍未推进，请检查游戏。")
                if pending and not retry:
                    if state not in transitions[pending]:
                        time.sleep(.7)
                        continue
                    if pending == "battle_off":
                        self.auto_deadline = None
                    self.log(f"已确认 {pending} → {state}")
                    reselect = False
                    if pending == "s7_tiaozhan":
                        self.stage_verified = True
                    if pending == "s6_wancheng":
                        self.stage_verified = False
                        owned_battle = False
                        self.save_round(False)
                        challenge_clicked = auto_clicked = False
                        failed_retries = 0
                        self.round_restarts = 0
                        if self.custom:
                            reselect = state != "s7_tiaozhan" or not self._verify_stage("entry", frame)
                        elif state != "s7_tiaozhan":
                            raise FarmStop("结算后已返回活动页，未找到当前关卡的「挑战」按钮，请手动选关。")
                    if pending in ("defeat_retry", "failure_exit"):
                        if pending == "defeat_retry" and (state.startswith("battle_") or state == "s4b_choice"):
                            self.round_failed = False
                            self.round_started = state.startswith("battle_")
                            self.save_round(True)
                        if state in ("s7_tiaozhan", "activity_return"):
                            self.retry_target = None
                            challenge_clicked = owned_battle = False
                            self.stage_verified = False
                            reselect = state != "s7_tiaozhan" or not self._verify_stage("entry", frame)
                        elif state in ("s1_zhuzhan", "s4_diaocha"):
                            self.stage_verified = True
                    # 可选操作复核前保留上一步，避免画面变化时丢失调查或选助战的上下文。
                    if state not in EXTRA_ACTIONS:
                        pending = None
                        last_known = None
                    if reselect:
                        open_entry(paced=self.humanize and not self.round_failed)
                        previous, stable = None, 0
                        deadline = clock() + STEP_TIMEOUT
                        continue
                battle = state.startswith("battle_")
                if battle:
                    if not self.custom and self.adopt_regular_battle and not owned_battle:
                        owned_battle = True
                        self.retry_target = None
                        self.log("接手当前战斗，核对 AUTO 状态。")
                    interacted = True
                if battle and owned_battle:
                    if not self.round_started:
                        self.round_started = True
                        self.save_round(True)
                    if state == "battle_on":
                        auto_clicked = True
                group = "battle" if battle else state
                if last_known != group:
                    if state == "battle_on":
                        self.log("已连续确认 AUTO 亮起，等待战斗结算，后续不再补点。")
                    deadline = clock() + (BATTLE_TIMEOUT if state == "battle_on" or (battle and not owned_battle)
                                          else AUTO_CONFIRM_SECONDS if battle else STEP_TIMEOUT)
                    last_known = group
                    if battle and not owned_battle:
                        self.log("已接手在途战斗，只读等待「完成调查」。")
                self.step_label = "战斗中" if battle else (
                    EXTRA_ACTIONS.get(state) or FAILURE_ACTIONS.get(state) or self._label_of[state])
                self.set_status(done=self.done, total=self.total_runs, step=self.step_label, state=RUNNING)
                if state in FAILURE_ACTIONS and not owned_battle:
                    raise FarmStop("识别到复活或失败画面，但无法确认属于本轮，停止点击。")
                if state in FAILURE_ACTIONS and not self.round_failed:
                    self.round_failed = True
                    self.save_round(False)
                if state == "defeat_retry" and not self._retry_allowed():
                    raise FarmStop("本轮未核对活动、关卡和癫狂难度，禁止重新战斗。")
                if state in ("defeat_retry", "failure_exit") and failed_retries >= MAX_FAILED_RETRIES:
                    raise FarmStop("这一轮连续失败的重试次数已到上限，已保存画面。")
                if state == "s7_tiaozhan" and challenge_clicked:
                    if not self.round_counted:
                        raise FarmStop("本轮已点过「挑战」，结算未确认，停止点击。")
                    challenge_clicked = owned_battle = auto_clicked = False
                    self.round_restarts = 0
                if state == "battle_off" and auto_clicked and not retry:
                    time.sleep(.7)
                    continue
                if state in transitions and (not battle or owned_battle):
                    try:
                        if (self.humanize and not retry and state in PACED_ACTIONS
                                and (not self.round_failed or state == "s6_wancheng")):
                            if state not in ("s4b_choice", "s6_wancheng"):
                                self.timer.start()
                            if not pace(action_delay(state == "s6_wancheng")):
                                break
                        advanced = self._advance(state, rect)
                    except UpdateNeeded:
                        recover_current("更新提示")
                        continue
                    except ActionInterrupted:
                        previous, stable = None, 0
                        continue
                    except InputWaitTimeout:
                        raise
                    except FarmStop as error:
                        if self.hard_stop:
                            raise
                        recover_current(str(error))
                        continue
                    if advanced:
                        retries = retries + 1 if retry else 0
                        retry_at = clock() + (AUTO_RETRY_INTERVAL if state == "battle_off" else 4)
                        if retry:
                            self.save_screen("click_retry", try_capture=False)
                            self.log(f"状态={state}，画面未推进，重新复核后补点（{retries}/{retry_limit}）")
                        if state in ("s2_xuanze_header", "assist_refresh"):
                            assist_ready_at = clock() + ASSIST_SETTLE_SECONDS
                        if state == "assist_refresh":
                            assist_refreshes += 1
                            refreshed = True
                            self.log(f"状态=选择助战，判定依据=上场未亮起，动作=刷新后重选（{assist_refreshes}/{MAX_ASSIST_REFRESHES}）")
                        elif state == "assist_close":
                            refreshed = False
                            self.log("状态=选择助战，判定依据=刷新重选后仍未选中，动作=关闭后从编队页重开助战")
                        elif state == "s3_shangchang":
                            assist_refreshes = 0
                            refreshed = False
                        if state == "s4_diaocha":
                            self.awaiting_investigation = True
                            self.confirmed_notices.clear()
                        elif state == "covenant_confirm":
                            self.confirmed_notices.append(self.pending_notice)
                        interacted = True
                        challenge_clicked = challenge_clicked or state == "s7_tiaozhan"
                        auto_clicked = auto_clicked or state == "battle_off"
                        if state == "s7_tiaozhan":
                            # 新一轮从「挑战」开始，完成计数与同轮重挑预算都重新起算。
                            self.round_restarts = 0
                        if state in ("defeat_retry", "failure_exit"):
                            failed_retries += 1
                            self.round_restarts = 0
                            auto_clicked = False
                            self.log(f"调查失败不计完成，开始第 {failed_retries} 次重试。")
                        if state == "s4_diaocha":
                            owned_battle = True
                            self.round_counted = self.round_failed = self.round_started = False
                            self.save_round(True)
                            self.stage_verified = False
                        pending = state
                        if state == "battle_off":
                            if self.auto_deadline is None:
                                self.auto_deadline = clock() + AUTO_CONFIRM_SECONDS
                                self.log(f"等待 AUTO 亮起，限 {AUTO_CONFIRM_SECONDS} 秒，最多补点 {AUTO_MAX_RETRIES} 次。")
                            self.step_label = "确认 AUTO 开启"
                            self.set_status(step=self.step_label, state=RUNNING)
                            deadline = self.auto_deadline
                        elif state in ("s4_diaocha", "covenant_confirm", "s4b_choice", "defeat_retry"):
                            deadline = clock() + AUTO_TIMEOUT
                        else:
                            deadline = clock() + VERIFY_TIMEOUT
                        previous, stable = None, 0
                time.sleep(.7)
            if self.done >= self.total_runs:
                self.save_round(False)
        except Exception as error:
            self.handle_error(error)
        self.state = FINISHED if self.done >= self.total_runs else ABORTED
        self.set_status(state=self.state, done=self.done, total=self.total_runs, step=self.step_label)

    def save_screen(self, tag, *, try_capture=True):
        if try_capture and not self.current_frame and self.device is not None:
            try:
                self.last_frame = self.capture_scene()
                self.current_frame = True
            except Exception as error:
                self.log(f"无法获取当前画面：{error}")
        if self.last_frame is None:
            self.log("无可留存的游戏画面。")
            return
        if not self.current_frame:
            tag += "_historical"
        filename = DBG / f"steam_{tag}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.png"
        try:
            cv2.imencode(".png", self.last_frame)[1].tofile(str(filename))
        except (OSError, cv2.error) as error:
            self.log(f"保存截图失败：{error}")
        else:
            self.screenshot_path = filename
            self.log(f"现场截图：{filename}")

    def handle_error(self, error):
        self.notice = str(error) if isinstance(error, FarmStop) else "刷本异常，请查看日志。"
        self.log(f"状态={self.step_label}，判定依据={self.notice}，动作=停止点击")
        self.current_frame = False
        self.save_screen("update" if isinstance(error, UpdateNeeded) else "stopped")
        if not isinstance(error, FarmStop):
            super().handle_error(error)
