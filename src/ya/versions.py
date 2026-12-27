"""芽语言依赖的语义化版本与版本范围（主干新增，供 `project.py` 解析 `[dependencies]`）。

支持的写法（都只用于依赖声明，不影响语言本身）：

- 精确版本：`1.2.0`（与旧行为一致，按文本精确匹配）；
- 补全范围：`^1.2.3`（不改最左侧非零位）、`~1.2.3`（只改补丁号）、`~1.2`、`^1`;
- 比较范围：`>=1.2.0`、`>1.2.0`、`<=1.2.0`、`<2.0.0`、`=1.2.0`;
- 通配：`1.x`、`1.2.*`、`*`;
- 组合：空格表示「同时满足」（`">=1.2.0 <2.0.0"`），`||` 表示「满足其一」（`"^1.0 || ^2.0"`）。

版本号按语义化版本比较：`主.次.补丁` 数值比较；带预发布标识（`1.2.0-beta.1`）的版本
低于同版本的正式版，且默认不满足任何范围——只有当范围里显式写到同一 `主.次.补丁` 的
预发布版本时才参与匹配。构建元数据（`+build`）不参与比较。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

__all__ = [
    "Version",
    "VersionRange",
    "VersionSpecError",
    "highest_satisfying",
    "parse_range",
    "parse_version",
    "satisfies",
]

_VERSION_RE = re.compile(
    r"^(?P<major>\d+)(?:\.(?P<minor>\d+))?(?:\.(?P<patch>\d+))?"
    r"(?:-(?P<pre>[0-9A-Za-z.\-]+))?(?:\+(?P<build>[0-9A-Za-z.\-]+))?$"
)
_BARE_VERSION_RE = re.compile(
    r"^\d+(?:\.\d+){0,2}(?:-[0-9A-Za-z.\-]+)?(?:\+[0-9A-Za-z.\-]+)?$"
)
_WILDCARD_RE = re.compile(
    r"^(?P<major>\d+)(?:\.(?P<minor>\d+))?\.(?P<wild>[xX*])$"
)
_OPERATORS = (">=", "<=", ">", "<", "=", "^", "~")

_HINT = (
    "支持精确版本（1.2.0）、^1.2.3、~1.2.3、>=1.2.0 <2.0.0、1.x 与 *；"
    "空格表示「同时满足」，|| 表示「满足其一」。"
)


class VersionSpecError(ValueError):
    """版本范围写法不正确；由 `project.py` 转换成 E0003 项目配置错误。"""

    def __init__(self, message: str, hint: str = "") -> None:
        self.message = message
        self.hint = hint or _HINT
        super().__init__(message)


def _ident_key(text: str) -> tuple[int, int, str]:
    """预发布标识的比较键：数字段按数值比较且低于字母段。"""
    if text.isdigit():
        return (0, int(text), "")
    return (1, 0, text)


@dataclass(frozen=True)
class Version:
    """一个语义化版本；缺省的次版本/补丁号按 0 处理。"""

    major: int
    minor: int
    patch: int
    pre: tuple[str, ...] = ()
    text: str = ""

    @property
    def core(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)

    def sort_key(self) -> tuple:
        """排序键：预发布版本低于同版本正式版。"""
        return (
            self.major, self.minor, self.patch,
            0 if self.pre else 1,
            tuple(_ident_key(p) for p in self.pre),
        )

    def __lt__(self, other: "Version") -> bool:
        return self.sort_key() < other.sort_key()

    def __le__(self, other: "Version") -> bool:
        return self.sort_key() <= other.sort_key()

    def __gt__(self, other: "Version") -> bool:
        return self.sort_key() > other.sort_key()

    def __ge__(self, other: "Version") -> bool:
        return self.sort_key() >= other.sort_key()


def parse_version(text: str) -> Version | None:
    """解析版本号；写法不合法时返回 None（调用方决定是否报错）。"""
    if not isinstance(text, str):
        return None
    stripped = text.strip()
    match = _VERSION_RE.match(stripped)
    if not match:
        return None
    pre = tuple(match.group("pre").split(".")) if match.group("pre") else ()
    if any(p == "" for p in pre):
        return None
    return Version(
        int(match.group("major")),
        int(match.group("minor") or 0),
        int(match.group("patch") or 0),
        pre,
        stripped,
    )


@dataclass(frozen=True)
class _Comparator:
    op: str            # "any" | "=" | ">=" | ">" | "<=" | "<"
    version: Version

    def matches(self, other: Version) -> bool:
        if self.op == "any":
            return True
        left, right = other.sort_key(), self.version.sort_key()
        if self.op == "=":
            return left == right
        if self.op == ">=":
            return left >= right
        if self.op == ">":
            return left > right
        if self.op == "<=":
            return left <= right
        if self.op == "<":
            return left < right
        raise AssertionError(f"未知比较符：{self.op}")


@dataclass(frozen=True)
class _Clause:
    """一组「同时满足」的条件。"""

    comparators: tuple[_Comparator, ...]
    allow_pre: tuple[tuple[int, int, int], ...] = ()

    def matches(self, version: Version) -> bool:
        if version.pre and version.core not in self.allow_pre:
            return False
        return all(c.matches(version) for c in self.comparators)


@dataclass(frozen=True)
class VersionRange:
    """一个版本范围；`exact_text` 非空表示这是旧式精确版本声明。"""

    text: str
    clauses: tuple[_Clause, ...]
    exact_text: str | None = None

    @property
    def is_exact(self) -> bool:
        return self.exact_text is not None

    def matches(self, version: Version) -> bool:
        return any(clause.matches(version) for clause in self.clauses)

    def matches_text(self, version_text: str) -> bool:
        version = parse_version(version_text)
        return version is not None and self.matches(version)


def _split_spec(spec: str) -> tuple[int, Version]:
    """解析范围里的版本片段，返回 (写了几段, 版本)。"""
    match = _VERSION_RE.match(spec)
    if not match or not match.group("major"):
        raise VersionSpecError(f"版本范围里的「{spec}」不是合法的版本号")
    parts = 1 + (1 if match.group("minor") is not None else 0) + (1 if match.group("patch") is not None else 0)
    version = parse_version(spec)
    if version is None:
        raise VersionSpecError(f"版本范围里的「{spec}」不是合法的版本号")
    return parts, version


def _caret_upper(parts: int, version: Version) -> Version:
    """^：不改动最左侧的非零位。"""
    if version.major > 0:
        return Version(version.major + 1, 0, 0)
    if parts >= 2 and version.minor > 0:
        return Version(0, version.minor + 1, 0)
    if parts >= 3:
        return Version(0, 0, version.patch + 1)
    if parts == 2:
        return Version(0, 1, 0)
    return Version(1, 0, 0)


def _tilde_upper(parts: int, version: Version) -> Version:
    """~：只允许补丁号变化；只写主版本时允许次版本变化。"""
    if parts >= 2:
        return Version(version.major, version.minor + 1, 0)
    return Version(version.major + 1, 0, 0)


def _parse_token(token: str) -> tuple[list[_Comparator], tuple[tuple[int, int, int], ...]]:
    """把一个条件片段解析成比较器列表与允许的预发布核心版本。"""
    if token in ("*", "x", "X"):
        return [_Comparator("any", Version(0, 0, 0))], ()

    wildcard = _WILDCARD_RE.match(token)
    if wildcard:
        major = int(wildcard.group("major"))
        if wildcard.group("minor") is None:
            low, high = Version(major, 0, 0), Version(major + 1, 0, 0)
        else:
            minor = int(wildcard.group("minor"))
            low, high = Version(major, minor, 0), Version(major, minor + 1, 0)
        return [_Comparator(">=", low), _Comparator("<", high)], ()

    op = ""
    rest = token
    for candidate in _OPERATORS:
        if token.startswith(candidate):
            op, rest = candidate, token[len(candidate):]
            break
    if not rest:
        raise VersionSpecError(f"版本范围里的「{token}」缺少版本号")

    parts, version = _split_spec(rest)
    allow_pre = (version.core,) if version.pre else ()
    if op in ("", "="):
        return [_Comparator("=", version)], allow_pre
    if op == ">=":
        return [_Comparator(">=", version)], allow_pre
    if op == ">":
        return [_Comparator(">", version)], allow_pre
    if op == "<=":
        return [_Comparator("<=", version)], allow_pre
    if op == "<":
        return [_Comparator("<", version)], allow_pre
    if op == "^":
        return [_Comparator(">=", version), _Comparator("<", _caret_upper(parts, version))], allow_pre
    if op == "~":
        return [_Comparator(">=", version), _Comparator("<", _tilde_upper(parts, version))], allow_pre
    raise VersionSpecError(f"版本范围里的「{token}」用了不认识的比较符")


def parse_range(spec: str) -> VersionRange:
    """解析版本范围；写法不正确时抛 `VersionSpecError`（中文说明 + 提示）。"""
    if not isinstance(spec, str) or not spec.strip():
        raise VersionSpecError("版本范围是空的", '写成 "1.2.0"、"^1.2.0" 或 ">=1.2.0 <2.0.0"。')
    text = spec.strip()
    if _BARE_VERSION_RE.match(text):
        version = parse_version(text)
        if version is None:
            raise VersionSpecError(f"版本号「{text}」不合法")
        return VersionRange(
            text,
            (_Clause((_Comparator("=", version),), (version.core,) if version.pre else ()),),
            exact_text=text,
        )

    clauses: list[_Clause] = []
    for raw_clause in text.split("||"):
        tokens = raw_clause.split()
        if not tokens:
            raise VersionSpecError(f"版本范围「{text}」里有一段是空的")
        comparators: list[_Comparator] = []
        allow_pre: list[tuple[int, int, int]] = []
        for token in tokens:
            parsed, pre = _parse_token(token)
            comparators.extend(parsed)
            for core in pre:
                if core not in allow_pre:
                    allow_pre.append(core)
        clauses.append(_Clause(tuple(comparators), tuple(allow_pre)))
    return VersionRange(text, tuple(clauses))


def highest_satisfying(versions: list[str] | tuple[str, ...], spec: str | VersionRange) -> str | None:
    """返回满足范围的最高版本号（保留原始文本）；没有满足的版本时返回 None。"""
    rng = parse_range(spec) if isinstance(spec, str) else spec
    best_text: str | None = None
    best_key: tuple | None = None
    for text in versions:
        version = parse_version(text)
        if version is None or not rng.matches(version):
            continue
        key = version.sort_key()
        if best_key is None or key > best_key:
            best_text, best_key = text, key
    return best_text


def satisfies(version_text: str, spec: str | VersionRange) -> bool:
    """某个版本号是否满足版本范围（版本号本身不合法时返回 False）。"""
    rng = parse_range(spec) if isinstance(spec, str) else spec
    return rng.matches_text(version_text)
