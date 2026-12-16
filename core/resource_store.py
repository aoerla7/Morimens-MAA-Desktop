"""进程启动后固定整套资源。仅在空闲时写入下次启动使用的版本。"""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil
from uuid import uuid4

from core.resource_pack import check, digest, verify, unpack


BUILTIN_VERSION = "2026.12.16.02"


@dataclass(frozen=True)
class Selection:
    current: str = ""
    previous: str = ""
    warning: str = ""

    @property
    def label(self):
        return self.current.split("_")[0] or f"内置 {BUILTIN_VERSION}"


class Store:
    def __init__(self, root, base):
        self.root = root / "stable_resources"
        self.base = base
        self.pointer = self.root / "current.json"
        self.selected = self.read()

    def checked(self, key):
        if key == "":
            return key
        check(isinstance(key, str) and re.fullmatch(r"[0-9.]{13}_[a-f0-9]{32}", key), "资源目录无效")
        folder = self.root / key
        check(not folder.is_symlink() and not folder.is_junction(), "资源目录不能是链接")
        raw = (folder / "manifest.json").read_bytes()
        info = verify(raw, (folder / "manifest.sig").read_bytes(), self.base)
        check(key.startswith(info["version"] + "_"), "资源版本不匹配")
        expected = set(info["files"]) | {"manifest.json", "manifest.sig"}
        actual = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
        check(expected == actual, "本地资源文件不完整")
        for name, sha in info["files"].items():
            check(digest((folder / name).read_bytes()) == sha, f"本地资源损坏 {name}")
        return key

    def read(self):
        if not self.pointer.exists():
            return Selection()
        previous = ""
        try:
            state = json.loads(self.pointer.read_text("utf-8"))
            check(isinstance(state, dict), "资源记录格式错误")
            current = state.get("current", "")
            # 程序自带资源较新时，旧安装包不能遮住新活动；保留旧包和指针。
            if (isinstance(current, str) and re.fullmatch(r"[0-9.]{13}_[a-f0-9]{32}", current)
                    and current[:13] < BUILTIN_VERSION):
                return Selection()
            previous = state.get("previous", "")
            if previous == state.get("current"):
                previous = ""
            return Selection(self.checked(state.get("current")), previous if isinstance(previous, str) else "")
        except (ValueError, OSError, RecursionError) as exc:
            try:
                fallback = self.checked(previous)
            except (ValueError, OSError, RecursionError):
                fallback = ""
            return Selection(fallback, "", f"资源检查失败，已回退。{exc}")

    def unchanged(self):
        check(self.read() == self.selected, "资源已变化，请重启控制台。")

    def switch(self, current, previous):
        self.unchanged()
        check(not self.root.is_symlink() and not self.root.is_junction(), "资源目录不能是链接")
        temp = self.root / (uuid4().hex + ".tmp")
        try:
            temp.write_text(json.dumps(dict(current=current, previous=previous)), "utf-8")
            temp.replace(self.pointer)
        finally:
            temp.unlink(missing_ok=True)

    def install(self, source, *, expected_version=None):
        self.root.mkdir(exist_ok=True)
        check(not self.root.is_junction() and not self.root.is_symlink(), "资源目录不能是链接")
        # 不用 tempfile.TemporaryDirectory：Python 3.12+ 在 Windows 上会给它设置
        # 仅所有者/管理员可读的受保护 ACL，管理员安装后普通权限进程会读不到资源。
        stage = self.root / (uuid4().hex + ".tmp")
        stage.mkdir()
        try:
            version = unpack(source, stage, self.base)
            check(expected_version is None or version == expected_version, "资源版本与公告不一致")
            check(not self.selected.current or version > self.selected.label, "请选择更新的资源版本")
            key = version + "_" + uuid4().hex
            target = self.root / key
            stage.rename(target)
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
        try:
            self.checked(key)
            self.switch(key, self.selected.current)
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise
        self.prune(self.selected.previous)
        return version

    def prune(self, old):
        """只清理能验证归属的旧版本。清理失败不影响已完成的切换。"""
        if old:
            try:
                self.checked(old)
            except (ValueError, OSError):
                pass
            else:
                shutil.rmtree(self.root / old, ignore_errors=True)

    def rollback(self):
        check(self.selected.current, "当前已经是初始资源")
        previous = self.checked(self.selected.previous)
        self.switch(previous, "")
        self.prune(self.selected.current)
        return Selection(previous).label
