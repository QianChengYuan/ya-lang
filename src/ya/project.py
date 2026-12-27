"""芽语言项目配置与依赖管理雏形（v0.5）。

一个芽语言项目由根目录的 `ya.toml` 描述：

    [package]
    name = "hello-ya"
    display = "你好芽"
    version = "0.1.0"
    entry = "src/main.ya"

    [dependencies]
    tools = "0.1.0"                    # 从本地芽圃目录查找
    utils = { path = "../utils" }      # 使用本地路径

依赖查找规则（原型阶段）：
- `{ path = "..." }`：相对于当前项目根目录解析，必须包含合法的 `ya.toml`；
- `"版本号"`：在芽圃目录中查找，路径为 `$YA_NURSERY/<包名>/<版本>/`，
  未设置环境变量 `YA_NURSERY` 时默认为 `~/.ya/nursery/`；
- 版本号只做精确匹配，暂不支持语义化版本范围。
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")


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
    source: str                    # "path" | "nursery"
    declared: str = ""
    path_text: str = ""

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


def _parse_dependency_spec(shown: str, name: str, spec: object) -> tuple[str, str | None, str | None]:
    """返回 (声明版本, 本地路径, 芽圃版本)。"""
    if isinstance(spec, str):
        if not spec.strip():
            raise ProjectError("E0003", f"{shown} 里依赖「{name}」的版本号是空的",
                               f'写成 {name} = "0.1.0"，或用 {name} = {{ path = "../{name}" }}。')
        return (spec, None, spec)
    if isinstance(spec, dict):
        path = spec.get("path")
        version = spec.get("version")
        if path is not None and not isinstance(path, str):
            raise ProjectError("E0003", f"{shown} 里依赖「{name}」的 path 必须是文本",
                               f'写成 {name} = {{ path = "../{name}" }}。')
        if version is not None and not isinstance(version, str):
            raise ProjectError("E0003", f"{shown} 里依赖「{name}」的 version 必须是文本",
                               f'写成 {name} = {{ version = "0.1.0" }}。')
        unknown = set(spec) - {"path", "version"}
        if unknown:
            keys = "、".join(sorted(unknown))
            raise ProjectError("E0003", f"{shown} 里依赖「{name}」有不认识的字段：{keys}",
                               f'依赖只支持 path 与 version，例如 {name} = {{ path = "../{name}" }}。')
        if path is not None:
            return (version or "", path, None)
        if version is not None:
            return (version, None, version)
    raise ProjectError(
        "E0003", f"{shown} 里依赖「{name}」的写法不正确",
        f'写成 {name} = "0.1.0"，或 {name} = {{ path = "../{name}" }}，或 {name} = {{ version = "0.1.0" }}。',
    )


def _nursery_dir() -> Path:
    custom = os.environ.get("YA_NURSERY", "").strip()
    if custom:
        return Path(custom).expanduser().resolve()
    return Path.home() / ".ya" / "nursery"


def _resolve_dependency(project_root: Path, name: str, spec: object) -> Dependency:
    declared, path_text, nursery_version = _parse_dependency_spec("ya.toml", name, spec)
    if path_text is not None:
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
        if declared and meta.version != declared:
            raise ProjectError(
                "E0004", f"依赖「{name}」声明的版本是 {declared}，但本地包的版本是 {meta.version}",
                f'把 ya.toml 里的版本改成 "{meta.version}"，或者不要写 version 字段。',
            )
        return Dependency(name, meta.version, root, "path", declared, path_text)

    nursery = _nursery_dir()
    candidates = [
        nursery / name / (nursery_version or declared),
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
        if meta.name == name and meta.version == (nursery_version or declared):
            return Dependency(name, meta.version, cand.resolve(), "nursery", declared)
    shown_nursery = _show(nursery.resolve(), Path.cwd()) if nursery.is_relative_to(Path.cwd()) else str(nursery)
    version = nursery_version or declared
    raise ProjectError(
        "E0004", f"在芽圃目录 {shown_nursery} 里找不到依赖「{name}」的版本 {version}",
        f"把包放到 {nursery / name / version}（含 ya.toml），或在 ya.toml 里改用 "
        f'{name} = {{ path = "../{name}" }} 指向本地包。',
    )


def load_project(root: Path) -> Project:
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
    deps: dict[str, Dependency] = {}
    for name, spec in raw_deps.items():
        if not isinstance(name, str) or not _valid_name(name):
            raise ProjectError(
                "E0003", f"ya.toml 里的依赖名「{name}」不合法",
                "依赖名用英文字母开头，只包含字母、数字、下划线或连字符，并与对方包的 name 一致。",
            )
        deps[name] = _resolve_dependency(root, name, spec)
    entry = (root / meta.entry).resolve()
    return Project(root, meta.name, meta.display, meta.version, entry, deps, toml_path)


def find_project(start: Path | None = None) -> Project | None:
    """从 start（默认当前目录）向上查找最近的 ya.toml；找不到返回 None。"""
    current = (start or Path.cwd()).resolve()
    if current.is_file():
        current = current.parent
    while True:
        if (current / "ya.toml").is_file():
            return load_project(current)
        parent = current.parent
        if parent == current:
            return None
        current = parent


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
        "fn main() {\n"
        '    test.assert_eq_int(1 + 1, 2, "加法")\n'
        '    print("项目测试通过")\n'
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
