import cv2
import numpy as np
from core.errors import FarmStop
from dataclasses import dataclass
from paths import GAME_TEMPLATES as MODE_TEMPLATES


REF_W, REF_H = 1920, 1080

@dataclass(frozen=True)
class FrameView:
    """将模板坐标与当前截图中的游戏区域对应起来。"""

    left: int
    top: int
    width: int
    height: int
    ref_width: int
    ref_height: int

    @classmethod
    def from_image(cls, frame, ref_size, *, allow_portrait=False, allow_bars=False):
        height, width = frame.shape[:2]
        ref_width, ref_height = ref_size
        if allow_portrait and height > width:
            ref_width, ref_height = ref_height, ref_width
        ratio = ref_width / ref_height
        if min(width, height) >= 720 and abs(width / height - ratio) <= .02 * ratio:
            return cls(0, 0, width, height, ref_width, ref_height)
        if allow_bars and min(width, height) >= 720:
            cropped_width = min(width, round(height * ratio))
            cropped_height = min(height, round(width / ratio))
            left, top = (width - cropped_width) // 2, (height - cropped_height) // 2
            right, bottom = left + cropped_width, top + cropped_height
            bars = (frame[:top], frame[bottom:]) if top else (frame[:, :left], frame[:, right:])
            view = frame[top:bottom, left:right]
            # 只接受两侧都有黑边且中间确实有画面的居中游戏区域。
            if (min(cropped_width, cropped_height) >= 720
                    and all(bar.size and np.mean(np.max(bar, axis=2) <= 12) >= .995 for bar in bars)
                    and np.mean(np.max(view, axis=2) > 24) >= .02):
                return cls(left, top, cropped_width, cropped_height, ref_width, ref_height)
        raise FarmStop(f"当前画面为 {width}×{height}，无法确认支持的游戏画面范围。")

    def image(self, frame):
        cropped = frame[self.top:self.top + self.height, self.left:self.left + self.width]
        if (self.width, self.height) == (self.ref_width, self.ref_height):
            return cropped
        interpolation = cv2.INTER_AREA if self.width > self.ref_width else cv2.INTER_LINEAR
        return cv2.resize(cropped, (self.ref_width, self.ref_height), interpolation=interpolation)

    def point(self, x, y):
        if not (0 <= x < self.ref_width and 0 <= y < self.ref_height):
            raise FarmStop("点击或滑动位置超出已确认的游戏画面。")
        actual_x = min(self.width - 1, round(x * self.width / self.ref_width))
        actual_y = min(self.height - 1, round(y * self.height / self.ref_height))
        return self.left + actual_x, self.top + actual_y
