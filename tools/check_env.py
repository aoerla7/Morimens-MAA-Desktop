"""离线检查开发环境。不连接客户端、不注册热键、不执行打包。"""
import base64
import hashlib
import importlib.metadata as metadata
import os
from pathlib import Path
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import paths


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def environment():
    require(sys.prefix != sys.base_prefix and Path(sys.prefix).resolve() == ROOT / ".venv",
            "请使用项目 .venv/Scripts/python.exe")
    require(sys.version_info[:2] == (3, 14) and struct.calcsize("P") == 8, "需要 64 位 Python 3.14")
    import tkinter
    print(f"Python {sys.version.split()[0]}，Tk {tkinter.TkVersion}，{sys.executable}")
    for filename in ("requirements.txt", "requirements-dev.txt", "requirements-steam.txt"):
        for line in (ROOT / filename).read_text(encoding="utf-8").splitlines():
            if not line or line.startswith(("#", "-r ")):
                continue
            name, expected = line.split("==")
            sdk = filename == "requirements-steam.txt"
            if sdk:
                dist = next(metadata.distributions(name=name, path=[str(paths.SDK)]), None)
            else:
                dist = metadata.distribution(name)
            require(dist is not None and dist.version == expected, f"缺少或版本不符 {line}")
            base = paths.SDK if sdk else ROOT / ".venv"
            require(Path(dist.locate_file("")).resolve().is_relative_to(base), f"{name} 来源异常")
            if sdk:
                require(dist.files, f"{name} 缺少 RECORD")
                for item in dist.files:
                    if item.hash:
                        digest = hashlib.sha256(item.locate().read_bytes()).digest()
                        actual = base64.urlsafe_b64encode(digest).decode().rstrip("=")
                        require(item.hash.mode == "sha256" and actual == item.hash.value,
                                f"SDK 文件校验失败 {item}")
            print(f"[通过] {line}")


def resources():
    paths.prepare_maa()
    import maa
    import strenum
    from maa.library import Library
    from core.catalog import CATALOG
    from activity_ocr import models
    import cv2
    import numpy as np
    for mod in (maa, strenum):
        require(Path(mod.__file__).resolve().is_relative_to(paths.SDK), f"导入来源异常 {mod.__file__}")
    require(Path(Library.framework()._name).resolve() == paths.SDK / "maa/bin/MaaFramework.dll",
            "MaaFramework DLL 来源异常")
    print(f"[通过] SDK {paths.SDK}")
    print(f"[通过] OCR 三文件 {models()}")
    require(not CATALOG.errors, f"活动配置有误 {CATALOG.errors}")
    print("[通过] 当前开放", ", ".join(CATALOG.active) or "无")
    for folder, minimum in (("templates_mumu", 89), ("templates_steam", 16)):
        files = list((ROOT / folder).glob("*.png"))
        require(len(files) >= minimum, f"{folder} 少于基准 {minimum} 张")
        for file in files:
            require(cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
                    is not None, f"模板无法解码 {file}")
        print(f"[通过] {folder} 可解码 {len(files)} 张")


def windows_ocr():
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    check = """$ErrorActionPreference='Stop'
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Foundation,ContentType=WindowsRuntime]
if (-not [Windows.Media.Ocr.OcrEngine]::IsLanguageSupported([Windows.Globalization.Language]::new('zh-Hans-CN'))) { exit 1 }"""
    result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", check],
                            timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    require(result.returncode == 0, "Windows 中文 OCR 不可用")
    print("[通过] Windows 中文 OCR 语言支持")


if __name__ == "__main__":
    try:
        environment()
        resources()
        windows_ocr()
    except Exception as error:
        sys.exit(f"[失败] {error}。恢复步骤见 docs/BUILD.md")
