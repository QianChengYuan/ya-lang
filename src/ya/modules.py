"""模块加载与跨模块名字表（v0.2）。

一个 .ya 文件就是一个模块；use a.b 从当前文件所在目录加载 a/b.ya，
模块名取路径最后一段（b）。模块里的 pub fn / pub type 对外可见。
"""

from __future__ import annotations

import dataclasses
import importlib.util
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import nodes as N
from .diagnostics import CompileError, Diagnostic, Related, Span
from .lex import tokenize
from .parse import parse
from .types import GENERIC_ALIASES

# 导入时避免顶层循环引用：resolve.Sym 只在类型注解中用到
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from .project import Project
    from .resolve import Sym


@dataclass(eq=False)
class TypeInfo:
    """一个用户声明的类型（枚举或记录）。"""

    name: str                 # 本模块内的名字，如 Shape
    module: "Module"
    kind: str                 # "enum" | "record"
    variants: list[N.Variant] = field(default_factory=list)
    fields: list[tuple[str, Span, str, Span]] = field(default_factory=list)
    pub: bool = False
    decl: Any = None
    type_params: list[str] = field(default_factory=list)
    # 用户方法：实例方法名 -> Sym；接口（kind="trait"）的声明也放在这里。
    methods: dict[str, "Sym"] = field(default_factory=dict)
    # 为这个类型实现的接口：接口名 -> {方法名: Sym}
    trait_impls: dict[str, dict[str, "Sym"]] = field(default_factory=dict)
    # 该类型实现的全部接口名（本模块内名字）
    traits: list[str] = field(default_factory=list)

    def variant(self, name: str) -> N.Variant | None:
        for v in self.variants:
            if v.name == name:
                return v
        return None


# 可以写 impl 的内建类型（Void / Never 不在其中）：标量与泛型各一组。
BUILTIN_IMPL_SCALARS = frozenset({"Int", "Float", "Bool", "String"})
BUILTIN_IMPL_GENERICS = frozenset({"List", "Option", "Result", "HashMap", "HashSet"})


def builtin_impl_registry(module: Any) -> dict[str, TypeInfo]:
    """返回 module 所属编译单元的「内建类型 impl」注册表（canonical 基名 -> 合成 TypeInfo）。

    注册表挂在 Session 上，跨模块共享（模块 A 的 `impl Int` 对模块 B 可见），
    但不跨编译单元泄漏：每次新建 Session 都是一张空表。没有 Session 的模块
    （如直接调用 resolve/check 的临时模块）退化成模块私有的一张表。
    """
    holder = getattr(module, "session", None) or module
    registry = getattr(holder, "builtin_impls", None)
    if registry is None:
        registry = {}
        setattr(holder, "builtin_impls", registry)
    return registry


def builtin_impl_type(module: Any, base: str) -> TypeInfo | None:
    """查内建类型 base 上是否已经有 impl；没有返回 None。"""
    if module is None:
        return None
    registry = getattr(getattr(module, "session", None) or module, "builtin_impls", None)
    if not registry:
        return None
    return registry.get(GENERIC_ALIASES.get(base, base))


@dataclass(eq=False)
class Module:
    """一个已解析源码的模块。"""

    name: str                 # 模块别名（use 路径最后一段；入口为文件名主干）
    display: str              # 诊断里显示的路径
    path: Path
    source: str
    program: N.Program
    types: dict[str, TypeInfo] = field(default_factory=dict)
    functions: dict[str, "Sym"] = field(default_factory=dict)
    imports: dict[str, "Module"] = field(default_factory=dict)  # 别名 -> 模块
    # 所有 impl 块（供 JavaScript 后端与方法注册使用）
    impls: list[Any] = field(default_factory=list)
    # 所属编译单元（Session）；内建类型 impl 的注册表挂在它上面
    session: Any = None


def tag_nodes(node: Any, module: Module, _seen: set[int] | None = None) -> None:
    """给整棵语法树标记所属模块，便于运行时错误定位到正确的源码。"""
    if _seen is None:
        _seen = set()
    if id(node) in _seen:
        return
    _seen.add(id(node))
    if isinstance(node, N.Node):
        node.module = module
    if dataclasses.is_dataclass(node) and not isinstance(node, type):
        for f in dataclasses.fields(node):
            if f.name == "module":
                continue
            val = getattr(node, f.name)
            if isinstance(val, (list, tuple)):
                for item in val:
                    if isinstance(item, tuple):
                        for sub in item:
                            tag_nodes(sub, module, _seen)
                    else:
                        tag_nodes(item, module, _seen)
            elif val is not None and not isinstance(val, (str, int, float, bool, Span)):
                tag_nodes(val, module, _seen)


