"""AUTO 文字定位、裁切处理和浅色背景复核。只返回识别结果。"""
import cv2
import numpy as np
from recognition.matching import CONFIDENCE, _find_at_scale


# AUTO 字样在原 132×75 模板里的范围。按比例裁剪以兼容已有缩放模板。
AUTO_TEXT_BOX = (5 / 132, 28 / 75, 101 / 132, 59 / 75)
# ============================================================================
# 【临时兼容 · 2026-12-14】战斗画面被游戏放大裁切时的 AUTO 兜底定位
#   症状：战斗 HUD 排得比窗口大一圈，四周被裁，左下角 AUTO 左侧跑到画面外
#        （实测按钮左上角 x≈-12，正常应是 x≈38）。主界面和关卡页不受影响。
#   原因：游戏自身渲染问题，改窗口尺寸、分辨率、开关副屏都复现。
#   做法：正常匹配未达 0.82 时，把 AUTO 模板左边逐级裁掉再比对，并要求按钮
#        确实贴着画面左边，点击点落在可见部分。
#   何时可以删除：游戏修好排版后，正常匹配直接命中，这段不会再触发；日志里
#        也不再出现「AUTO 左侧被裁切」。届时整块（常量 + _auto_rect + 裁切
#        循环）可一起删掉，不影响其他识别。
# ============================================================================
AUTO_CLIPPED_CONFIDENCE = 0.90
AUTO_CLIPPED_EDGE = 2        # 按钮左上角贴到画面左边才算被裁切

AUTO_ON_RATIO = 0.060      # 文字变亮后，灰度 >150 的像素占比
AUTO_OFF_RATIO = 0.020     # 中间区间视为暂时看不清


def auto_state(screen, rect):
    """按钮已定位时，根据 AUTO 字样亮度判定开启、关闭或看不清。"""
    x, y, w, h = rect
    bx1 = x + round(w * 0.015)
    bx2 = x + round(w * 0.758)
    by1 = y + round(h * 0.267)
    by2 = y + round(h * 0.827)
    reg = screen[max(0, by1):by2, max(0, bx1):bx2]
    if reg.size == 0:
        return "unknown"
    g = cv2.cvtColor(reg, cv2.COLOR_BGR2GRAY)
    ratio = float((g > 150).mean())
    if ratio >= AUTO_ON_RATIO:
        return "on"
    return "off" if ratio <= AUTO_OFF_RATIO else "unknown"

def locate_auto(frame, template, region, x0, y0, clipped):
    ht, wt = template.shape[:2]
    l, t, r, b = AUTO_TEXT_BOX
    dx, dy = round(wt * l), round(ht * t)
    text = template[dy:round(ht * b), dx:round(wt * r)]
    gray_region = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    gray_text = cv2.cvtColor(text, cv2.COLOR_BGR2GRAY)
    rect, score = _find_at_scale(gray_region, gray_text, 1)
    if rect is not None and score >= CONFIDENCE:
        x, y, _, _ = rect
        return _auto_rect(x + x0 - dx, y + y0 - dy, wt, ht), score
    # 【临时兼容】战斗画面被放大裁切时整块模板对不上，左侧逐级裁掉后再比对。
    # 游戏修好排版后正常匹配就会命中，这段不会触发，可整块删除。
    if clipped is None:
        if rect is None:
            return None, score
        return (rect[0] + x0 - dx, rect[1] + y0 - dy, wt, ht), score
    best = None
    lit = []
    for cut in range(8, gray_text.shape[1] // 2, 4):
        scores = cv2.matchTemplate(gray_region, gray_text[:, cut:], cv2.TM_CCOEFF_NORMED)
        _, cut_score, _, (x, y) = cv2.minMaxLoc(scores)
        left = x - (dx + cut)
        # 亮字在裁切后可能只有 0.85。两段不同长度文字必须落在同一位置，
        # 仅允许确认已开启，不能用放宽的分数触发点击。
        if cut_score >= CONFIDENCE and -20 <= left <= AUTO_CLIPPED_EDGE and abs(y + y0 - dy - 716) <= 8:
            candidate = (left + x0, y + y0 - dy, wt, ht)
            if auto_state(frame, candidate) == "on":
                lit.append((cut, cut_score, candidate))
        if cut_score >= AUTO_CLIPPED_CONFIDENCE and left <= AUTO_CLIPPED_EDGE and (
                best is None or cut_score > best[0]):
            best = cut_score, _auto_rect(left + x0, y + y0 - dy, wt, ht)
    if best is None:
        for cut, value, candidate in lit:
            if any(other >= cut + 12 and abs(candidate[0] - pos[0]) <= 2
                   and abs(candidate[1] - pos[1]) <= 2 for other, _, pos in lit):
                best = value, candidate
                break
    if best is not None:
        clipped()
        return best[1], best[0]
    if rect is None:
        return None, score
    x, y, _, _ = rect
    return (x + x0 - dx, y + y0 - dy, wt, ht), score


def _auto_rect(left, top, width, height):
    """按钮被裁到画面外时，把判定框往右收回，保证点击点仍落在可见部分。"""
    if left + width // 2 < 6:
        left = 6 - width // 2
    return left, top, width, height

def faded_auto(screen, base):
    """浅色背景透过 AUTO 时，去掉缓慢变化的背景后复核对不上整块的按钮。

    雪地和白雾会让背景亮进按钮里，灰度互相关整体失真，但 AU、TO 和整行
    轮廓还在。只查未裁切按钮所在的小区域，位置和整块模板对不上就不认，
    亮灭仍由 auto_state 判断。Steam 与模拟器两个后端都走这里。
    """
    if screen.shape[:2] != (1080, 1920):
        return None

    def detail(image):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        return gray.astype(np.float32) - cv2.GaussianBlur(gray, (11, 11), 0)

    region = detail(screen[705:785, 25:152])
    template = detail(base)
    peaks = []
    for x, y, w, h, minimum in ((4, 21, 72, 23, .75), (6, 23, 32, 19, .74), (38, 23, 34, 19, .74)):
        scores = cv2.matchTemplate(region, template[y:y + h, x:x + w], cv2.TM_CCOEFF_NORMED)
        _, score, _, (px, py) = cv2.minMaxLoc(scores)
        if score < minimum:
            return None
        peaks.append((px + 25 - x, py + 705 - y))
    left, top = peaks[0]
    if (abs(left - 38) <= 5 and abs(top - 716) <= 5
            and all(abs(x - left) <= 1 and abs(y - top) <= 1 for x, y in peaks)):
        return (left, top, template.shape[1], template.shape[0]), screen
    return None
