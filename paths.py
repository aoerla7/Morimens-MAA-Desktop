"""开发资源独立于 debug。打包后模型和活动随 EXE，SDK 随程序解压。"""
import os
from pathlib import Path
import sys

from core.resource_store import Store

FROZEN = getattr(sys, "frozen", False)
SOURCE = Path(__file__).resolve().parent
ROOT = Path(sys.executable).parent if FROZEN else SOURCE
SDK = SOURCE / "vendor/maa510"
STORE = Store(ROOT, SOURCE)
ACTIVE = STORE.root / STORE.selected.current if STORE.selected.current else None
ACTIVITIES_DIR = (ACTIVE or ROOT) / "activities"
GAME_TEMPLATES = (ACTIVE or SOURCE) / "templates_mumu"
STEAM_TEMPLATES = (ACTIVE or SOURCE) / "templates_steam"


def ocr_dir():
    override = os.environ.get("MORIMENS_OCR_DIR")
    return Path(override) if override and not FROZEN else ROOT / "models/ocr"


def prepare_maa():
    """在首次导入 maa 之前检查来源，禁止混用其他 SDK 的 DLL。"""
    custom = ROOT / "MaaRuntime"
    binary = (SOURCE if FROZEN else SDK) / "maa/bin"
    if FROZEN and custom.is_dir():
        if not (custom / "maa/__init__.py").is_file() or not (custom / "maa/bin/MaaFramework.dll").is_file():
            raise RuntimeError("请检查 MaaRuntime 下的兼容 MaaFw 安装。")
        binary = custom / "maa/bin"
    override = os.environ.get("MAAFW_BINARY_PATH")
    if override and Path(override).resolve() != binary.resolve():
        raise RuntimeError(f"MAAFW_BINARY_PATH 与程序 SDK 冲突，预期目录 {binary}")
    if FROZEN and custom.is_dir():
        if "maa" not in sys.modules:
            from importlib.util import module_from_spec, spec_from_file_location
            spec = spec_from_file_location("maa", custom / "maa/__init__.py")
            module = module_from_spec(spec)
            sys.modules["maa"] = module
            spec.loader.exec_module(module)
    if FROZEN:
        return
    for name in ("maafw-5.10.0.dist-info/METADATA", "StrEnum-0.4.15.dist-info/METADATA",
                 "maa/__init__.py", "strenum/__init__.py", "maa/bin/MaaFramework.dll",
                 "maa/bin/MaaWin32ControlUnit.dll", "maa/bin/MaaCustomControlUnit.dll"):
        if not (SDK / name).is_file():
            raise RuntimeError(f"开发 SDK 缺少 {SDK / name}，请检查 tools/setup_env.ps1")
    for name in ("maa", "strenum"):
        loaded = sys.modules.get(name)
        if loaded and Path(loaded.__file__).resolve().parent != SDK / name:
            raise RuntimeError(f"{name} 已从其他目录加载，请检查环境并重新启动")
    if sys.path[:1] != [str(SDK)]:
        if str(SDK) in sys.path:
            sys.path.remove(str(SDK))
        sys.path.insert(0, str(SDK))