def read_source(path: Path, display: str, span: Span | None = None,
                code: str = "E0601") -> str:
    """读取一个 .ya 文件，失败时给出友好的中文报错。"""
    if not path.is_file():
        raise CompileError([Diagnostic(
            code, f"找不到文件：{display}",
            span or Span(1, 1, 1),
            "确认文件路径写对了，并且文件确实存在。",
        )])
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise CompileError([Diagnostic(
            code, f"文件 {display} 不是 UTF-8 编码，读不出来",
            span or Span(1, 1, 1),
            "芽语言源码统一使用 UTF-8 编码，请把文件另存为 UTF-8。",
        )])


class Session:
    """一次编译所涉及的全部模块（入口 + 递归导入的模块）。"""

    def __init__(self, entry_path: Path | None = None,
                 project: "Project | None" = None,
                 source_overrides: dict[Path, str] | None = None) -> None:
        self.by_path: dict[Path, Module] = {}
        self._compiled: set[Module] = set()
        self.project = project
        # 内建类型 impl 的注册表：canonical 基名（Int / List / ...）-> 合成 TypeInfo
        self.builtin_impls: dict[str, TypeInfo] = {}
        # 允许调用方（如语言服务器）用内存中的未保存文本覆盖磁盘源码参与编译
        self._source_overrides = {
            Path(k).resolve(): v for k, v in (source_overrides or {}).items()
        }
        self.entry: Module | None = None
        if entry_path is not None:
            self.entry = self._load(entry_path.resolve(), entry_path.stem, [])

    def _fail(self, code: str, message: str, span: Span, hint: str = "",
              related: tuple[Related, ...] = ()) -> None:
        raise CompileError([Diagnostic(code, message, span, hint, related)])

    def _load(self, path: Path, alias: str, stack: list[Path]) -> Module:
        if path in stack:
            raise CompileError([Diagnostic(
                "E0603", "模块之间形成了循环导入",
                Span(1, 1, 1),
                "把互相需要的公共定义挪到第三个模块里，让导入关系变成一条单向的链。",
            )])

        cached = self.by_path.get(path)
        if cached is not None:
            return cached

        try:
            display = path.name
            source = (self._source_overrides[path]
                      if path in self._source_overrides else read_source(path, display))
            tokens = tokenize(source)
            program = parse(tokens)
        except CompileError as err:
            for d in err.diagnostics:
                if not d.path:
                    object.__setattr__(d, "path", path.name)
                    object.__setattr__(d, "source", source if "source" in locals() else "")
            raise

        module = Module(alias, path.name, path, source, program, session=self)
        tag_nodes(program, module)
        self.by_path[path] = module

        next_stack = stack + [path]
        for item in program.items:
            if isinstance(item, N.UseDecl):
                self._load_use_item(module, item, next_stack)
        return module

    def _load_use_item(self, module: Module, item: N.UseDecl,
                       stack: list[Path]) -> Module:
        """解析一条 use 并加载被导入模块；供正常编译与 REPL 增量导入共用。"""
        candidates = [
            module.path.parent.joinpath(*item.path).with_suffix(".ya"),
            Path.cwd().joinpath(*item.path).with_suffix(".ya"),
        ]
        # 标准库既支持源码目录（stdlib/*.ya），也支持随 wheel 安装的包数据（ya.stdlib）。
        stdlib_dir = _stdlib_dir()
        if stdlib_dir is not None and item.path and item.path[0] == "stdlib":
            candidates.append(stdlib_dir.joinpath(*item.path[1:]).with_suffix(".ya"))
        candidates.append(
            Path(__file__).resolve().parents[2].joinpath(*item.path).with_suffix(".ya")
        )
        if self.entry is not None:
            candidates.append(self.entry.path.parent.joinpath(*item.path).with_suffix(".ya"))
        if self.project is not None:
            # 项目入口所在目录（通常是 src/；例如 tests/ya 里的测试导入 src/ 下的模块）
            candidates.append(self.project.entry.parent.joinpath(*item.path).with_suffix(".ya"))
            # 依赖包：use 包名 → <依赖>/src/<包名>.ya；use 包名.模块 → <依赖>/src/<模块>.ya
            first = item.path[0]
            dep = self.project.dependencies.get(first)
            if dep is not None:
                if len(item.path) == 1:
                    candidates.append(dep.src / f"{first}.ya")
                else:
                    candidates.append(dep.src.joinpath(*item.path[1:]).with_suffix(".ya"))
                candidates.append(dep.src.joinpath(*item.path).with_suffix(".ya"))
        target = next((c for c in candidates if c.is_file()), candidates[0])
        use_alias = item.path[-1]
        if use_alias in module.imports:
            first = next(
                (u for u in module.program.items
                 if isinstance(u, N.UseDecl) and u.path[-1] == use_alias),
                None,
            )
            related = (Related(first.path_span, f"之前在这里导入了「{use_alias}」"),) if first else ()
            self._fail("E0605", f"导入的模块名「{use_alias}」重复了", item.path_span,
                       "同一个文件里不能有两条 use 导入同名模块；给它们起不同的目录名。",
                       related)
        if not target.is_file():
            shown = "/".join(item.path) + ".ya"
            self._fail("E0601", f"找不到要导入的模块「{'.'.join(item.path)}」",
                       item.path_span,
                       f"在当前文件所在目录或工作目录下补上 {shown} 这个文件，或检查 use 的路径。")
        try:
            imported = self._load(target.resolve(), use_alias, stack)
        except CompileError as err:
            if err.diagnostics and err.diagnostics[0].code == "E0603":
                # 把循环导入的位置指向实际的 use 语句
                err.diagnostics[0] = dataclasses.replace(
                    err.diagnostics[0], span=item.path_span,
                )
            raise
        module.imports[use_alias] = imported
        return imported

    # ---- 跨模块查询 ----

    @staticmethod
    def lookup_type(module: Module, name: str) -> TypeInfo | None:
        """按当前模块视角查类型：Shape 查本模块，text.Shape 查导入模块。"""
        if "." in name:
            alias, rest = name.split(".", 1)
            imp = module.imports.get(alias)
            if imp is None:
                return None
            ti = imp.types.get(rest)
            return ti if (ti is not None and ti.pub) else None
        return module.types.get(name)

    @staticmethod
    def qualify(module: Module, ti: TypeInfo) -> str:
        """返回当前模块视角下某个类型的 canonical 名。"""
        if ti.module is module:
            return ti.name
        for alias, imp in module.imports.items():
            if imp is ti.module:
                return alias + "." + ti.name
        return ti.name

    def _compile_roots(self, roots: list[Module]) -> None:
        from .check import check as type_check
        from .diagnostics import attach_source
        from .resolve import resolve as name_resolve

        order: list[Module] = []
        seen: set[Module] = set()

        def visit(m: Module) -> None:
            if m in seen:
                return
            seen.add(m)
            for imp in m.imports.values():
                visit(imp)
            order.append(m)

        for root in roots:
            visit(root)
        all_errors: list[Diagnostic] = []
        for m in order:
            if m in self._compiled:
                continue
            module_errors: list[Diagnostic] = []
            try:
                name_resolve(m.program, m)
            except CompileError as err:
                module_errors.extend(attach_source(err, m.display, m.source).diagnostics)
            # 即使部分语句名称解析失败，也检查其余未损坏语句以收集独立类型错误。
            try:
                type_check(m.program, m)
            except CompileError as err:
                module_errors.extend(attach_source(err, m.display, m.source).diagnostics)
            if module_errors:
                all_errors.extend(module_errors)
            else:
                self._compiled.add(m)
        if all_errors:
            unique: dict[tuple[Any, ...], Diagnostic] = {}
            for d in all_errors:
                key = (d.path, d.code, d.span.line, d.span.column, d.message)
                unique.setdefault(key, d)
            ordered = sorted(unique.values(),
                             key=lambda d: (d.path, d.span.line, d.span.column))
            raise CompileError(ordered)

    def compile(self) -> Module:
        """按依赖顺序对全部模块做名称解析与类型检查，返回入口模块。"""
        if self.entry is None:
            raise AssertionError("Session 没有入口模块")
        self._compile_roots([self.entry])
        return self.entry


