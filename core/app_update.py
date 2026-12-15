"""从固定的公开地址读取小助手的完整包版本。"""
from dataclasses import dataclass
from datetime import date
import json
import re
import unicodedata
from urllib import request

from core.app_version import version_key

MANIFEST_URL = "https://raw.githubusercontent.com/aoerla7/Morimens-MAA-Desktop/main/stable/app_latest.json"
RELEASE_PAGE = "https://github.com/aoerla7/Morimens-MAA-Desktop/releases"
MAX_BYTES = 64 * 1024
MAX_NOTES = 12
MAX_NOTE_LENGTH = 240


@dataclass(frozen=True)
class AppRelease:
    version: str
    published_at: str
    notes: tuple[str, ...]


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("JSON 字段重复")
    return fields


def _invalid_constant(_value):
    raise ValueError("JSON 常量无效")


def parse_manifest(body):
    if len(body) > MAX_BYTES:
        raise ValueError("程序版本清单过大")
    data = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_fields,
                      parse_constant=_invalid_constant)
    if not isinstance(data, dict):
        raise ValueError("程序版本清单格式无效")
    version_key(data.get("version"))
    published = data.get("published_at")
    if not isinstance(published, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", published):
        raise ValueError("发布日期格式无效")
    date.fromisoformat(published)
    notes = data.get("notes")
    if not isinstance(notes, list) or len(notes) > MAX_NOTES:
        raise ValueError("更新说明列表无效")
    for note in notes:
        if (not isinstance(note, str) or len(note) > MAX_NOTE_LENGTH or not note.strip()
                or any(ch == "\ufffd" or unicodedata.category(ch).startswith("C") for ch in note)):
            raise ValueError("更新说明文字无效")
    return AppRelease(data["version"], published, tuple(notes))


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def latest():
    # 支持系统代理，但不从代理地址提取登录信息，也不安装 Cookie 或认证处理器。
    proxy = request.getproxies().get("https")
    proxies = {"https": proxy} if proxy and "@" not in proxy else {}
    opener = request.build_opener(request.ProxyHandler(proxies), _NoRedirect())
    with opener.open(MANIFEST_URL, timeout=4) as response:
        if response.status != 200:
            raise OSError(f"程序版本清单 HTTP {response.status}")
        body = response.read(MAX_BYTES + 1)
    return parse_manifest(body)
