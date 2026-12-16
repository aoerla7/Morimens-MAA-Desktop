"""完整程序包版本。资源版本由 resource_store 独立维护。"""
from datetime import date
import re

APP_VERSION = "2026.12.16.01"


def version_key(version):
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{4}(\.[0-9]{2}){3}", version):
        raise ValueError("程序版本格式无效")
    year, month, day, sequence = map(int, version.split("."))
    date(year, month, day)
    if sequence == 0:
        raise ValueError("程序版本序号无效")
    return year, month, day, sequence
