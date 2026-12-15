"""外部活动目录。只接收文字和识别区域，禁止配置任意动作。"""
from dataclasses import dataclass
import json
from pathlib import Path
import re

from paths import ACTIVITIES_DIR, ROOT
HERE = ROOT
PAGES = {"event": ["name", "entry"], "map": ["entry", "stage"],
         "detail": ["stage", "stage", "challenge"]}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_object(path):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            require(key not in obj, f"重复字段 {key}")
            obj[key] = value
        return obj

    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    require(isinstance(data, dict), f"{path.name} 顶层应为对象")
    return data


def region(rect, offset=0):
    require(isinstance(rect, list) and len(rect) == 4 and all(type(n) is int for n in rect),
            "区域必须是四个整数")
    x, y, width, height = rect
    x += offset
    require(0 <= x < x + width <= 1920 and 0 <= y < y + height <= 1080, "识别区域越界")
    return [x, y, width, height]


def label(text):
    return isinstance(text, str) and 0 < len(text) <= 80 and text == text.strip() and text.isprintable()


@dataclass(frozen=True)
class Pack:
    info: dict
    rules: dict

    def stage(self, index):
        stages = self.info["stages"]
        require(type(index) is int and 1 <= index <= len(stages), "关卡序号越界")
        return stages[index - 1]

    def nodes(self, page, index):
        """编译成 MaaFw 5.10 的只读节点，卡片区域按关卡平移。"""
        stage = self.stage(index)
        require(not stage.get("locked"), "关卡配置锁定")
        texts = {"name": self.info["name"], "entry": self.info["entry"],
                 "stage": stage["name"], "challenge": "挑战"}
        nodes = {"Begin": {}, "Unknown": {}}
        prev = "Begin"
        for i, (field, rect) in enumerate(self.rules["pages"][page]):
            key = f"{page}_{i}_{field}"
            offset = stage["x"] if page == "map" and field == "stage" else 0
            nodes[prev].update(next=[key], timeout=self.rules["timeout_ms"], on_error=["Unknown"])
            nodes[key] = {"recognition": "OCR", "roi": region(rect, offset),
                          "expected": ["^" + re.escape(texts[field]) + "$"],
                          "threshold": self.rules["threshold"]}
            prev = key
        for node in nodes.values():
            node.update(action="DoNothing", pre_delay=0, post_delay=0)
        return nodes, prev


def load(folder):
    info = read_object(folder / "activity.json")
    rules = read_object(folder / "pipeline.json")
    require(set(info) == {"id", "name", "entry", "default_drops", "difficulty",
                          "has_choice", "choice_verified", "stages"}, "活动字段不完整或含未知字段")
    require(info["id"] == folder.name and re.fullmatch("[a-z][a-z0-9_]*", folder.name), "活动 ID 与目录不符")
    require(label(info["name"]) and label(info["entry"]), "名称或入口为空")
    require(info["difficulty"] == "", "当前配置只支持无难度选择的活动")
    require(all(type(info[k]) is bool for k in ("has_choice", "choice_verified")), "选卡标记应为布尔值")
    require(type(info["default_drops"]) is int and info["default_drops"] > 0, "默认掉落次数无效")
    require(set(rules) == {"threshold", "timeout_ms", "pages", "map_drops", "map_lock", "detail_drops"},
            "识别配置字段错误")
    require(type(rules["threshold"]) in (float, int) and .8 <= rules["threshold"] <= 1, "阈值无效")
    require(type(rules["timeout_ms"]) is int and 100 <= rules["timeout_ms"] <= 10000, "超时无效")
    require(isinstance(rules["pages"], dict) and set(rules["pages"]) == set(PAGES), "页面不全")
    for page, expected in PAGES.items():
        checks = rules["pages"][page]
        require(isinstance(checks, list) and len(checks) == len(expected), "页面校验项不全")
        for pair, key in zip(checks, expected):
            require(isinstance(pair, list) and len(pair) == 2 and pair[0] == key, "页面校验顺序错误")
            region(pair[1])
    region(rules["detail_drops"])
    require(isinstance(info["stages"], list) and info["stages"], "缺少关卡")
    names = set()
    last_right = 0
    for index, stage in enumerate(info["stages"]):
        require(isinstance(stage, dict) and set(stage) in ({"name", "x"}, {"name", "x", "locked"}),
                "关卡字段无效")
        x = stage["x"]
        require(type(x) is int and x >= 0, "卡片位置无效")
        left, _, width, _ = region(rules["pages"]["map"][1][1], x)
        require(left >= last_right, "卡片区域重叠或顺序错误")
        last_right = left + width
        region(rules["map_drops"], x)
        if "locked" in stage:
            require(stage["name"] is None and label(stage["locked"]), "锁定关卡描述无效")
            region(rules["map_lock"], x)
        else:
            require(len(names) == index, "锁定关卡必须排在最后")
            require(label(stage["name"]) and stage["name"] not in names, "关卡重名或缺少名称")
            names.add(stage["name"])
    require(names, "没有可用关卡")
    return Pack(info, rules)


def discover(base=ACTIVITIES_DIR):
    packs, errors = {}, {}
    try:
        folders = sorted(base.iterdir())
    except OSError as error:
        return {}, {str(base): str(error)}
    for folder in folders:
        if not folder.is_dir():
            continue
        try:
            pack = load(folder)
            require(all(p.info["name"] != pack.info["name"] for p in packs.values()), "活动重名")
            packs[folder.name] = pack
        except (OSError, ValueError, RecursionError) as exc:
            errors[folder.name] = str(exc)
    return packs, errors
