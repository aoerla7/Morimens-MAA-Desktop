"""开发资料与本期开放名单分离。配置只声明活动，不执行代码。"""
from dataclasses import dataclass

from activity_loader import discover, read_object, require
from core.errors import FarmStop
from paths import ACTIVITIES_DIR


@dataclass(frozen=True)
class Activity:
    name: str
    stages: tuple[str, ...]
    template_prefix: str = ""
    difficulty: str = "癫狂"
    has_choice: bool = True
    scroll_cards: bool = False

    def card_template(self, stage):
        if self.scroll_cards and stage == 5:
            return "card_5_full"
        return f"card_title_{stage}"

    def target_name(self, stage):
        name = self.stages[stage - 1]
        return f"{name}·{self.difficulty}" if self.difficulty else name


TULU = Activity("向未竟之国", ("雾起时", "远岸失真", "倾斜的天幕", "越过尽头", "地图的空白处"), scroll_cards=True)
XINGHAI = Activity("星海终焉·旧日战线", ("允我们在此燃尽", "准深渊咽下此躯", "愿灾殃遍及众生", "祈明日永不到来"),
                   template_prefix="xinghai_", difficulty="", has_choice=False)


BUILTINS = {"tulu": TULU, "xinghai": XINGHAI}


@dataclass
class Catalog:
    by_id: dict
    packs: dict
    active: dict
    editions: dict
    errors: dict

    def edition(self, activity):
        return self.editions.get(activity.name) if activity else None


def load_catalog(base=ACTIVITIES_DIR):
    by_id = BUILTINS.copy()
    packs = {}
    external, errors = discover(base)
    reserved = {item.name for item in BUILTINS.values()}
    for key, pack in external.items():
        info = pack.info
        name = info["name"]
        if key in BUILTINS or name in reserved:
            errors[key] = "与内置活动编号或名称冲突"
            continue
        stages = tuple(stage["name"] for stage in info["stages"] if not stage.get("locked"))
        by_id[key] = Activity(name, stages, key + "_", info["difficulty"], info["has_choice"])
        packs[name] = pack

    active, editions = {}, {}
    try:
        selection = read_object(base / "active.json")
        require(set(selection) == {"open"} and isinstance(selection["open"], dict), "开放名单格式错误")
        for key, edition in selection["open"].items():
            if key not in by_id or type(edition) is not int or edition < 1:
                errors.setdefault(key, "缺少活动资料或期数无效")
                continue
            activity = by_id[key]
            active[activity.name] = activity
            editions[activity.name] = (key, edition)
    except (OSError, ValueError, RecursionError) as exc:
        errors["active.json"] = str(exc)
    return Catalog(by_id, packs, active, editions, errors)


CATALOG = load_catalog()
ACTIVITIES = CATALOG.active
PACKS = CATALOG.packs
PACK_ERRORS = CATALOG.errors


def verify_selection(activity, stage):
    """开始前再次读盘，阻止旧窗口继续使用已下架或已更换的关卡。"""
    if not activity or ACTIVITIES.get(activity.name) != activity:
        raise FarmStop("该活动未开放，请重新选择。")
    if type(stage) is not int or not 1 <= stage <= len(activity.stages):
        raise FarmStop("请选择已开放的关卡。")
    fresh = load_catalog()
    if (fresh.active.get(activity.name) != activity or fresh.edition(activity) != CATALOG.edition(activity)
            or fresh.packs.get(activity.name) != PACKS.get(activity.name)):
        raise FarmStop("活动已下架或资料已更新，请重启控制台后重新选择。")
