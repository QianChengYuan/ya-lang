"""芽语言项目配置与依赖管理（v0.5 起，v0.8 补静态芽圃，主干补版本范围与 `ya.lock`）。

一个芽语言项目由根目录的 `ya.toml` 描述：

    [package]
    name = "hello-ya"
    display = "你好芽"
    version = "0.1.0"
    entry = "src/main.ya"

    [dependencies]
    tools = "0.1.0"                    # 精确版本：本地芽圃目录 / 本地缓存 / 静态芽圃索引
    utils = "^1.2.0"                    # 版本范围：解析到满足范围的最高版本
    local = { path = "../local" }       # 使用本地路径
    pinned = { version = "~1.4", registry = "https://.../index.json" }

    [registry]
    url = "https://qianchengyuan.github.io/ya-lang/nursery/index.json"

依赖查找规则：
- `{ path = "..." }`：相对于当前项目根目录解析，必须包含合法的 `ya.toml`；
- `"版本号"` / 版本范围：依次在本地芽圃目录（`$YA_NURSERY`，默认 `~/.ya/nursery/`）、
  本地远程缓存（`$YA_CACHE`，默认 `~/.ya/cache`）查找；配置了静态芽圃索引
  （依赖内联 `registry`、`[registry].url` 或环境变量 `YA_REGISTRY`）且仍未找到时，
  从该 `index.json` 下载 zip 包校验后写入缓存；未配置索引时保持完全离线；
- 声明写法是纯版本号时保持旧的精确文本匹配；含 `^`/`~`/`>=`/`<=`/`>`/`<`/`=`/`*`/`x`/
  空格/`||` 时按语义化版本范围解析（见 `versions.py`），在可用版本里取满足范围的最高版本；
- 项目根目录有 `ya.lock` 且锁定版本仍满足声明时，直接使用锁定版本（可复现安装）；
  `ya fetch` 负责生成/更新锁文件，`ya fetch --locked` 只按锁文件安装，`ya fetch --update`
  忽略锁定版本重新解析。
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .lock import LOCK_NAME, LockEntry, LockError, Lockfile, package_fingerprint
from .versions import VersionRange, VersionSpecError, highest_satisfying, parse_range

PACKAGE_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
_RANGE_CHARS = "^~><=*|"
_WILDCARD_SPEC_RE = re.compile(r"^\d+(?:\.\d+)*\.[xX]$")


class ProjectError(Exception):
    """项目配置或依赖解析错误，由命令行渲染为 E0003 / E0004 / E0005。"""

    def __init__(self, code: str, message: str, hint: str = "") -> None:
        self.code = code
        self.message = message
        self.hint = hint
        super().__init__(message)

    def render(self) -> str:
        text = f"错误[{self.code}]  {self.message}"
        if self.hint:
            text += f"\n  提示：{self.hint}"
        return text


@dataclass
class Dependency:
    """一个已解析的依赖包。"""

    name: str
    version: str
    root: Path
    source: str                    # "path" | "nursery" | "cache" | "remote"
    declared: str = ""
    path_text: str = ""
    locked: bool = False           # 是否按 ya.lock 的锁定版本解析
    registry: str = ""             # 远程/缓存来源对应的规范化索引地址

    @property
    def src(self) -> Path:
        return self.root / "src"


@dataclass
class Project:
    """一个芽语言项目。"""

    root: Path
    name: str
    display: str
    version: str
    entry: Path
    dependencies: dict[str, Dependency] = field(default_factory=dict)
    toml_path: Path | None = None
    registry: str | None = None
    lock: Lockfile | None = None


@dataclass
class PackageMeta:
    """只包含 [package] 段的包元信息，用于依赖包校验。"""

    name: str
    display: str
    version: str
    entry: str


def _read_toml(path: Path, base: Path | None = None) -> dict:
    shown = _show(path, base)
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise ProjectError(
            "E0003", f"文件 {shown} 不是 UTF-8 编码，读不出来",
            "芽语言项目配置统一使用 UTF-8 编码，请把文件另存为 UTF-8。",
        )
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ProjectError(
            "E0003", f"{shown} 不是合法的 TOML 配置：{exc}",
            "检查等号两侧、引号与方括号是否配对；字符串要用英文双引号。",
        )


def _show(path: Path, base: Path | None = None) -> str:
    if base is not None:
        try:
            return path.relative_to(base).as_posix()
        except ValueError:
            pass
    try:
        return path.relative_to(Path.cwd()).as_posix()
    except ValueError:
        return path.name


def _valid_name(name: str) -> bool:
    return bool(PACKAGE_NAME_RE.match(name))


def _parse_package_meta(path: Path, base: Path | None = None) -> PackageMeta:
    data = _read_toml(path, base)
    shown = _show(path, base)
    pkg = data.get("package")
    if not isinstance(pkg, dict):
        raise ProjectError(
            "E0003", f"{shown} 里缺少 [package] 配置",
            '在文件开头写 [package]，并设置 name、version、entry，例如 name = "hello-ya"。',
        )
    name = pkg.get("name")
    if not isinstance(name, str) or not name:
        raise ProjectError(
            "E0003", f"{shown} 的 [package] 缺少包名 name",
            '补上 name = "hello-ya"（包名用英文）。',
        )
    if not _valid_name(name):
        raise ProjectError(
            "E0003", f"{shown} 里的包名「{name}」不合法",
            "包名用英文字母开头，只包含字母、数字、下划线或连字符，例如 hello-ya；中文展示名写到 display。",
        )
    display = pkg.get("display", name)
    if not isinstance(display, str) or not display:
        raise ProjectError(
            "E0003", f"{shown} 的 display 必须是非空文本",
            f'去掉 display 或写成 display = "{name}"。',
        )
    version = pkg.get("version", "0.1.0")
    if not isinstance(version, str) or not version.strip():
        raise ProjectError(
            "E0003", f"{shown} 的版本号 version 必须是非空文本",
            '写成 version = "0.1.0" 的形式。',
        )
    entry = pkg.get("entry", "src/main.ya")
    if not isinstance(entry, str) or not entry.strip():
        raise ProjectError(
            "E0003", f"{shown} 的入口 entry 必须是非空文本",
            '写成 entry = "src/main.ya" 的形式。',
        )
    return PackageMeta(name, display, version, entry)


def _parse_dependency_spec(shown: str, name: str, spec: object) -> tuple[str, str | None, str | None, str | None]:
    """返回 (声明版本, 本地路径, 芽圃版本, 内联芽圃索引 URL)。"""
    if isinstance(spec, str):
        if not spec.strip():
            raise ProjectError("E0003", f"{shown} 里依赖「{name}」的版本号是空的",
                               f'写成 {name} = "0.1.0"，或用 {name} = {{ path = "../{name}" }}。')
        return (spec, None, spec, None)
    if isinstance(spec, dict):
        path = spec.get("path")
        version = spec.get("version")
        registry = spec.get("registry")
        if path is not None and not isinstance(path, str):
            raise ProjectError("E0003", f"{shown} 里依赖「{name}」的 path 必须是文本",
                               f'写成 {name} = {{ path = "../{name}" }}。')
        if version is not None and not isinstance(version, str):
            raise ProjectError("E0003", f"{shown} 里依赖「{name}」的 version 必须是文本",
                               f'写成 {name} = {{ version = "0.1.0" }}。')
        if registry is not None and (not isinstance(registry, str) or not registry.strip()):
            raise ProjectError("E0003", f"{shown} 里依赖「{name}」的 registry 必须是非空文本",
                               f'写成 {name} = {{ version = "0.1.0", registry = "https://.../index.json" }}。')
        unknown = set(spec) - {"path", "version", "registry"}
        if unknown:
            keys = "、".join(sorted(unknown))
            raise ProjectError("E0003", f"{shown} 里依赖「{name}」有不认识的字段：{keys}",
                               f'依赖只支持 path、version 与 registry，例如 {name} = {{ version = "0.1.0" }}。')
        if path is not None:
            if registry is not None:
                raise ProjectError("E0003", f"{shown} 里依赖「{name}」同时写了 path 与 registry",
                                   "本地路径依赖用 { path = ... }，芽圃版本依赖用 { version = ..., registry = ... }，二选一。")
            return (version or "", path, None, None)
        if version is not None:
            return (version, None, version, registry)
    raise ProjectError(
        "E0003", f"{shown} 里依赖「{name}」的写法不正确",
        f'写成 {name} = "0.1.0"，或 {name} = {{ path = "../{name}" }}，或 {name} = {{ version = "0.1.0" }}。',
    )


def _nursery_dir() -> Path:
    custom = os.environ.get("YA_NURSERY", "").strip()
    if custom:
        return Path(custom).expanduser().resolve()
    return Path.home() / ".ya" / "nursery"


def _shown_nursery(nursery: Path) -> str:
    resolved = nursery.resolve()
    return _show(resolved, Path.cwd()) if resolved.is_relative_to(Path.cwd()) else str(resolved)


def _looks_like_range(spec: str) -> bool:
    """判断声明是否按版本范围解析；纯版本号（哪怕不是语义化版本）保持旧的精确匹配。"""
    text = spec.strip()
    if not text:
        return False
    if any(ch in _RANGE_CHARS for ch in text):
        return True
    if len(text.split()) > 1:
        return True
    return bool(_WILDCARD_SPEC_RE.match(text))


def _range_for(declared: str) -> VersionRange | None:
    """把声明的版本解析成范围；旧式精确版本声明返回 None。"""
    if not declared or not _looks_like_range(declared):
        return None
    try:
        return parse_range(declared)
    except VersionSpecError as exc:
        raise ProjectError("E0003", f"依赖版本范围「{declared}」写法不正确：{exc.message}", exc.hint) from exc


def _read_meta_quiet(pkg_root: Path, base: Path) -> PackageMeta | None:
    try:
        return _parse_package_meta(pkg_root / "ya.toml", base=base)
    except ProjectError:
        return None


def _nursery_versions(nursery: Path, name: str) -> list[tuple[str, Path]]:
    """列出本地芽圃目录里某个包的全部版本（`<芽圃>/<包名>/<版本>/` 与 `<芽圃>/<包名>/`）。"""
    base = nursery / name
    found: list[tuple[str, Path]] = []
    if not base.is_dir():
        return found
    for child in sorted(base.iterdir()):
        if not child.is_dir():
            continue
        meta = _read_meta_quiet(child, nursery)
        if meta is not None and meta.name == name:
            found.append((meta.version, child.resolve()))
    if (base / "ya.toml").is_file():
        meta = _read_meta_quiet(base, nursery)
        if meta is not None and meta.name == name:
            found.append((meta.version, base.resolve()))
    return found


def _cached_versions(name: str, index_url: str) -> list[tuple[str, Path]]:
    """列出本地缓存里来源与当前索引一致的版本。"""
    if not index_url:
        return []
    from . import registry as reg
    base = reg.cache_root() / name
    if not base.is_dir():
        return []
    found: list[tuple[str, Path]] = []
    for child in sorted(base.iterdir()):
        if not child.is_dir():
            continue
        root = reg.try_cached(name, child.name, index_url)
        if root is not None:
            found.append((child.name, root))
    return found


def _lock_entry_reason(lock: Lockfile | None, name: str, declared: str,
                       rng: VersionRange | None, index_url: str) -> tuple[LockEntry | None, str]:
    """返回 (可用的锁定记录, 不可用原因)。"""
    if lock is None:
        return None, f"项目里没有 {LOCK_NAME}"
    entry = lock.get(name)
    if entry is None:
        return None, f"{LOCK_NAME} 里没有依赖「{name}」的记录"
    if entry.source == "path":
        return None, f"{LOCK_NAME} 里把「{name}」记录为路径依赖，而 ya.toml 里写的是版本依赖"
    if rng is not None:
        if not rng.matches_text(entry.version):
            return None, f"{LOCK_NAME} 里锁定的 {name} {entry.version} 不满足 ya.toml 声明的 {declared}"
    elif entry.version != declared:
        return None, f"{LOCK_NAME} 里锁定的 {name} {entry.version} 与 ya.toml 声明的 {declared} 不一致"
    if entry.registry and entry.registry != index_url:
        return None, (f"{LOCK_NAME} 里锁定的芽圃地址是 {entry.registry}，"
                      f"与当前配置的 {index_url or '（未配置）'} 不一致")
    return entry, ""


def _resolve_path_dependency(project_root: Path, name: str, declared: str, path_text: str) -> Dependency:
    root = (project_root / path_text).resolve()
    toml_path = root / "ya.toml"
    if not root.is_dir() or not toml_path.is_file():
        raise ProjectError(
            "E0004", f"找不到依赖「{name}」：路径 {path_text} 下没有 ya.toml",
            f"检查 {path_text} 是否指向一个芽语言项目的根目录，或者用 ya new 创建这个依赖包。",
        )
    meta = _parse_package_meta(toml_path, base=project_root)
    if meta.name != name:
        raise ProjectError(
            "E0004", f"ya.toml 里依赖名是「{name}」，但 {path_text} 里的包名是「{meta.name}」",
            f"把依赖名改成 {meta.name}，或把对方包的 name 改成 {name}。",
        )
    if declared:
        rng = _range_for(declared)
        if rng is not None:
            if not rng.matches_text(meta.version):
                raise ProjectError(
                    "E0004", f"依赖「{name}」声明的版本范围是 {declared}，但本地包的版本是 {meta.version}",
                    f'把 ya.toml 里的版本范围改成包含 "{meta.version}" 的写法，或更新本地包的版本号。',
                )
        elif meta.version != declared:
            raise ProjectError(
                "E0004", f"依赖「{name}」声明的版本是 {declared}，但本地包的版本是 {meta.version}",
                f'把 ya.toml 里的版本改成 "{meta.version}"，或者不要写 version 字段。',
            )
    return Dependency(name, meta.version, root, "path", declared, path_text)


def _resolve_exact_dependency(name: str, declared: str, nursery_version: str | None,
                              index_url: str, offline: bool) -> Dependency:
    """旧式精确版本：按文本精确匹配，错误文案保持不变。"""
    nursery = _nursery_dir()
    version = nursery_version or declared
    candidates = [
        nursery / name / version,
        nursery / name,
    ]
    for cand in candidates:
        toml_path = cand / "ya.toml"
        if not toml_path.is_file():
            continue
        try:
            meta = _parse_package_meta(toml_path, base=nursery)
        except ProjectError:
            continue
        if meta.name == name and meta.version == version:
            return Dependency(name, meta.version, cand.resolve(), "nursery", declared)
    shown_nursery = _shown_nursery(nursery)

    if index_url:
        from . import registry as reg
        # 先查来源匹配的本地远程缓存（离线模式也查缓存，只是不联网下载）
        cached = reg.try_cached(name, version, index_url)
        if cached is not None:
            return Dependency(name, version, cached, "cache", declared)
        if not offline:
            try:
                fetched = reg.fetch_package(index_url, name, version)
                return Dependency(name, version, fetched, "remote", declared)
            except reg.RegistryError as exc:
                raise ProjectError("E0004", exc.message, exc.hint) from exc

    extra_hint = "；也可配置 [registry] url = \"...\" 从静态芽圃索引拉取（或用 ya fetch 预拉取）" if not index_url else "；若希望不联网，可去掉 [registry] 或运行 ya fetch --offline 检查本地缓存"
    raise ProjectError(
        "E0004", f"在芽圃目录 {shown_nursery} 里找不到依赖「{name}」的版本 {version}",
        f"把包放到 {nursery / name / version}（含 ya.toml），或在 ya.toml 里改用 "
        f'{name} = {{ path = "../{name}" }} 指向本地包{extra_hint}。',
    )


def _resolve_locked_dependency(name: str, entry: LockEntry, declared: str,
                               index_url: str, offline: bool) -> Dependency:
    """按 ya.lock 锁定的版本找包：本地芽圃目录 → 本地缓存 → 远程索引（不重新解析版本）。"""
    nursery = _nursery_dir()
    for cand in (nursery / name / entry.version, nursery / name):
        if not (cand / "ya.toml").is_file():
            continue
        meta = _read_meta_quiet(cand, nursery)
        if meta is not None and meta.name == name and meta.version == entry.version:
            return Dependency(name, meta.version, cand.resolve(), "nursery", declared)

    if index_url:
        from . import registry as reg
        cached = reg.try_cached(name, entry.version, index_url)
        if cached is not None:
            return Dependency(name, entry.version, cached, "cache", declared)
        if not offline:
            try:
                fetched = reg.fetch_package(index_url, name, entry.version)
                return Dependency(name, entry.version, fetched, "remote", declared)
            except reg.RegistryError as exc:
                raise ProjectError("E0004", exc.message, exc.hint) from exc

    raise ProjectError(
        "E0004", f"{LOCK_NAME} 锁定了依赖「{name}」{entry.version}，但本地找不到这个版本",
        f"运行 ya fetch 联网拉取（{LOCK_NAME} 里的版本不会重新解析），"
        f"或确认本地芽圃目录与缓存里确实有 {entry.version}。",
    )


def _resolve_range_dependency(name: str, declared: str, rng: VersionRange,
                              index_url: str, offline: bool) -> Dependency:
    """版本范围：在可用版本里取满足范围的最高版本（本地芽圃目录 → 本地缓存 → 远程索引）。"""
    nursery = _nursery_dir()
    local = _nursery_versions(nursery, name)
    picked = highest_satisfying([v for v, _ in local], rng)
    if picked is not None:
        root = next(root for v, root in local if v == picked)
        return Dependency(name, picked, root, "nursery", declared)

    avail = [v for v, _ in local]
    if index_url:
        from . import registry as reg
        cached = _cached_versions(name, index_url)
        picked = highest_satisfying([v for v, _ in cached], rng)
        if picked is not None:
            root = next(root for v, root in cached if v == picked)
            return Dependency(name, picked, root, "cache", declared)
        avail.extend(v for v, _ in cached if v not in avail)
        if not offline:
            try:
                remote_versions = reg.list_versions(index_url, name)
            except reg.RegistryError as exc:
                raise ProjectError("E0004", exc.message, exc.hint) from exc
            picked = highest_satisfying(remote_versions, rng)
            if picked is not None:
                try:
                    fetched = reg.fetch_package(index_url, name, picked)
                except reg.RegistryError as exc:
                    raise ProjectError("E0004", exc.message, exc.hint) from exc
                return Dependency(name, picked, fetched, "remote", declared)
            avail.extend(v for v in remote_versions if v not in avail)

    shown_avail = "、".join(sorted(avail)) if avail else "（没有找到任何版本）"
    shown_nursery = _shown_nursery(nursery)
    if index_url:
        where = f"芽圃索引 {index_url} 与本地芽圃目录 {shown_nursery} "
        hint = f"可用版本：{shown_avail}。请放宽 ya.toml 里的版本范围，或把需要的版本补进索引/芽圃目录。"
        if offline:
            hint += "当前是 --offline 模式，没有联网查询索引。"
    else:
        where = f"芽圃目录 {shown_nursery} "
        hint = (f"可用版本：{shown_avail}。请放宽 ya.toml 里的版本范围，"
                "或用 ya pack --index 把需要的版本放进芽圃目录。")
    raise ProjectError("E0004", f"在{where}里找不到满足「{name} = {declared}」的版本", hint)


def _resolve_dependency(project_root: Path, name: str, spec: object,
                        project_registry: str | None = None,
                        offline: bool = False,
                        lock: Lockfile | None = None,
                        require_locked: bool = False,
                        update: bool = False) -> Dependency:
    declared, path_text, nursery_version, inline_registry = _parse_dependency_spec("ya.toml", name, spec)
    if path_text is not None:
        return _resolve_path_dependency(project_root, name, declared, path_text)

    rng = _range_for(declared)
    index_text = (inline_registry or project_registry or os.environ.get("YA_REGISTRY", "")).strip()
    index_url = ""
    if index_text:
        from . import registry as reg
        try:
            index_url = reg.normalize_index_url(index_text)
        except Exception:
            index_url = index_text

    entry, reason = (None, "") if update else _lock_entry_reason(lock, name, declared, rng, index_url)
    if require_locked and entry is None:
        raise ProjectError(
            "E0004", f"无法按 {LOCK_NAME} 安装依赖「{name}」：{reason}",
            f"运行 ya fetch 生成或更新 {LOCK_NAME}，或去掉 --locked。",
        )

    if entry is not None:
        dep = _resolve_locked_dependency(name, entry, declared, index_url, offline)
        dep.locked = True
    elif rng is None:
        dep = _resolve_exact_dependency(name, declared, nursery_version, index_url, offline)
    else:
        dep = _resolve_range_dependency(name, declared, rng, index_url, offline)
    if dep.source in ("cache", "remote"):
        dep.registry = index_url
    return dep


def load_project(root: Path, offline: bool = False,
                 locked: bool = False, update: bool = False) -> Project:
    root = root.resolve()
    toml_path = root / "ya.toml"
    if not toml_path.is_file():
        raise ProjectError(
            "E0003", f"目录 {_show(root)} 里没有 ya.toml",
            "在芽语言项目根目录运行命令，或先执行 ya new 项目名 生成项目骨架。",
        )
    meta = _parse_package_meta(toml_path, base=root)
    data = _read_toml(toml_path, base=root)
    raw_deps = data.get("dependencies", {})
    if raw_deps is None:
        raw_deps = {}
    if not isinstance(raw_deps, dict):
        raise ProjectError(
            "E0003", "ya.toml 里的 [dependencies] 必须是一张表",
            '写成 [dependencies]，每行写 依赖名 = "0.1.0" 或 依赖名 = { path = "../依赖名" }。',
        )
    registry_cfg = data.get("registry")
    project_registry: str | None = None
    if registry_cfg is not None:
        if not isinstance(registry_cfg, dict) or not isinstance(registry_cfg.get("url"), str):
            raise ProjectError(
                "E0003", "ya.toml 里的 [registry] 需要写 url 字段",
                '写成 [registry]，下一行写 url = "https://.../index.json"。',
            )
        project_registry = registry_cfg["url"]

    try:
        lock = Lockfile.load(root)
    except LockError as exc:
        raise ProjectError("E0003", f"{LOCK_NAME} 无法使用：{exc.message}", exc.hint) from exc

    deps: dict[str, Dependency] = {}
    for name, spec in raw_deps.items():
        if not isinstance(name, str) or not _valid_name(name):
            raise ProjectError(
                "E0003", f"ya.toml 里的依赖名「{name}」不合法",
                "依赖名用英文字母开头，只包含字母、数字、下划线或连字符，并与对方包的 name 一致。",
            )
        deps[name] = _resolve_dependency(
            root, name, spec, project_registry, offline=offline,
            lock=lock, require_locked=locked, update=update,
        )
    entry = (root / meta.entry).resolve()
    return Project(root, meta.name, meta.display, meta.version, entry, deps, toml_path, project_registry, lock)


def find_project(start: Path | None = None, offline: bool = False,
                 locked: bool = False, update: bool = False) -> Project | None:
    """从 start（默认当前目录）向上查找最近的 ya.toml；找不到返回 None。"""
    current = (start or Path.cwd()).resolve()
    if current.is_file():
        current = current.parent
    while True:
        if (current / "ya.toml").is_file():
            return load_project(current, offline=offline, locked=locked, update=update)
        parent = current.parent
        if parent == current:
            return None
        current = parent


def build_lockfile(project: Project) -> Lockfile:
    """按当前解析结果生成锁文件内容；只有缓存/远程来源记录内容指纹。

    版本与指纹都没变的依赖保留原记录，避免不同机器解析来源不同（缓存 / 远程）
    造成锁文件抖动。
    """
    entries: dict[str, LockEntry] = {}
    for name, dep in project.dependencies.items():
        sha = package_fingerprint(dep.root) if dep.source in ("cache", "remote") else ""
        old = project.lock.get(name) if project.lock is not None else None
        if (old is not None and old.version == dep.version
                and old.sha256 == sha and old.path == dep.path_text):
            entries[name] = LockEntry(
                name=name, version=old.version, source=old.source,
                registry=old.registry, path=old.path, sha256=old.sha256,
            )
            continue
        entries[name] = LockEntry(
            name=name,
            version=dep.version,
            source=dep.source,
            registry=dep.registry,
            path=dep.path_text,
            sha256=sha,
        )
    return Lockfile(entries=entries, root=project.root)


def write_lock(project: Project) -> tuple[Path, bool]:
    """把当前解析结果写入 `ya.lock`，返回 (路径, 内容是否有变化)。"""
    lock = build_lockfile(project)
    changed = lock.save(project.root)
    project.lock = lock
    return project.root / LOCK_NAME, changed


def verify_locked_dependencies(project: Project) -> None:
    """校验按 `ya.lock` 安装的依赖内容指纹；不一致时报 E0004。"""
    lock = project.lock
    if lock is None:
        return
    for name, dep in project.dependencies.items():
        if not dep.locked:
            continue
        entry = lock.get(name)
        if entry is None or not entry.sha256:
            continue
        actual = package_fingerprint(dep.root)
        if actual != entry.sha256:
            raise ProjectError(
                "E0004", f"依赖「{name}」{dep.version} 的内容与 {LOCK_NAME} 记录的指纹不一致",
                "本地缓存或芽圃里的包可能被改动；确认无误后运行 ya fetch --update 重新锁定，"
                "或清掉缓存后重新拉取。",
            )


def create_project(target: Path, name: str) -> list[Path]:
    """按 PLAN 5.2 生成项目骨架，返回写出的文件列表。"""
    if not _valid_name(name):
        raise ProjectError(
            "E0005", f"项目名「{name}」不能用",
            "项目名用英文字母开头，只包含字母、数字、下划线或连字符，例如 my-app；"
            "创建后可以在 ya.toml 里把 display 改成中文展示名。",
        )
    if target.exists():
        raise ProjectError(
            "E0005", f"目录「{name}」已经存在",
            "换一个项目名，或先删掉/移走已有目录再创建。",
        )
    src_dir = target / "src"
    test_dir = target / "tests" / "ya"
    src_dir.mkdir(parents=True)
    test_dir.mkdir(parents=True)
    files: list[Path] = []

    toml = (
        "[package]\n"
        f'name = "{name}"\n'
        f'display = "{name}"\n'
        'version = "0.1.0"\n'
        'entry = "src/main.ya"\n'
        "\n"
        "[dependencies]\n"
    )
    main_ya = (
        "# 程序入口：从 main 函数开始运行\n"
        "fn main() {\n"
        '    print("你好，芽语言！")\n'
        "}\n"
    )
    test_ya = (
        "use stdlib.test\n"
        "\n"
        "# 不写 main 时，所有 test_ 开头的无参函数会被逐个独立运行\n"
        "fn test_addition() {\n"
        '    test.assert_eq_int(1 + 1, 2, "加法")\n'
        "}\n"
    )
    for path, content in (
        (target / "ya.toml", toml),
        (src_dir / "main.ya", main_ya),
        (test_dir / "main_test.ya", test_ya),
    ):
        path.write_text(content, encoding="utf-8", newline="\n")
        files.append(path)
    return files
