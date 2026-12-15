"""只访问公开发布渠道。签名消息决定版本和摘要，下载地址由客户端生成。"""
import base64
from dataclasses import dataclass
import json
from pathlib import Path
import re
from time import monotonic
from urllib import request, parse
from urllib.error import URLError

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from core.resource_pack import COMPAT, LIMIT, PUBLIC, VERSION, check, digest

REPO = "aoerla7/Morimens-MAA-Desktop"
INDEX = f"https://raw.githubusercontent.com/{REPO}/main/stable/latest.json"
FALLBACK = f"https://api.github.com/repos/{REPO}/contents/stable/latest.json?ref=main"
HOSTS = {"github.com", "api.github.com", "raw.githubusercontent.com",
         "release-assets.githubusercontent.com", "objects.githubusercontent.com"}


class Redirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = parse.urlsplit(newurl)
        check(url.scheme == "https" and url.netloc in HOSTS, "下载地址不属于指定渠道")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit, progress=None):
    for attempt in range(3):
        try:
            return _fetch(url, limit, progress)
        except OSError:
            if attempt == 2:
                raise


def _fetch(url, limit, progress=None):
    headers = {"User-Agent": "Morimens-MAA-stable", "Accept": "application/vnd.github.raw+json"}
    start = monotonic()
    with request.build_opener(Redirect).open(request.Request(url, headers=headers), timeout=10) as response:
        check(response.status == 200, "下载未完成")
        check(int(response.headers.get("Content-Length", 0)) <= limit, "下载文件过大")
        buf = bytearray()
        while True:
            check(monotonic() - start < 90, "下载超时")
            block = response.read1(min(65536, limit + 1 - len(buf)))
            if not block:
                return bytes(buf)
            buf.extend(block)
            check(len(buf) <= limit, "下载超出允许大小")
            if progress:
                progress(len(buf) * 100 // limit)


@dataclass(frozen=True)
class Update:
    version: str
    size: int
    sha256: str
    notes: str

    def download(self, directory, progress=None):
        filename = f"stable-{self.version}.zip"
        url = f"https://github.com/{REPO}/releases/download/stable-{self.version}/{filename}"
        data = fetch(url, self.size, progress)
        check(len(data) == self.size and digest(data) == self.sha256, "下载不完整或校验失败")
        target = Path(directory) / filename
        target.write_bytes(data)
        return target


def decode(raw):
    envelope = json.loads(raw)
    check(isinstance(envelope, dict), "无效更新信息")
    data = base64.b64decode(envelope["payload"], validate=True)
    try:
        Ed25519PublicKey.from_public_bytes(PUBLIC).verify(
            base64.b64decode(envelope["signature"], validate=True), data)
    except InvalidSignature:
        raise ValueError("更新信息签名不符") from None
    info = json.loads(data)
    check(info["compat"] == COMPAT, "请先更新正式版程序")
    item = Update(**info["update"])
    check(VERSION.fullmatch(item.version) and type(item.size) is int and 0 < item.size <= LIMIT
          and re.fullmatch("[0-9a-f]{64}", item.sha256) and isinstance(item.notes, str)
          and len(item.notes) <= 240, "更新信息格式错误")
    return item


def latest():
    try:
        raw = fetch(INDEX, 16384)
    except (OSError, URLError):
        raw = fetch(FALLBACK, 16384)
    return decode(raw)
