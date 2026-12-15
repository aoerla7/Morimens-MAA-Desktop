from core.battle import BattleWorker
from core.errors import (
    MuMuActionInterrupted,
    MuMuAndroidRecoveryTimeout,
    MuMuOffline,
    MuMuStop,
    MuMuTransportError,
    UpdateNeeded,
)
from core.watch import BattleWatch
from farm_core import CONFIDENCE, DBG, FINISHED, FarmWorker, RUNNING, prune_screenshots
from platforms.mumu.device import GAME_PACKAGE, MuMuADB, find_mumu_root, validate_mumu_root
from platforms.mumu.recovery import AndroidRecovery
from recognition.auto import AUTO_CLIPPED_CONFIDENCE, AUTO_CLIPPED_EDGE
from recognition.battle import UpdatePrompt, _find_in_area
from recognition.screen import FrameView, MODE_TEMPLATES, REF_H, REF_W


MUMU_REGULAR = "常规活动（模拟器后台）"
MUMU_CUSTOM = "自定义活动（模拟器后台）"

MUMU_MODES = (MUMU_REGULAR, MUMU_CUSTOM)


class MuMuFarmWorker(AndroidRecovery, BattleWorker):
    # 模拟器战斗画面同样会出现战斗 HUD 被游戏放大裁切，与 Steam 共用裁切兜底。
    allow_clipped_auto = True

    def __init__(self, total_runs, log_cb, status_cb, *, mode=MUMU_REGULAR, device=None,
                 activity=None, stage=2, mumu_root=None):

        if mode not in MUMU_MODES:
            raise MuMuStop("无效的模拟器模式。")

        super().__init__(total_runs, log_cb, status_cb, mode=mode, custom=mode == MUMU_CUSTOM,
                         source="mumu", device=device, activity=activity, stage=stage)
        self.mumu_root = mumu_root

    def _shot(self):
        self.current_frame = False
        if self.device is None:
            self.device = MuMuADB(self.mumu_root, log=self.log, on_offline=self.record_adb_offline)
            self.log(f"MuMu 实例 {self.device.index}，ADB {self.device.serial}")

        return super()._shot()

    def resume_scope(self):
        return [self.device.serial, list(self.device.identity), self.startup.activity.name,
                self.stage, self.startup.target, self.total_runs]

    def prepare_startup(self, step):
        from mumu_startup import Startup, TULU

        self.step_label = step
        self.set_status(step=step, state=RUNNING)
        if self.device is None:
            self.device = MuMuADB(self.mumu_root, log=self.log, on_offline=self.record_adb_offline)
        self.startup = Startup(
            self.device, self.log, activity=self.activity or TULU, stage=self.stage,
            ready=lambda: not self.hard_stop and self.wait_if_paused(),
            can_click=lambda: not (self.hard_stop or self.pause),
            recognize_farm=self._recognize_checked,
        )

    def record_adb_offline(self):
        self.current_frame = False
        self.log("ADB 离线期间无法获取当前画面，留存最近一帧。")
        self.save_screen("adb_offline", try_capture=False)

    def capture_scene(self):
        self.device.assert_instance()
        return self.device.android_screenshot()


def diagnose_mumu(log, mode=MUMU_REGULAR):
    try:
        worker = MuMuFarmWorker(1, log, lambda _: None, mode=mode)
        frame = worker._shot()
        state, _ = worker._recognize_checked(frame)
        log(f"MuMu 画面状态：{state}")
        for name, label, _ in worker.steps:
            _, score = _find_in_area(frame, name, worker._tpl(name, worker.scale))
            mark = " ✓" if score >= CONFIDENCE else ""
            log(f"  {label} {score:.3f}{mark}")
    except (MuMuStop, OSError, RuntimeError) as error:
        log(f"MuMu 识别测试停止：{error}")
