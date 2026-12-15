import json
from core.timing import duration
from core.catalog import CATALOG
from core.errors import FarmStop


class RoundProgress:
    def progress_scope(self):
        scope = self.resume_scope()
        edition = CATALOG.edition(self.activity)
        # 第一期保持现有进度格式。复刻时换期数，不接手历史同名关卡。
        if edition and edition[1] > 1:
            return [*scope, *edition]
        return scope

    def load_round(self):
        try:
            record = json.loads(self.resume_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return False
        except (OSError, ValueError) as error:
            raise FarmStop(f"无法读取上轮刷本记录：{error}") from error
        if not isinstance(record, dict) or record.get("scope") != self.progress_scope():
            return False
        done, counted, started = record.get("done"), record.get("counted"), record.get("started")
        if (type(done) is not int or type(counted) is not bool
                or type(started) is not bool or not 0 <= done <= self.total_runs):
            raise FarmStop("上轮刷本记录无效，请检查现场。")
        self.done, self.round_counted, self.round_started = done, counted, started
        self.log(f"找回本实例、同关卡的刷本记录，已完成 {done}/{self.total_runs} 次。")
        return True

    def save_round(self, active):
        if not self.custom:
            return
        record = ({"scope": self.progress_scope(), "done": self.done,
                   "counted": self.round_counted, "started": self.round_started} if active else None)
        self.resume_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.resume_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.resume_path)

    def count_round(self, reason, owned_battle):
        if self.round_counted:
            return
        self.round_counted = True
        self.retry_target = None
        self.recover_events = 0
        self.done += 1
        if owned_battle:
            self.save_round(True)
        self.stage_verified = False
        stats = self.timer.settle(self.done >= self.total_runs)
        self.set_status(done=self.done, total=self.total_runs, timing=stats)
        elapsed = f"，用时 {duration(stats.last)}" if stats.last is not None else ""
        self.log(f"第 {self.done}/{self.total_runs} 次完成（{reason}）{elapsed}")
        if self.done >= self.total_runs:
            self.step_label = "结算完成"
            self.save_screen("batch_finished")
