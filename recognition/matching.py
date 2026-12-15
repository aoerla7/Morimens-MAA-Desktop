"""图片读取、缩放和模板匹配。"""
import cv2
import numpy as np


CONFIDENCE = 0.82


def _imread(path):
    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)


def _resize(tpl, scale):
    h, w = tpl.shape[:2]
    nw, nh = max(8, int(round(w * scale))), max(8, int(round(h * scale)))
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    return cv2.resize(tpl, (nw, nh), interpolation=interp)


def _find_at_scale(screen, tpl, scale):
    """在给定尺度下匹配，返回 (rect, score)"""
    t = tpl if abs(scale - 1.0) < 1e-6 else _resize(tpl, scale)
    h, w = t.shape[:2]
    if h > screen.shape[0] or w > screen.shape[1]:
        return None, -1.0
    res = cv2.matchTemplate(screen, t, cv2.TM_CCOEFF_NORMED)
    _, mv, _, ml = cv2.minMaxLoc(res)
    return (ml[0], ml[1], w, h), float(mv)
