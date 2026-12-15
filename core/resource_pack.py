"""正式版完整资源包。签名覆盖清单，清单覆盖所有资源。"""
import hashlib
import json
from pathlib import Path
import os
import re
import zipfile

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

PUBLIC = bytes.fromhex("4fac0bfa5773222dee014d399f041f106ee4dd6c0cf903b300303ae7978ef3cb")
COMPAT = {"channel": "stable", "schema": 1, "engine": 1}
META = {"manifest.json", "manifest.sig"}
LIMIT = 32 * 1024 * 1024
VERSION = re.compile(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]{2}")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inventory(base):
    return {p.relative_to(base).as_posix() for folder in ("templates_mumu", "templates_steam")
            for p in (base / folder).glob("*.png")}


def verify(raw, signature, base):
    try:
        Ed25519PublicKey.from_public_bytes(PUBLIC).verify(signature, raw)
    except InvalidSignature:
        raise ValueError("签名不符，请使用正式版发布的原始资源包。") from None
    info = json.loads(raw)
    check(isinstance(info, dict) and all(info.get(k) == v for k, v in COMPAT.items()),
          "资源渠道或格式不兼容，请检查正式版程序版本。")
    check(isinstance(info.get("version"), str) and VERSION.fullmatch(info["version"]), "资源版本格式错误")
    files = info.get("files")
    check(isinstance(files, dict) and "activities/active.json" in files, "缺少活动名单")
    required = inventory(base)
    check(required and required <= files.keys(), "资源包缺少必需模板")
    for name in files.keys() - required - {"activities/active.json"}:
        check(re.fullmatch(r"activities/[a-z][a-z0-9_]*/(activity|pipeline)\.json", name)
              and not os.path.isreserved(Path(name).parent.name), f"不支持的资源路径 {name}")
    return info


def validate_data(folder, files):
    import cv2
    import numpy as np
    from core.catalog import load_catalog
    for name in files:
        if name.endswith(".png"):
            data = (folder / name).read_bytes()
            check(data.startswith(b"\x89PNG\r\n\x1a\n") and
                  0 < int.from_bytes(data[16:20]) <= 1920 and 0 < int.from_bytes(data[20:24]) <= 1080
                  and cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) is not None,
                  f"模板无法读取 {name}")
    catalog = load_catalog(folder / "activities")
    check(not catalog.errors, f"活动配置错误 {catalog.errors}")


def unpack(source, target, base):
    check(source.stat().st_size <= LIMIT, "资源包过大")
    with zipfile.ZipFile(source) as archive:
        items = archive.infolist()
        names = {i.filename for i in items}
        check(len(names) == len(items) <= 512 and META <= names and
              sum(i.file_size for i in items) <= LIMIT and
              all(i.orig_filename == i.filename and not i.flag_bits & 1 and
                  i.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                  and i.file_size <= 4 * 1024 * 1024 for i in items), "资源包结构或大小异常")
        raw = archive.read("manifest.json")
        sig = archive.read("manifest.sig")
        info = verify(raw, sig, base)
        check(names == META | info["files"].keys(), "资源包缺少文件或含有未登记文件")
        for name, expected in info["files"].items():
            data = archive.read(name)
            check(digest(data) == expected, f"文件校验失败 {name}")
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        (target / "manifest.json").write_bytes(raw)
        (target / "manifest.sig").write_bytes(sig)
    validate_data(target, info["files"])
    return info["version"]
