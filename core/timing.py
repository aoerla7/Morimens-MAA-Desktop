"""本次任务的计时。只由刷本线程写入，界面读取不可变快照。"""
import math
from time import monotonic
from datetime import datetime
from typing import NamedTuple


def duration(seconds):
    if seconds is None:
        return "--"
    minutes, sec = divmod(round(seconds), 60)
    return f"{minutes}分{sec:02}秒"


def finish_label(end, now):
    days = (end.date() - now.date()).days
    prefix = {0: "今天", 1: "明天"}.get(days, end.strftime("%m/%d"))
    return f"{prefix} {end:%H:%M}"


class Timing(NamedTuple):
    last: float | None = None
    mean: float | None = None
    anchor: float | None = None
    held: float | None = None
    completed: datetime | None = None

    def labels(self, left, stopped=False, *, tick=None, now=None):
        now = now or datetime.now()
        pair = duration(self.last), duration(self.mean)
        if self.completed:
            return *pair, "0分钟", finish_label(self.completed, now)
        if stopped or self.mean is None or left <= 0:
            return *pair, "--", "--"
        tick = monotonic() if tick is None else tick
        elapsed = (self.held if self.held is not None else tick) - self.anchor
        # 单局超出均值时，仍为后面的完整局数预留时间。
        if left > 10**9:
            return *pair, "超过1年", "--"
        seconds = self.mean * (left - 1) + max(0, self.mean - elapsed)
        hours, minutes = divmod(math.ceil(seconds / 60), 60)
        if hours > 8760:
            return *pair, "超过1年", "--"
        if hours >= 100:
            remaining = f"{hours // 24}天{hours % 24}小时"
        elif hours:
            remaining = f"{hours}小时{minutes:02}分"
        else:
            remaining = f"{minutes}分钟" if minutes else "不足1分"
        if self.held is not None:
            return *pair, remaining, "已暂停"
        if seconds <= 0:
            return *pair, "--", "等待结算"
        end = datetime.fromtimestamp(now.timestamp() + seconds)
        return *pair, remaining, finish_label(end, now)


class RoundTimer:
    def __init__(self):
        self.stats = Timing()
        self.samples = 0
        self.pauses = set()

    def start(self):
        if self.stats.anchor is None:
            self.stats = self.stats._replace(anchor=monotonic())

    def pause(self, reason, enabled):
        if enabled:
            if not self.pauses:
                self.stats = self.stats._replace(held=monotonic())
            self.pauses.add(reason)
        elif reason in self.pauses:
            self.pauses.remove(reason)
            if not self.pauses:
                anchor = self.stats.anchor
                if anchor is not None:
                    anchor += monotonic() - max(anchor, self.stats.held)
                self.stats = self.stats._replace(anchor=anchor, held=None)
        return self.stats

    def settle(self, final):
        now = monotonic()
        old = self.stats
        mean, last = old.mean, None
        if old.anchor is not None:
            last = max(0, (old.held if old.held is not None else now) - old.anchor)
            self.samples += 1
            mean = ((mean or 0) * (self.samples - 1) + last) / self.samples
        self.stats = Timing(last, mean, now, old.held, datetime.now() if final else None)
        return self.stats
