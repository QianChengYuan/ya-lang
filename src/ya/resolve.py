"""阶段 3：名称解析（resolver）。

输入：语法树
输出：同一棵语法树，但每个名字都指向它的声明（Node.sym 被填上 Sym）

v0.2 规则（见 docs/SPEC.md 第 9 节与 docs/SCOPE_v0.2.md）：
- 作用域链：全局（函数、构造器与内建名字）→ 函数（参数 + 函数体顶层）→ 代码块 → match 分支；
- 内层代码块可以遮蔽外层的变量（允许），同一作用域里重复声明报 E0402；
- 变量不能和函数名、构造器名、内建名字重名（E0402）；
- 未声明的名字报 E0401，并尽量猜一个最接近的名字写进提示；
- 给 let 变量或参数重新赋值报 E0403；
- 登记 type 声明、枚举构造器与 use 导入的模块，检查跨模块可见性（E06xx）。
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any, Optional

from . import nodes as N
from .diagnostics import CompileError, Diagnostic, Related, Span
from .modules import (
    BUILTIN_IMPL_GENERICS, BUILTIN_IMPL_SCALARS, TypeInfo, builtin_impl_registry,
)
from .types import GENERIC_ALIASES, GENERIC_ARITY


def _split_type_name(name: str) -> tuple[str, list[str]]:
    """把 'Box<Int, String>' 拆成 ('Box', ['Int', 'String'])；不是泛型时参数为空。"""
    if "<" not in name or not name.endswith(">"):
        return name, []
    base, rest = name.split("<", 1)
    inner = rest[:-1]
    args: list[str] = []
    depth = 0
    cur = ""
    for ch in inner:
        if ch in "(<":
            depth += 1
            cur += ch
        elif ch in ")>":
            depth -= 1
            cur += ch
        elif ch == "," and depth == 0:
            args.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        args.append(cur.strip())
    return base, args


# 顶层函数通过名字调用的内建函数
BUILTINS: dict[str, dict[str, Any]] = {
    # name -> {arity: None 表示个数不限, ret: 返回类型, params: 参数类型}
    "print": {"arity": None, "ret": "Void", "params": []},
    "print_err": {"arity": None, "ret": "Void", "params": []},
    "input": {"arity": 0, "ret": "String", "params": []},
    "read_file": {"arity": 1, "ret": "Result<String,String>", "params": ["String"]},
    "write_file": {"arity": 2, "ret": "Result<Bool,String>", "params": ["String", "String"]},
    "append_file": {"arity": 2, "ret": "Result<Bool,String>", "params": ["String", "String"]},
    "env_get": {"arity": 1, "ret": "Option<String>", "params": ["String"]},
    "exit": {"arity": 1, "ret": "Never", "params": ["Int"]},
    "join_text": {"arity": 2, "ret": "String", "params": ["List<String>", "String"]},
    "random": {"arity": 0, "ret": "Float", "params": []},
    "abort": {"arity": 1, "ret": "Never", "params": ["String"]},
    "panic": {"arity": 1, "ret": "Never", "params": ["String"]},
    "command_args": {"arity": 0, "ret": "List<String>", "params": []},
    "time_now": {"arity": 0, "ret": "Int", "params": []},
    "time_now_ms": {"arity": 0, "ret": "Int", "params": []},
    "from_code_point": {"arity": 1, "ret": "Option<String>", "params": ["Int"]},
    "regex_matches": {"arity": 2, "ret": "Result<Bool,String>", "params": ["String", "String"]},
    "regex_find_all": {"arity": 2, "ret": "Result<List<String>,String>", "params": ["String", "String"]},
    "regex_replace": {"arity": 3, "ret": "Result<String,String>", "params": ["String", "String", "String"]},
    "regex_split": {"arity": 2, "ret": "Result<List<String>,String>", "params": ["String", "String"]},
    # 集合构造器：类型由检查器从上下文推断，运行时创建空集合
    "HashMap": {"arity": 0, "ret": "Void", "params": []},
    "HashSet": {"arity": 0, "ret": "Void", "params": []},
    "Map": {"arity": 0, "ret": "Void", "params": []},
    "Set": {"arity": 0, "ret": "Void", "params": []},
}


@dataclass(eq=False)
class Sym:
    """一个名字的声明。用对象身份区分不同的声明（遮蔽时各是各的）。"""

    name: str
    kind: str                 # "fn" | "ctor" | "param" | "let" | "var" | "builtin" | "type"
    span: Span
    ty: str = "Void"          # 变量：变量类型；函数：返回类型；构造器：所属类型
    mutable: bool = False
    params: list[str] = field(default_factory=list)   # 函数参数类型 / 构造器字段类型
    arity: Optional[int] = 0                          # 参数个数；None 表示不限
    decl: Any = None
    pub: bool = False
    owner: Optional[TypeInfo] = None   # 构造器所属类型
    variant: str = ""                  # 构造器分支名
    type_params: list[str] = field(default_factory=list)       # 泛型函数/方法的类型参数
    constraints: list[tuple[str, str]] = field(default_factory=list)  # where 约束
    impl_decl: Any = None              # 方法所属的 ImplDecl


class _Resolver:
    def __init__(self, module: Any = None) -> None:
        self.module = module
        self.globals: dict[str, Sym] = {}
        self.scopes: list[dict[str, Sym]] = [self.globals]
        self.errors: list[Diagnostic] = []
        self.loop_depth = 0
        for name, info in BUILTINS.items():
            self.globals[name] = Sym(name, "builtin", Span(1, 1, 1), ty=info["ret"],
                                     params=info["params"], arity=info["arity"])

    # ---- 基础 ----

    def fail(self, code: str, message: str, span: Span, hint: str = "",
             related: tuple[Related, ...] = ()) -> None:
        raise CompileError([Diagnostic(code, message, span, hint, related)])

    def visible_names(self) -> list[str]:
        names: list[str] = []
        for scope in self.scopes:
            names.extend(scope.keys())
        if self.module is not None:
            names.extend(self.module.types.keys())
        return names

    def lookup(self, name: str) -> Optional[Sym]:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    def _suggest(self, name: str) -> str:
        close = difflib.get_close_matches(name, self.visible_names(), n=1, cutoff=0.5)
        if close:
            return f"是不是想写「{close[0]}」？检查一下拼写。"
        return "这个名字还没声明。先用 let 声明它，或者检查拼写。"

    def _suggest_fn(self, name: str) -> str:
        fns = [n for n, s in self.globals.items() if s.kind in ("fn", "builtin", "ctor")]
        close = difflib.get_close_matches(name, fns, n=1, cutoff=0.5)
        if close:
            return f"是不是想写「{close[0]}」？检查一下拼写。"
        return f"先用 fn {name}(...) 定义它，或者检查拼写。"

    def _declare_global(self, sym: Sym, what: str) -> None:
        prev = self.globals.get(sym.name)
        if prev is not None:
            self.fail("E0402", f"已经有一个叫「{sym.name}」的{what}了", sym.span,
                      "给其中一个换个名字。",
                      (Related(prev.span, f"「{sym.name}」之前在这里定义过"),))
        self.globals[sym.name] = sym

    # ---- 入口 ----

    def resolve_program(self, program: N.Program, module: Any = None) -> None:
        if module is not None:
            self.module = module

        # 第一遍：登记全部类型、trait 与函数；单条声明出错不阻止其余声明。
        for item in program.items:
            if isinstance(item, N.TypeDecl):
                try:
                    self._register_type(item)
                except CompileError as err:
                    self.errors.extend(err.diagnostics)
                    item.has_error = True
            elif isinstance(item, N.TraitDecl):
                try:
                    self._register_trait(item)
                except CompileError as err:
                    self.errors.extend(err.diagnostics)
                    item.has_error = True
        for item in program.items:
            if isinstance(item, N.FnDecl):
                try:
                    sym = Sym(item.name, "fn", item.name_span, ty=item.ret or "Void",
                              params=[p.type_name for p in item.params],
                              arity=len(item.params), decl=item, pub=item.pub,
                              type_params=list(item.type_params),
                              constraints=list(item.constraints))
                    item.sym = sym
                    if self.module is not None:
                        self.module.functions[item.name] = sym
                    self._declare_global(sym, "函数")
                except CompileError as err:
                    self.errors.extend(err.diagnostics)
                    item.has_error = True

        # 第二遍：登记 impl 块的方法签名（方法体稍后再解析）。
        for item in program.items:
            if isinstance(item, N.ImplDecl):
                try:
                    self._register_impl(item)
                except CompileError as err:
                    self.errors.extend(err.diagnostics)
                    item.has_error = True

        # 第三遍：解析每个函数与 impl 方法的函数体。
        for item in program.items:
            if isinstance(item, N.FnDecl) and not getattr(item, "has_error", False):
                self._resolve_fn(item)
            elif isinstance(item, N.ImplDecl) and not getattr(item, "has_error", False):
                for fn in item.methods:
                    if not getattr(fn, "has_error", False):
                        self._resolve_fn(fn, owner=item.sym.owner if item.sym else None)
        if self.errors:
            raise CompileError(self.errors)

    def resolve_item(self, item: Any) -> None:
        """REPL 增量解析：按输入顺序登记并解析单个顶层条目。"""
        start_errors = len(self.errors)
        try:
            if isinstance(item, N.TypeDecl):
                self._register_type(item)
                return
            if isinstance(item, N.TraitDecl):
                self._register_trait(item)
                return
            if isinstance(item, N.FnDecl):
                sym = Sym(item.name, "fn", item.name_span, ty=item.ret or "Void",
                          params=[p.type_name for p in item.params],
                          arity=len(item.params), decl=item, pub=item.pub,
                          type_params=list(item.type_params),
                          constraints=list(item.constraints))
                item.sym = sym
                if self.module is not None:
                    self.module.functions[item.name] = sym
                self._declare_global(sym, "函数")
                self._resolve_fn(item)
            elif isinstance(item, N.ImplDecl):
                self._register_impl(item)
                for fn in item.methods:
                    if not getattr(fn, "has_error", False):
                        self._resolve_fn(fn, owner=item.sym.owner if item.sym else None)
            elif not isinstance(item, N.UseDecl):
                self.scopes = [self.globals]
                self._resolve_stmt(item)
        finally:
            self.scopes = [self.globals]
            new_errors = self.errors[start_errors:]
            del self.errors[start_errors:]
            if new_errors:
                raise CompileError(new_errors)

    def _register_type(self, td: N.TypeDecl) -> None:
        if td.name in self.globals:
            prev = self.globals[td.name]
            self.fail("E0402", f"「{td.name}」已经是一个函数或内建名字了，不能当作类型名",
                      td.name_span, "给这个类型换个名字。",
                      (Related(prev.span, f"「{td.name}」之前在这里定义过"),))
        if self.module is not None and td.name in self.module.types:
            prev = self.module.types[td.name].decl
            self.fail("E0402", f"已经有一个叫「{td.name}」的类型了", td.name_span,
                      "给其中一个换个名字。",
                      (Related(prev.name_span, f"「{td.name}」之前在这里定义过"),))
        ti = TypeInfo(td.name, self.module, td.kind, td.variants, td.fields,
                      td.pub, td, type_params=list(td.type_params))
        td.sym = Sym(td.name, "type", td.name_span, decl=ti, pub=td.pub)
        if self.module is not None:
            self.module.types[td.name] = ti
        if td.kind == "enum":
            seen_variants: set[str] = set()
            for v in td.variants:
                if v.name in seen_variants:
                    self.fail("E0402", f"类型 {td.name} 里有两个叫「{v.name}」的分支",
                              v.name_span, "给其中一个分支换个名字。")
                seen_variants.add(v.name)
                ctor = Sym(v.name, "ctor", v.name_span, ty=td.name,
                           params=[f[2] for f in v.fields],
                           arity=len(v.fields), decl=v, pub=td.pub,
                           owner=ti, variant=v.name)
                self._declare_global(ctor, "构造器")

    def _register_trait(self, td: N.TraitDecl) -> None:
        if td.name in self.globals:
            prev = self.globals[td.name]
            self.fail("E0402", f"「{td.name}」已经是一个函数或内建名字了，不能当作接口名",
                      td.name_span, "给这个接口换个名字。",
                      (Related(prev.span, f"「{td.name}」之前在这里定义过"),))
        if self.module is not None and td.name in self.module.types:
            prev = self.module.types[td.name]
            self.fail("E0402", f"已经有一个叫「{td.name}」的类型或接口了", td.name_span,
                      "给其中一个换个名字。",
                      (Related(prev.name_span, f"「{td.name}」之前在这里定义过"),))
        ti = TypeInfo(td.name, self.module, "trait", [], [], td.pub, td)
        td.sym = Sym(td.name, "type", td.name_span, decl=ti, pub=td.pub)
        if self.module is not None:
            self.module.types[td.name] = ti
        seen: set[str] = set()
        for m in td.methods:
            if m.name in seen:
                self.fail("E0402", f"接口 {td.name} 里有两个叫「{m.name}」的方法",
                          m.name_span, "给其中一个方法换个名字。")
            seen.add(m.name)
            params = [p.type_name for p in m.params]
            for p in m.params:
                p.sym = Sym(p.name, "param", p.name_span,
                            ty=(td.name if p.is_self else p.type_name), mutable=False)
            sym = Sym(m.name, "method", m.name_span, ty=m.ret or "Void",
                      params=params, arity=len(params), decl=m, pub=td.pub,
                      owner=ti, variant=td.name)
            m.sym = sym
            ti.methods[m.name] = sym

    def _builtin_impl_target(self, base: str, args: list[str],
                             im: N.ImplDecl) -> Optional[TypeInfo]:
        """内建类型的 impl：返回（或创建）编译单元共享的合成 TypeInfo；不是内建类型返回 None。"""
        canonical = GENERIC_ALIASES.get(base, base)
        if canonical in BUILTIN_IMPL_SCALARS:
            if args or im.type_params:
                self.fail(
                    "E0301",
                    f"内建类型 {canonical} 不带类型参数，impl 也不能声明类型参数",
                    im.type_span,
                    f"写成 impl {canonical} {{ ... }}，或 impl 接口名 for {canonical} {{ ... }}。",
                )
            arity = 0
        elif canonical in BUILTIN_IMPL_GENERICS:
            arity = GENERIC_ARITY[canonical]
            if len(args) != arity or list(im.type_params) != args:
                names = [f"T{i + 1}" for i in range(arity)]
                self.fail(
                    "E0301",
                    f"内建泛型类型 {canonical} 的 impl 只能写成全泛型形式",
                    im.type_span,
                    f"写成 impl<{', '.join(names)}> {canonical}<{', '.join(names)}> {{ ... }}；"
                    "内建类型不支持按具体类型实参特化。",
                )
        elif base in ("Void", "Never"):
            self.fail(
                "E0303", f"「{base}」不能写 impl", im.type_span,
                "可以给 Int、Float、Bool、String、List、Option、Result、HashMap、HashSet "
                "或自己声明的类型写 impl。",
            )
        else:
            return None
        registry = builtin_impl_registry(self.module)
        ti = registry.get(canonical)
        if ti is None:
            ti = TypeInfo(canonical, None, "builtin",
                          type_params=[f"T{i + 1}" for i in range(arity)])
            registry[canonical] = ti
        return ti

    @staticmethod
    def _builtin_method_names(base: str) -> set[str]:
        """内建类型自带的成员方法名（impl 不能覆盖它们）。"""
        from .check import (
            LIST_METHODS, MAP_METHODS, METHODS, OPTION_METHODS, RESULT_METHODS,
            SET_METHODS,
        )
        if base == "List":
            return set(LIST_METHODS) | {"sort", "sort_by"}
        if base == "HashMap":
            return set(MAP_METHODS)
        if base == "HashSet":
            return set(SET_METHODS)
        if base == "Option":
            return set(OPTION_METHODS)
        if base == "Result":
            return set(RESULT_METHODS) | {"map_err"}
        return set(METHODS.get(base, {}))

    def _register_impl(self, im: N.ImplDecl) -> None:
        type_name = im.type_name
        base, args = _split_type_name(type_name)
        ti = self._builtin_impl_target(base, args, im)
        is_builtin = ti is not None
        if ti is None:
            ti = self._lookup_type(base, im.type_span)
        if ti.kind == "trait":
            self.fail("E0303", f"「{base}」是接口，不能用 impl 直接为它写方法",
                      im.type_span, "用 impl 接口名 for 类型名 { ... } 为某个类型实现接口。")
        trait_ti: TypeInfo | None = None
        if im.trait_name is not None:
            trait_base, _ = _split_type_name(im.trait_name)
            trait_ti = self._lookup_type(trait_base, im.trait_span)
            if trait_ti.kind != "trait":
                self.fail("E0303", f"「{trait_base}」不是接口，不能出现在 impl ... for 前面",
                          im.trait_span, "先写 trait 接口名 { ... } 声明接口。")
        if len(args) != len(ti.type_params):
            self.fail("E0301", f"类型「{ti.name}」需要 {len(ti.type_params)} 个类型参数，这里写了 {len(args)} 个",
                      im.type_span, f"写成 impl {ti.name}<...> 的形式。")
        sym = Sym(f"impl {type_name}", "impl", im.span, decl=im, pub=im.pub, owner=ti,
                  type_params=list(im.type_params))
        im.sym = sym
        if self.module is not None:
            self.module.impls.append(im)
        builtin_names = self._builtin_method_names(ti.name) if is_builtin else set()
        seen: set[str] = set()
        for fn in im.methods:
            if fn.name in seen:
                self.fail("E0402", f"在 impl {type_name} 里有两个叫「{fn.name}」的方法",
                          fn.name_span, "给其中一个方法换个名字。")
            seen.add(fn.name)
            if is_builtin and fn.name in builtin_names:
                self.fail(
                    "E0402",
                    f"内建类型 {ti.name} 已经有方法「{fn.name}」，impl 不能覆盖它",
                    fn.name_span,
                    f"给方法换个名字；{ti.name} 自带的方法有："
                    + "、".join(sorted(builtin_names)) + "。",
                )
            if is_builtin and fn.name in ti.methods:
                prev = ti.methods[fn.name]
                self.fail(
                    "E0402",
                    f"类型 {ti.name} 已经有方法「{fn.name}」了",
                    fn.name_span,
                    "同一个类型上不能有两个同名方法；给其中一个换个名字。",
                    (Related(prev.span, f"「{fn.name}」之前在这里定义过"),),
                )
            if trait_ti is not None:
                tm = trait_ti.methods.get(fn.name)
                if tm is None:
                    self.fail("E0303", f"接口 {trait_ti.name} 里没有叫「{fn.name}」的方法",
                              fn.name_span, f"检查接口声明的 {', '.join(trait_ti.methods) or '（空）'}。")
                if len(tm.params) != len(fn.params):
                    self.fail("E0301", f"方法「{fn.name}」与接口 {trait_ti.name} 的参数个数不一致",
                              fn.name_span, "让实现的参数个数和接口签名一致。")
            # self 参数的类型就是被实现的类型
            params = [type_name if p.is_self else p.type_name for p in fn.params]
            msym = Sym(fn.name, "method", fn.name_span, ty=fn.ret or "Void",
                       params=params, arity=len(params), decl=fn, pub=im.pub,
                       owner=ti, type_params=list(im.type_params) + list(fn.type_params),
                       impl_decl=im)
            fn.sym = msym
            ti.methods[fn.name] = msym
            if trait_ti is not None:
                if fn.name in ti.trait_impls.get(trait_ti.name, {}):
                    self.fail("E0402", f"类型 {base} 重复实现了接口 {trait_ti.name} 的方法「{fn.name}」",
                              fn.name_span, "一个类型对同一接口只能有一份实现。")
                ti.trait_impls.setdefault(trait_ti.name, {})[fn.name] = msym
        if trait_ti is not None:
            ti.traits.append(trait_ti.name)
            # 检查接口方法是否都实现了
            for mname in trait_ti.methods:
                if mname not in ti.trait_impls.get(trait_ti.name, {}):
                    self.fail("E0303", f"类型 {base} 没有实现接口 {trait_ti.name} 的方法「{mname}」",
                              im.span, f"在 impl {trait_ti.name} for {base} 里补上方法 {mname}。")

    def _resolve_fn(self, fn: N.FnDecl, owner: Optional[TypeInfo] = None,
                    local: bool = False) -> None:
        saved = self.scopes
        if local:
            self.scopes = saved + [{}]
        else:
            self.scopes = [self.globals, {}]
        try:
            for p in fn.params:
                try:
                    if p.is_self:
                        sym = Sym(p.name, "param", p.name_span, mutable=False,
                                  ty=owner.name if owner is not None else "Self")
                    else:
                        sym = Sym(p.name, "param", p.name_span, ty=p.type_name, mutable=False)
                    p.sym = sym
                    self._declare_param_or_local(sym, "参数")
                except CompileError as err:
                    self.errors.extend(err.diagnostics)
                    p.has_error = True
            self._resolve_stmt_list(fn.body.items, fn.body)
        finally:
            self.scopes = saved if local else [self.globals]

    def _declare_var_symbol(self, node: N.VarDecl, broken: bool = False) -> None:
        sym = Sym(node.name, "var" if node.mutable else "let", node.name_span,
                  ty="Error" if broken else (node.annotation or None), mutable=node.mutable, decl=node)
        node.sym = sym
        self._declare_param_or_local(sym, "变量")

    def _resolve_stmt_list(self, items: list[Any], owner: Any) -> None:
        for stmt in items:
            if getattr(stmt, "has_error", False):
                owner.has_error = True
                continue
            try:
                self._resolve_stmt(stmt)
            except CompileError as err:
                self.errors.extend(err.diagnostics)
                stmt.has_error = True
                owner.has_error = True
                if isinstance(stmt, N.VarDecl) and stmt.sym is None:
                    try:
                        self._declare_var_symbol(stmt, broken=True)
                    except CompileError as dup:
                        self.errors.extend(dup.diagnostics)

    def _declare_param_or_local(self, sym: Sym, what: str) -> None:
        scope = self.scopes[-1]
        prev = scope.get(sym.name)
        if prev is not None:
            self.fail("E0402", f"「{sym.name}」在同一作用域里已经声明过了", sym.span,
                      f"给这个{what}换个名字。",
                      (Related(prev.span, f"「{sym.name}」之前在这里声明过"),))
        # 局部名字不能和函数名、构造器名、内建名字重名
        top = self.globals.get(sym.name)
        if top is not None and top.kind in ("fn", "builtin", "ctor"):
            what_top = {"fn": "函数", "builtin": "内建函数", "ctor": "构造器"}[top.kind]
            self.fail("E0402", f"「{sym.name}」已经是{what_top}的名字了，不能再用作变量名",
                      sym.span, f"换一个{what}名字，例如 {sym.name}_value。")
        scope[sym.name] = sym

    # ---- 语句 ----

    def _resolve_stmt(self, node: Any) -> None:
        if isinstance(node, N.FnDecl):
            # 局部函数：先声明自己（允许递归），再解析函数体；可以捕获外层局部变量。
            sym = Sym(node.name, "fn", node.name_span, ty=node.ret or "Void",
                      params=[p.type_name for p in node.params], arity=len(node.params),
                      decl=node, type_params=list(node.type_params),
                      constraints=list(node.constraints))
            node.sym = sym
            self._declare_param_or_local(sym, "函数")
            self._resolve_fn(node, local=True)
            return
        if isinstance(node, N.VarDecl):
            if node.value is not None:
                self._resolve_expr(node.value)
            self._declare_var_symbol(node)
            return
        if isinstance(node, N.Assign):
            self._resolve_assign(node)
            self._resolve_expr(node.value)
            return
        if isinstance(node, N.ReturnStmt):
            if node.value is not None:
                self._resolve_expr(node.value)
            return
        if isinstance(node, (N.BreakStmt, N.ContinueStmt)):
            if self.loop_depth <= 0:
                what = "break" if isinstance(node, N.BreakStmt) else "continue"
                self.fail("E0207", f"{what} 只能写在 for 或 while 循环里", node.span,
                          f"把 {what} 放进循环体中；提前结束整个函数请用 return。")
            return
        if isinstance(node, N.WhileStmt):
            self._resolve_expr(node.cond)
            self.loop_depth += 1
            try:
                self._resolve_block(node.body, new_scope=True)
            finally:
                self.loop_depth -= 1
            return
        if isinstance(node, N.ForRangeStmt):
            self._resolve_expr(node.iterable)
            self.scopes.append({})
            self.loop_depth += 1
            try:
                var = node.var
                # 循环变量类型由检查阶段根据区间或列表元素确定
                sym = Sym(var.name, "let", var.name_span, ty=None, mutable=False, decl=var)
                var.sym = sym
                self._declare_param_or_local(sym, "循环变量")
                self._resolve_stmt_list(node.body.items, node.body)
            finally:
                self.loop_depth -= 1
                self.scopes.pop()
            return
        if isinstance(node, N.LetDestructure):
            self._resolve_expr(node.value)
            self._resolve_pattern(node.pattern)
            return
        if isinstance(node, N.ExprStmt):
            self._resolve_expr(node.expr)
            return
        if isinstance(node, N.Block):
            self._resolve_block(node, new_scope=True)
            return
        raise AssertionError(f"未处理的语句节点：{type(node).__name__}")

    def _resolve_block(self, block: N.Block, new_scope: bool) -> None:
        if new_scope:
            self.scopes.append({})
        try:
            self._resolve_stmt_list(block.items, block)
        finally:
            if new_scope:
                self.scopes.pop()

    def _resolve_assign(self, node: N.Assign) -> None:
        ref = node.target
        if isinstance(ref, N.IndexExpr):
            # 列表元素赋值 xs[i] = v 与 .set 一样属于浅不可变允许的原地修改，不受 let/var 限制
            self._resolve_expr(ref.receiver)
            self._resolve_expr(ref.index)
            return
        sym = self.lookup(ref.name)
        if sym is None:
            self.fail("E0401", f"名字「{ref.name}」还没有声明，不能给它赋值", ref.span, self._suggest(ref.name))
        if sym.kind in ("fn", "builtin", "ctor"):
            self.fail("E0403", f"「{ref.name}」不是变量，不能赋值", ref.span,
                      "函数名和构造器名不能被重新赋值；给它换个名字，或者写一个新的变量。")
        ref.sym = sym
        if not sym.mutable:
            if sym.kind == "param":
                self.fail("E0403", f"参数「{ref.name}」不能在函数里重新赋值", ref.span,
                          f"参数默认不可修改；需要一个能改的副本，就写 var copy = {ref.name}。",
                          (Related(sym.span, f"参数 {ref.name} 在这里声明"),))
            self.fail("E0403", f"「{ref.name}」是用 let 声明的，不能重新赋值", ref.span,
                      f"要修改它，把声明改成 var {ref.name} = ...；不需要修改就换个新名字。",
                      (Related(sym.span, f"「{ref.name}」在这里用 let 声明"),))

    # ---- 类型与模块查询 ----

    def _lookup_type(self, name: str, span: Span) -> TypeInfo:
        if "." in name:
            alias, rest = name.split(".", 1)
            imp = self.module.imports.get(alias)
            if imp is None:
                self.fail("E0401", f"名字「{alias}」还没有声明，不能当作模块使用", span,
                          "先用 use 路径 把这个模块导入进来，例如 use utils.text。")
            ti = imp.types.get(rest)
            if ti is None:
                self.fail("E0604", f"模块「{alias}」里没有名叫「{rest}」的类型", span,
                          f"检查 {imp.display} 里的 type 声明。")
            if not ti.pub:
                self.fail("E0602", f"类型「{rest}」在模块「{alias}」里没有公开", span,
                          f"在 {imp.display} 里把它改成 pub type {rest}。",
                          (Related(ti.decl.name_span, f"「{rest}」在这里声明，但没有 pub",
                                   imp.display, imp.source),))
            return ti
        ti = self.module.types.get(name)
        if ti is None:
            self.fail("E0304", f"未知的类型名「{name}」", span,
                      "可用的类型有 Int、Float、Bool、String，以及 List<T>、Option<T>、Result<T,E> 和自己声明的类型。")
        return ti

    def _lookup_qualified_call(self, qualifier: str, name: str,
                               span: Span) -> tuple[Sym, TypeInfo | None]:
        if self.module is None:
            self.fail("E0401", f"名字「{qualifier}」还没有声明", span,
                      "先用 use 路径 导入模块，再通过 模块名.函数名(...) 调用。")
        imp = self.module.imports.get(qualifier)
        if imp is None:
            self.fail("E0401", f"名字「{qualifier}」还没有声明，不能当作模块使用", span,
                      "先用 use 路径 把这个模块导入进来，例如 use utils.text。")
        sym = imp.functions.get(name)
        if sym is not None:
            if not sym.pub:
                self.fail("E0602", f"函数「{name}」在模块「{qualifier}」里没有公开", span,
                          f"在 {imp.display} 里把它改成 pub fn {name}。",
                          (Related(sym.span, f"「{name}」在这里声明，但没有 pub",
                                   imp.display, imp.source),))
            return sym, None
        # 导入模块里的枚举构造器
        found: list[tuple[Sym, TypeInfo]] = []
        for ti in imp.types.values():
            if not ti.pub or ti.kind != "enum":
                continue
            v = ti.variant(name)
            if v is not None:
                found.append((Sym(name, "ctor", span, ty=qualifier + "." + ti.name,
                                  params=[f[2] for f in v.fields], arity=len(v.fields),
                                  decl=v, pub=True, owner=ti, variant=v.name), ti))
        if len(found) > 1:
            self.fail("E0402", f"模块「{qualifier}」里有多个叫「{name}」的构造器", span,
                      "给其中一个分支换个名字，或明确说明要使用哪个类型。")
        if found:
            return found[0]
        self.fail("E0604", f"模块「{qualifier}」里没有名叫「{name}」的函数或构造器", span,
                  f"检查 {imp.display} 里的 pub fn 和 pub type 声明。")
        raise AssertionError("unreachable")

    # ---- 模式 ----

    def _resolve_pattern(self, pat: N.Pattern) -> None:
        if isinstance(pat, (N.WildcardPattern, N.LiteralPattern)):
            return
        if isinstance(pat, N.BindPattern):
            sym = Sym(pat.name, "let", pat.name_span, ty="", mutable=False)
            pat.sym = sym
            self._declare_param_or_local(sym, "绑定名")
            return
        if isinstance(pat, N.CtorPattern):
            for sub in pat.args:
                self._resolve_pattern(sub)
            return
        if isinstance(pat, N.ListPattern):
            for sub in pat.items:
                self._resolve_pattern(sub)
            return
        if isinstance(pat, N.RecordPattern):
            pat.type_info = self._lookup_type(pat.type_name, pat.name_span)
            seen: set[str] = set()
            for fname, fspan, sub in pat.fields:
                if fname in seen:
                    self.fail("E0402", f"记录模式里字段「{fname}」重复写了", fspan,
                              "每个字段只写一次。")
                seen.add(fname)
                self._resolve_pattern(sub)
            return
        raise AssertionError(f"未处理的模式节点：{type(pat).__name__}")

    # ---- 表达式 ----

    def _resolve_expr(self, node: Any) -> None:
        if isinstance(node, (N.IntLit, N.FloatLit, N.BoolLit)):
            return
        if isinstance(node, N.StringLit):
            for part in node.parts:
                if part[0] == "expr":
                    self._resolve_expr(part[1])
            return
        if isinstance(node, N.VarRef):
            sym = self.lookup(node.name)
            if sym is None:
                self.fail("E0401", f"名字「{node.name}」还没有声明", node.span, self._suggest(node.name))
            # 函数名、内建函数和构造器现在都可以当作值使用（函数值 / 构造器函数值）。
            if sym.kind == "ctor" and sym.arity != 0:
                pass  # 有字段构造器作为值使用时由检查阶段赋予函数类型
            node.sym = sym
            return
        if isinstance(node, (N.Unary, N.TryExpr)):
            self._resolve_expr(node.operand)
            return
        if isinstance(node, N.Binary):
            self._resolve_expr(node.left)
            self._resolve_expr(node.right)
            return
        if isinstance(node, N.RangeExpr):
            self._resolve_expr(node.start)
            self._resolve_expr(node.end)
            return
        if isinstance(node, N.ListLit):
            for item in node.items:
                self._resolve_expr(item)
            return
        if isinstance(node, N.ConstructExpr):
            for arg in node.args:
                self._resolve_expr(arg)
            return
        if isinstance(node, N.FieldAccess):
            self._resolve_expr(node.receiver)
            return
        if isinstance(node, N.IndexExpr):
            self._resolve_expr(node.receiver)
            self._resolve_expr(node.index)
            return
        if isinstance(node, N.RecordLit):
            node.type_info = self._lookup_type(node.type_name, node.name_span)
            for _, _, value in node.fields:
                self._resolve_expr(value)
            return
        if isinstance(node, N.RecordUpdate):
            self._resolve_expr(node.base)
            for _, _, value in node.fields:
                self._resolve_expr(value)
            return
        if isinstance(node, N.MatchExpr):
            self._resolve_expr(node.scrutinee)
            for arm in node.arms:
                self.scopes.append({})
                try:
                    self._resolve_pattern(arm.pattern)
                    if arm.guard is not None:
                        self._resolve_expr(arm.guard)
                    self._resolve_expr(arm.body)
                finally:
                    self.scopes.pop()
            return
        if isinstance(node, N.LetDestructure):
            self._resolve_expr(node.value)
            self._resolve_pattern(node.pattern)
            return
        if isinstance(node, N.Call):
            if node.qualifier is not None:
                sym, ti = self._lookup_qualified_call(node.qualifier, node.name, node.name_span)
                node.sym = sym
                node.type_info = ti
            else:
                sym = self.lookup(node.name)
                if sym is None:
                    self.fail("E0401", f"找不到名叫「{node.name}」的函数", node.name_span,
                              self._suggest_fn(node.name))
                # 变量/参数也可能是函数类型的值，这里先允许，由类型检查判断。
                node.sym = sym
                node.type_info = sym.owner
            for arg in node.args:
                self._resolve_expr(arg)
            return
        if isinstance(node, N.CallExpr):
            self._resolve_expr(node.callee)
            for arg in node.args:
                self._resolve_expr(arg)
            return
        if isinstance(node, N.LambdaExpr):
            self.scopes.append({})
            try:
                for p in node.params:
                    sym = Sym(p.name, "param", p.name_span, ty=p.type_name, mutable=False)
                    p.sym = sym
                    self._declare_param_or_local(sym, "参数")
                self._resolve_block(node.body, new_scope=True)
            finally:
                self.scopes.pop()
            return
        if isinstance(node, N.MethodCall):
            if (isinstance(node.receiver, N.VarRef)
                    and self.module is not None
                    and node.receiver.name in self.module.imports):
                sym, ti = self._lookup_qualified_call(node.receiver.name, node.name,
                                                      node.name_span)
                node.sym = sym
                node.type_info = ti
                for arg in node.args:
                    self._resolve_expr(arg)
                return
            self._resolve_expr(node.receiver)
            for arg in node.args:
                self._resolve_expr(arg)
            return
        if isinstance(node, N.Block):
            self._resolve_block(node, new_scope=True)
            return
        if isinstance(node, N.IfExpr):
            self._resolve_expr(node.cond)
            self._resolve_block(node.then_block, new_scope=True)
            if isinstance(node.else_branch, N.Block):
                self._resolve_block(node.else_branch, new_scope=True)
            elif isinstance(node.else_branch, N.IfExpr):
                self._resolve_expr(node.else_branch)
            return
        raise AssertionError(f"未处理的表达式节点：{type(node).__name__}")


def new_resolver(module: Any = None) -> _Resolver:
    """创建一个可跨多次输入复用的解析器（REPL 会话用）。"""
    return _Resolver(module)


def resolve(program: N.Program, module: Any = None) -> N.Program:
    """为语法树中的每个名字绑定声明（就地修改并返回 program）。"""
    if module is None:
        from pathlib import Path
        from .modules import Module, tag_nodes
        module = Module("<stdin>", "<stdin>", Path("<stdin>"), "", program)
        tag_nodes(program, module)
    _Resolver(module).resolve_program(program, module)
    return program
