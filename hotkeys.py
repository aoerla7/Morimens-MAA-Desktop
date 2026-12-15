# -*- coding: utf-8 -*-
"""全局快捷键管理（游戏在前台也生效）

用 keyboard 库的底层键盘钩子注册，所以焦点不在控制台也能触发。
设置流程：点「设置」→ 按下想要的键 → 立刻生效并写入 config.json。

冲突规则（用户 2026-12-08 要求）：
  两个动作设成同一个键时，**拒绝新设置并保留原来能用的那个**，同时提示是谁占用了。
"""
import keyboard

# 动作顺序也决定界面显示顺序
ACTIONS = [
    ("start", "开始"),
    ("pause", "暂停 / 继续"),
    ("hard", "停止"),
]
ACTION_LABEL = dict(ACTIONS)

# 默认只给停止绑定方向键 ↓，其余为空由用户自己设，避免误触
DEFAULT_HOTKEYS = {
    "start": "",
    "pause": "",
    "hard": "down",
}

# 这些"键"单独按没有意义，不当作合法快捷键
_MODIFIER_ONLY = {
    "ctrl", "alt", "shift", "windows", "left windows", "right windows",
    "left ctrl", "right ctrl", "left alt", "right alt",
    "left shift", "right shift", "menu", "caps lock", "none",
}

# 别名归一（keyboard 对不同键盘返回的写法不完全一致）
_ALIAS = {
    "left windows": "windows", "right windows": "windows",
    "left ctrl": "ctrl", "right ctrl": "ctrl",
    "left alt": "alt", "right alt": "alt",
    "left shift": "shift", "right shift": "shift",
    "return": "enter", "escape": "esc", "space": "space",
}

_MOD_ORDER = {"ctrl": 0, "alt": 1, "shift": 2, "windows": 3}


def normalize(combo):
    """把读到的键名规范成固定写法，保证 "ctrl+alt+s" 与 "alt+ctrl+s" 相等"""
    if not combo:
        return ""
    parts = [p.strip().lower() for p in str(combo).split("+") if p.strip()]
    parts = [_ALIAS.get(p, p) for p in parts]
    mods = sorted([p for p in parts if p in _MOD_ORDER], key=lambda x: _MOD_ORDER[x])
    keys = [p for p in parts if p not in _MOD_ORDER]
    if not keys:
        return ""      # 只按了修饰键，不算
    return "+".join(mods + keys)


def pretty(combo):
    """界面展示用：f12 → F12，ctrl+alt+s → Ctrl+Alt+S"""
    combo = normalize(combo)
    if not combo:
        return "（未设置）"
    named = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "windows": "Win", "down": "↓"}
    out = []
    for p in combo.split("+"):
        if p in named:
            out.append(named[p])
        elif len(p) <= 3:
            out.append(p.upper())
        else:
            out.append(p.capitalize())
    return "+".join(out)


class HotkeyManager:
    """注册/重注册全局热键，动作回调统一丢给 handler(name)"""

    def __init__(self, handler, log):
        self.handler = handler      # handler(action_name) 由界面线程安全处理
        self.log = log
        self.map = {}               # action -> combo
        self._registered = []       # [(combo, handle)]

    # ---------- 注册 ----------
    def apply(self, hotkeys):
        """按给定映射重注册；hotkeys 里缺失的动作视为未设置"""
        self.unregister_all()
        self.map = {a: normalize(hotkeys.get(a, "")) for a, _ in ACTIONS}
        for action, combo in self.map.items():
            if not combo:
                continue
            try:
                h = keyboard.add_hotkey(combo, lambda a=action: self.handler(a))
                self._registered.append((combo, h))
            except Exception as e:
                self.log(f"快捷键 [{pretty(combo)}] 注册失败：{e}")
                self.map[action] = ""
        return self.map

    def unregister_all(self):
        for combo, h in self._registered:
            try:
                keyboard.remove_hotkey(h)
            except Exception:
                pass
        self._registered = []

    def shutdown(self):
        self.unregister_all()

    # ---------- 冲突检查 ----------
    def owner_of(self, combo, exclude=None):
        """返回已占用该键的动作名（排除 exclude），没占用返回 None"""
        combo = normalize(combo)
        if not combo:
            return None
        for action, c in self.map.items():
            if action != exclude and c == combo:
                return action
        return None

    def try_set(self, action, combo):
        """设置一个动作的快捷键。

        返回 (ok, 消息)：ok=False 时调用方应保留原设置不动。
        """
        combo = normalize(combo)
        if not combo:
            return False, "没识别到有效按键，请按一个带主键的组合（例如 F9、Ctrl+Alt+S）"
        if combo in _MODIFIER_ONLY:
            return False, "只按修饰键不行，请连主键一起按"
        owner = self.owner_of(combo, exclude=action)
        if owner:
            return False, (f"「{pretty(combo)}」已经被「{ACTION_LABEL.get(owner, owner)}」占用，\n"
                           f"这次设置没有生效，原来能用的键保持不变。\n"
                           f"要换的话请先清掉那一个，或者给它换别的键。")
        self.map[action] = combo
        self.apply(self.map)
        return True, f"「{ACTION_LABEL.get(action, action)}」已设为 {pretty(combo)}"

    def clear(self, action):
        self.map[action] = ""
        self.apply(self.map)
        return f"「{ACTION_LABEL.get(action, action)}」的快捷键已清除"
