"""只读截图控制器和本地 MaaFw OCR。无游戏、ADB 或键鼠输入接口。"""
import hashlib
import re
import time
import unicodedata

import cv2
from activity_loader import region, require
from paths import ocr_dir, prepare_maa

prepare_maa()
from maa.controller import CustomController
from maa.pipeline import JOCR, JRecognitionType
from maa.resource import Resource
from maa.tasker import Tasker
from farm_core import FarmWorker
from recognition.screen import FrameView

MODELS = {
    "det.onnx": "66c0f34caaf432553710fd9973a7134d8cf924db7109310c3d2562dcc39b209d",
    "rec.onnx": "365178802c4a5e1d7219a01d3696fbe41e968475dea9a473e9f57be2b6ef1c09",
    "keys.txt": "769e7fa79bb297b5f18d8dbd149e364a45bc61f2b3f574e5ea836f0b261c23a6",
}


def models():
    base = ocr_dir()
    for name, expected in MODELS.items():
        require((base / name).is_file(), f"OCR 模型缺失 {base / name}")
        with (base / name).open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        require(actual == expected, f"OCR 模型校验失败 {base / name}")
    return base


def drops(lines):
    """只解析带标签的个人掉落次数。分母永远来自截图。"""
    text = "".join(unicodedata.normalize("NFKC", s) for s in lines)
    match = re.fullmatch(r"剩余掉落次数[:：]?([0-9]{1,3})/([0-9]{1,3})", re.sub(r"\s", "", text))
    if not match:
        return None
    left, total = map(int, match.groups())
    return (left, total) if 0 <= left <= total and total > 0 else None


class Screenshot(CustomController):
    def connect(self):
        return True

    def request_uuid(self):
        return "offline-screenshot"

    def get_features(self):
        return 0

    def screencap(self):
        return self.image


class ActivityOCR:
    def __init__(self):
        model = models()
        self.controller = Screenshot()
        self.resource = Resource()
        self.tasker = Tasker()
        self.costs = []
        require(self.controller.post_connection().wait().succeeded, "离线控制器连接失败")
        require(self.controller.set_screenshot_use_raw_size(True), "未能固定截图尺寸")
        require(self.tasker.bind(self.resource, self.controller), "绑定资源失败")
        require(self.resource.post_ocr_model(model).wait().succeeded, "无法加载 OCR 模型")

    def frame(self, path):
        self.source = path
        image = FarmWorker._imread(path)
        self.controller.image = FrameView.from_image(image, (1920, 1080)).image(image)

    def detect(self, roi, threshold):
        start = time.perf_counter()
        job = self.tasker.post_recognition(JRecognitionType.OCR, JOCR(roi=tuple(roi), threshold=threshold),
                                           self.controller.image).wait()
        self.costs.append(1000 * (time.perf_counter() - start))
        result = job.get()
        if not result or not result.nodes or not result.nodes[0].recognition:
            return []
        hits = result.nodes[0].recognition.raw_detail.get("all", [])
        return [h for h in sorted(hits, key=lambda h: h["box"][1]) if h["score"] >= threshold]

    def read(self, roi, threshold):
        return [h["text"] for h in self.detect(roi, threshold)]

    def check(self, pack, page, index):
        nodes, target = pack.nodes(page, index)
        require(self.resource.override_pipeline(nodes), "流程加载失败")
        job = self.tasker.post_task("Begin").wait()
        result = job.get()
        actual = result.nodes if result else []
        self.trace = [n.name for n in actual]
        # on_error 也可能成功结束，必须命中整条预期路径。
        expected = [key for key in nodes if key != "Unknown"]
        return (job.succeeded and self.trace == expected and self.trace[-1] == target
                and all(n.completed and n.recognition and n.recognition.hit for n in actual[1:]))

    def card(self, pack, index):
        stage = pack.stage(index)
        rules = pack.rules
        if stage.get("locked"):
            lines = self.read(region(rules["map_lock"], stage["x"]), rules["threshold"])
            return ("locked" if stage["locked"] in lines else "unknown"), None
        if not self.check(pack, "map", index):
            return "unknown", None
        lines = self.read(region(rules["map_drops"], stage["x"]), rules["threshold"])
        count = drops(lines)
        return ("matched" if count else "unknown"), count

    def detail(self, pack, index):
        if not self.check(pack, "detail", index):
            return None
        return drops(self.read(pack.rules["detail_drops"], pack.rules["threshold"]))


class ActivityPages:
    """只读识别外部活动，仅向既有控制器提供当前画面内的导航点。"""
    def __init__(self, pack, log):
        self.pack = pack
        self.log = log
        self.engine = ActivityOCR()
        self.threshold = pack.rules["threshold"]
        self.card_count = None
        self.logged = None

    def text(self, frame, roi, name):
        self.engine.controller.image = frame
        hits = [hit for hit in self.engine.detect(roi, self.threshold) if hit["text"] == name]
        if len(hits) != 1:
            return None
        x, y, w, h = hits[0]["box"]
        return x + w // 2, y + h // 2

    def event(self, frame, index):
        info = self.pack.info
        title, entry = self.pack.rules["pages"]["event"]
        if self.text(frame, title[1], info["name"]):
            button = self.text(frame, entry[1], info["entry"])
            if button and self.engine.check(self.pack, "event", index):
                return "entry", button
            return None
        icon = self.text(frame, [0, 110, 325, 890], info["name"])
        return ("event", icon) if icon else ("scroll", None)

    def stage_list(self, frame):
        roi = self.pack.rules["pages"]["map"][0][1]
        return self.text(frame, roi, self.pack.info["entry"])

    def card(self, frame, index):
        stage = self.pack.stage(index)
        roi = region(self.pack.rules["pages"]["map"][1][1], stage["x"])
        point = self.text(frame, roi, stage["name"])
        if point:
            state, count = self.engine.card(self.pack, index)
            if state == "matched":
                self.card_count = (index, count)
                return point
        return None

    def header(self, frame, index):
        return self.text(frame, self.pack.rules["pages"]["detail"][0][1],
                         self.pack.stage(index)["name"])

    def verified(self, frame, index):
        self.engine.controller.image = frame
        count = self.engine.detail(self.pack, index)
        if count is None or (self.card_count and self.card_count != (index, count)):
            return False
        if self.logged != (index, count):
            self.log(f"已核对{self.pack.stage(index)['name']}，剩余掉落次数 {count[0]}/{count[1]}。")
            self.logged = (index, count)
        return True
