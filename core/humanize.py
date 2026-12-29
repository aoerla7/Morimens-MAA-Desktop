"""可选的刷本操作节奏和点击位置。"""
import random
import time

from recognition.screen import REF_H, REF_W


# 根据固定回放图中可见按钮的内侧划定，使用 1920×1080 坐标。
# 只在原识别点落入对应区域时随机，模板尺寸和搜索范围均不参与计算。
SAFE_CLICK_AREAS = {
    "s4_diaocha": ((1572, 963, 1730, 1001),),
    "s6_wancheng": ((1575, 975, 1743, 1011),),
    "s7_tiaozhan": ((1648, 950, 1766, 984),),
    "activity_entry": ((1565, 956, 1745, 994),),
    "fixed_stage_card": (
        (100, 238, 272, 276), (530, 238, 702, 276),
        (959, 238, 1133, 276), (1396, 238, 1568, 276),
    ),
}


def click_point(action, point):
    x, y = point
    for left, top, right, bottom in SAFE_CLICK_AREAS.get(action, ()):
        if not (0 <= left < x < right < REF_W and 0 <= top < y < bottom < REF_H):
            continue
        dx = min(x - left, right - x)
        dy = min(y - top, bottom - y)
        return (x + round(random.triangular(-dx, dx, 0)),
                y + round(random.triangular(-dy, dy, 0)))
    return point


def victory_delay():
    roll = random.random()
    for cutoff, low, high in ((.15, .5, 3), (.45, 3, 8), (.80, 8, 18), (.95, 18, 35), (1, 35, 90)):
        if roll < cutoff:
            return random.uniform(low, high)


def action_delay(settlement=False):
    return random.uniform(.2, .8) if settlement else random.uniform(.3, 1.0)


def interruptible_wait(seconds, ready):
    # ready 负责暂停和窗口查看。只扣除实际运行的短等待。
    while ready():
        if seconds <= 0:
            return True
        started = time.monotonic()
        interval = min(seconds, .2)
        time.sleep(interval)
        seconds -= max(interval, time.monotonic() - started)
    return False
