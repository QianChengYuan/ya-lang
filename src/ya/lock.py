"""依赖锁定文件 `ya.lock`：由 `ya fetch` 生成，让依赖安装可复现。

文件格式（TOML，`version = 1`）：

```toml
version = 1

[dependencies.greet_plus]
version = "1.2.0"                      # 锁定的版本号
source = "remote"                       # path | nursery | cache | remote
registry = "https://.../index.json"     # 远程芽圃索引（规范化后的地址）
sha256 = "..."                          # 包内容指纹（path / nursery 来源不记录）
```

规则：
- `ya fetch` 解析依赖后写入/更新本文件；`ya fetch --locked` 只按本文件安装且不改写它；
- 其它命令（`ya run` / `ya check` / `ya build` / `ya test` / `ya lsp`）在锁定版本仍满足
  `ya.toml` 声明的范围时直接使用锁定版本，不重新解析；
- 路径依赖与本地芽圃目录是本地可变目录，只记录版本与来源，不记录内容指纹。
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

__all__ = ["LOCK_NAME", "LockEntry", "LockError", "Lockfile", "package_fingerprint"]

LOCK_NAME = "ya.lock"
LOCK_FORMAT = 1
_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_SKIP_NAMES = {".ya_origin", ".DS_Store"}
_SKIP_SUFFIXES = (".pyc", ".pyo")


class LockError(Exception):
    """`ya.lock` 读取或校验失败；由 `project.py` 转换成项目配置错误。"""

    def __init__(self, message: str, hint: str = "") -> None:
        self.message = message
        self.hint = hint
        super().__init__(message)


def _toml_str(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _toml_key(name: str) -> str:
    return name if _SAFE_KEY_RE.match(name) else _toml_str(name)


def _skip(rel: str) -> bool:
    parts = rel.split("/")
    if any(p == "__pycache__" for p in parts):
        return True
    last = parts[-1]
    if last in _SKIP_NAMES or last.startswith(".tmp"):
        return True
    return last.endswith(_SKIP_SUFFIXES)


def package_fingerprint(root: Path) -> str:
    """计算包目录的内容指纹：按相对路径排序，依次计入路径、长度与文件内容。"""
    digest = hashlib.sha256()
    files: list[tuple[str, Path]] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if _skip(rel):
            continue
        files.append((rel, path))
    for rel, path in sorted(files):
        data = path.read_bytes()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\0")
        digest.update(data)
        digest.update(b"\0")
    return digest.hexdigest()


@dataclass
class LockEntry:
    """一个依赖的锁定记录。"""

    name: str
    version: str
    source: str
    registry: str = ""
    path: str = ""
    sha256: str = ""

    def fields(self) -> list[tuple[str, str]]:
        """按稳定顺序输出非空字段。"""
        items = [("version", self.version), ("source", self.source)]
        if self.path:
            items.append(("path", self.path))
        if self.registry:
            items.append(("registry", self.registry))
        if self.sha256:
            items.append(("sha256", self.sha256))
        return items


@dataclass
class Lockfile:
    """`ya.lock` 的内存表示；`entries` 按包名保存。"""

    entries: dict[str, LockEntry] = field(default_factory=dict)
    root: Path | None = None

    def get(self, name: str) -> LockEntry | None:
        return self.entries.get(name)

    def dump(self) -> str:
        lines = [
            "# 芽语言依赖锁定文件：由 `ya fetch` 生成，请与 ya.toml 一起提交。",
            "# 锁定后各命令优先使用这里记录的版本，保证依赖安装可复现。",
            f"version = {LOCK_FORMAT}",
        ]
        for name in sorted(self.entries):
            entry = self.entries[name]
            lines.append("")
            lines.append(f"[dependencies.{_toml_key(name)}]")
            for key, value in entry.fields():
                lines.append(f"{key} = {_toml_str(value)}")
        return "\n".join(lines) + "\n"

    def save(self, root: Path | None = None) -> bool:
        """写入锁文件；内容没变时不重写，返回是否有变化。"""
        target_root = root or self.root
        if target_root is None:
            raise LockError("没有可写入的项目根目录")
        path = target_root / LOCK_NAME
        text = self.dump()
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            return False
        path.write_text(text, encoding="utf-8", newline="\n")
        return True

    @classmethod
    def load(cls, root: Path) -> "Lockfile | None":
        """读取项目根目录下的 `ya.lock`；文件不存在时返回 None。"""
        path = root / LOCK_NAME
        if not path.is_file():
            return None
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            raise LockError(f"读取 {LOCK_NAME} 失败：{exc}", "确认文件存在且是 UTF-8 文本。") from exc
        except tomllib.TOMLDecodeError as exc:
            raise LockError(f"{LOCK_NAME} 不是合法的 TOML：{exc}", "删掉它再运行 `ya fetch` 重新生成。") from exc

        fmt = data.get("version", 1)
        if not isinstance(fmt, int) or fmt != LOCK_FORMAT:
            raise LockError(
                f"{LOCK_NAME} 的格式版本是 {fmt!r}，本工具只认识 {LOCK_FORMAT}",
                "请升级芽语言，或删掉锁文件后重新运行 `ya fetch`。",
            )
        deps = data.get("dependencies", {})
        if not isinstance(deps, dict):
            raise LockError(f"{LOCK_NAME} 的 [dependencies] 必须是表", "删掉它再运行 `ya fetch` 重新生成。")

        entries: dict[str, LockEntry] = {}
        for name, raw in deps.items():
            if not isinstance(raw, dict):
                raise LockError(f"{LOCK_NAME} 里依赖「{name}」的记录不是表", "删掉它再运行 `ya fetch` 重新生成。")
            version = raw.get("version")
            if not isinstance(version, str) or not version:
                raise LockError(f"{LOCK_NAME} 里依赖「{name}」缺少 version", "删掉它再运行 `ya fetch` 重新生成。")
            source = raw.get("source", "")
            if not isinstance(source, str):
                source = ""
            entries[name] = LockEntry(
                name=name,
                version=version,
                source=source,
                registry=str(raw.get("registry", "") or ""),
                path=str(raw.get("path", "") or ""),
                sha256=str(raw.get("sha256", "") or ""),
            )
        return cls(entries=entries, root=root)