def _stdlib_dir() -> Path | None:
    """返回标准库 .ya 文件所在目录，兼容源码树、普通 wheel 安装与 PEP 660 可编辑安装。"""
    direct = Path(__file__).resolve().parent / "stdlib"
    if direct.is_dir():
        return direct
    try:
        spec = importlib.util.find_spec("ya.stdlib")
    except (ImportError, AttributeError, ValueError):
        spec = None
    if spec is not None:
        if spec.submodule_search_locations:
            candidate = Path(next(iter(spec.submodule_search_locations)))
            if candidate.is_dir():
                return candidate
        if spec.origin:
            candidate = Path(spec.origin).resolve().parent
            if candidate.is_dir():
                return candidate
    source_tree = Path(__file__).resolve().parents[2] / "stdlib"
    return source_tree if source_tree.is_dir() else None


def load_import(session: Session, module: Module, item: N.UseDecl) -> Module:
    """REPL 增量导入：加载并编译 use 的模块；失败时回滚模块缓存与导入表。"""
    before_paths = set(session.by_path)
    before_compiled = set(session._compiled)
    before_imports = dict(module.imports)
    try:
        imported = session._load_use_item(module, item, [])
        session._compile_roots([imported])
    except Exception:
        module.imports.clear()
        module.imports.update(before_imports)
        for path in set(session.by_path) - before_paths:
            del session.by_path[path]
        session._compiled.clear()
        session._compiled.update(before_compiled)
        raise
    return module.imports[item.path[-1]]


def compile_entry(path: Path, project: "Project | None" = None):
    """编译入口文件及其依赖，返回入口模块。"""
    return Session(path, project=project).compile()
