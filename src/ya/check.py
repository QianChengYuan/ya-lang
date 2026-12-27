"""阶段 4：类型检查（checker）。

输入：名称解析后的语法树（每个名字已绑定 Sym）
输出：同一棵语法树，每个表达式节点带上 node.ty（canonical 类型字符串），
      每个变量声明把最终确定的类型写回 VarDecl.sym.ty。

v0.2 规则（见 docs/SPEC.md 与 docs/SCOPE_v0.2.md）：
- 类型用 canonical 字符串表示：Int / Float / Bool / String / Void / Never、
  List<T>、Option<T>、Result<T,E>、用户类型 Shape 或 text.Shape；
- 双向类型检查：None / Ok / Err / 空列表等由期望类型补全，补不出报 E0309；
- match 穷尽性 E0501、重复或不可达分支 E0502、非枚举 E0503、模式类型不符 E0312；
- 列表元素类型一致 E0310、字段不存在 E0311、列表下标运行时越界 E0705；
- 区间 a..=b / a..b 只能直接写在 for 里（E0307）。
"""

from __future__ import annotations

from typing import Any, Optional

from . import nodes as N
from .diagnostics import CompileError, Diagnostic, Related, Span
from .modules import Session, TypeInfo, builtin_impl_type
from .types import (
    BUILTIN_GENERICS, BUILTIN_SCALARS, GENERIC_ALIASES, GENERIC_ARITY,
    human, instantiate, is_fn_type, is_list, list_elem, make_fn_type,
    make_generic, parse_fn_type, split_generic, substitute,
)

CN = {
    "Int": "整数 Int",
    "Float": "小数 Float",
    "Bool": "布尔 Bool",
    "String": "文本 String",
    "Void": "无返回值",
    "Never": "不会返回",
}

# 内建方法：类型 → {方法名: (参数类型列表, 返回类型)}
METHODS: dict[str, dict[str, tuple[list[str], str]]] = {
    "Int": {"to_float": ([], "Float"), "to_string": ([], "String")},
    "Float": {"to_int": ([], "Int"), "to_string": ([], "String")},
    "String": {
        "len": ([], "Int"),
        "to_int": ([], "Int"),
        "to_float": ([], "Float"),
        "try_to_int": ([], "Option<Int>"),
        "try_to_float": ([], "Option<Float>"),
        "try_at": (["Int"], "Option<String>"),
        "to_string": ([], "String"),
        "at": (["Int"], "String"),
        "slice": (["Int", "Int"], "String"),
        "find": (["String"], "Option<Int>"),
        "contains": (["String"], "Bool"),
        "starts_with": (["String"], "Bool"),
        "ends_with": (["String"], "Bool"),
        "replace": (["String", "String"], "String"),
        "split": (["String"], "List<String>"),
        "trim": ([], "String"),
    },
    "Bool": {"to_string": ([], "String")},
}

# 列表方法签名：(参数类型列表, 返回类型)，元素类型在 _check_method 中代入
LIST_METHODS: dict[str, tuple[list[str], str]] = {
    "len": ([], "Int"),
    "get": (["Int"], "$ELEM"),
    "push": (["$ELEM"], "Void"),
    "set": (["Int", "$ELEM"], "Void"),
    "remove_at": (["Int"], "$ELEM"),
    "contains": (["$ELEM"], "Bool"),
    "try_get": (["Int"], "Option<$ELEM>"),
}

# 通用集合方法：$K/$V/$T 在检查时替换为泛型实参
MAP_METHODS: dict[str, tuple[list[str], str]] = {
    "len": ([], "Int"),
    "is_empty": ([], "Bool"),
    "get": (["$K"], "Option<$V>"),
    "contains_key": (["$K"], "Bool"),
    "insert": (["$K", "$V"], "Option<$V>"),
    "remove": (["$K"], "Option<$V>"),
    "keys": ([], "List<$K>"),
    "values": ([], "List<$V>"),
    "clear": ([], "Void"),
}

SET_METHODS: dict[str, tuple[list[str], str]] = {
    "len": ([], "Int"),
    "is_empty": ([], "Bool"),
    "contains": (["$T"], "Bool"),
    "insert": (["$T"], "Bool"),
    "remove": (["$T"], "Bool"),
    "clear": ([], "Void"),
}

OPTION_METHODS: dict[str, tuple[list[str], str]] = {
    "is_some": ([], "Bool"),
    "is_none": ([], "Bool"),
    "unwrap_or": (["$T"], "$T"),
    "ok_or": (["$E"], "Result<$T,$E>"),
}

RESULT_METHODS: dict[str, tuple[list[str], str]] = {
    "is_ok": ([], "Bool"),
    "is_err": ([], "Bool"),
    "unwrap_or": (["$T"], "$T"),
    "ok": ([], "Option<$T>"),
    "err": ([], "Option<$E>"),
}

HASHABLE_SCALARS = frozenset({"Int", "Float", "Bool", "String"})
COLLECTION_CTORS = frozenset({"HashMap", "HashSet", "Map", "Set"})

_ARITH = {"+", "-", "*", "/", "%"}
_POW = {"**"}
_BIT = {"&", "|", "^"}
_SHIFT = {"<<", ">>"}
_ORDER = {"<", "<=", ">", ">="}
_EQ = {"==", "!="}


def _canonical_type(module: Any, text: str, span: Span, fail,
                    type_vars: Optional[dict[str, str]] = None) -> str:
    """把源码里写的类型名解析为 canonical 字符串（含泛型参数与跨模块限定）。"""
    text = text.strip()
    if type_vars and text in type_vars:
        return type_vars[text]
    ft = parse_fn_type(text)
    if ft is not None:
        params, ret = ft
        return make_fn_type(
            [_canonical_type(module, p, span, fail, type_vars) for p in params],
            _canonical_type(module, ret, span, fail, type_vars),
        )
    base, args = split_generic(text)
    if base in BUILTIN_SCALARS:
        if args:
            fail("E0302", f"类型 {base} 不带泛型参数", span,
                 f"直接写 {base}，不要加 <...>。")
        return base
    if base in BUILTIN_GENERICS:
        arity = GENERIC_ARITY[base]
        if len(args) != arity:
            fail("E0302", f"类型 {base} 需要 {arity} 个泛型参数，这里写了 {len(args)} 个", span,
                 f"写成 {base}<{', '.join(['T'] * arity)}> 的形式。")
        base = GENERIC_ALIASES.get(base, base)
        return make_generic(base, [_canonical_type(module, a, span, fail, type_vars) for a in args])
    ti = Session.lookup_type(module, base) if module is not None else None
    if ti is None:
        fail("E0304", f"未知的类型名「{base}」", span,
             "可用的类型：Int、Float、Bool、String，List<T>、Option<T>、Result<T,E>，"
             "以及本文件声明或 use 导入的类型。")
    expected_arity = len(ti.type_params)
    if len(args) != expected_arity:
        if expected_arity == 0:
            fail("E0302", f"类型 {base} 是自己声明的类型，不带泛型参数", span,
                 f"直接写 {base}，不要加 <...>。")
        fail("E0302", f"类型 {base} 需要 {expected_arity} 个类型参数，这里写了 {len(args)} 个", span,
             f"写成 {base}<{', '.join(ti.type_params)}> 的形式。")
    canonical_args = [_canonical_type(module, a, span, fail, type_vars) for a in args]
    return make_generic(Session.qualify(module, ti), canonical_args)


class _Checker:
    def __init__(self, module: Any = None) -> None:
        self.module = module
        self.ret: str = "Void"          # 当前函数的返回类型
        self.fn_name: str = ""
        self.fn_decl: Any = None
        self.in_function: bool = False
        self.errors: list[Diagnostic] = []
        self.loop_depth = 0
        self.type_vars: dict[str, str] = {}
        self.constraints: dict[str, list[str]] = {}
        self._hole_counter = 0

    # ---- 工具 ----

    def fail(self, code: str, message: str, span: Span, hint: str = "",
             related: tuple[Related, ...] = ()) -> None:
        raise CompileError([Diagnostic(code, message, span, hint, related)])

    def decl_type(self, text: str, span: Span) -> str:
        return _canonical_type(self.module, text, span, self.fail, self.type_vars)

    def owner_type(self, ti: TypeInfo, text: str, span: Span) -> str:
        """解析声明在 ti 所属模块里的类型文本。"""
        return _canonical_type(ti.module, text, span, self.fail,
                               {tp: tp for tp in ti.type_params})

    def record_fields(self, ti: TypeInfo) -> dict[str, str]:
        return {f[0]: self.adapt(self.owner_type(ti, f[2], f[3]), ti.module)
                for f in ti.fields}

    def enum_variants(self, ty: str, span: Span) -> Optional[dict[str, list[str]]]:
        """返回枚举的 {构造器名: [字段类型]}；非枚举返回 None。"""
        if is_fn_type(ty):
            return None
        base, args = split_generic(ty)
        if base == "Option" and len(args) == 1:
            return {"Some": [args[0]], "None": []}
        if base == "Result" and len(args) == 2:
            return {"Ok": [args[0]], "Err": [args[1]]}
        ti = Session.lookup_type(self.module, base) if self.module is not None else None
        if ti is not None and ti.kind == "enum":
            mapping = dict(zip(ti.type_params, args)) if ti.type_params else {}
            return {
                v.name: [substitute(self.adapt(self.owner_type(ti, f[2], f[3]), ti.module), mapping)
                         for f in v.fields]
                for v in ti.variants
            }
        return None

    def _type_key(self, ty: str) -> Any:
        """跨模块比较类型用的身份键：同一 TypeInfo 在不同模块里的名字不同但身份相同。"""
        ft = parse_fn_type(ty)
        if ft is not None:
            params, ret = ft
            return ("fn", tuple(self._type_key(p) for p in params), self._type_key(ret))
        base, args = split_generic(ty)
        ti = Session.lookup_type(self.module, base) if self.module is not None else None
        if ti is not None:
            base = (str(ti.module.path.resolve()), ti.name)
        return (base, tuple(self._type_key(a) for a in args))

    def same_type(self, a: str, b: str) -> bool:
        if a == "Error" or b == "Error":
            return True
        return self._type_key(a) == self._type_key(b)

    def adapt(self, ty: str, origin: Any) -> str:
        """把定义在 origin 模块里的类型名转成当前模块视角的 canonical 名。"""
        if origin is None or origin is self.module:
            return ty
        ft = parse_fn_type(ty)
        if ft is not None:
            params, ret = ft
            return make_fn_type([self.adapt(p, origin) for p in params],
                                self.adapt(ret, origin))
        base, args = split_generic(ty)
        ti = Session.lookup_type(origin, base)
        if ti is not None:
            base = Session.qualify(self.module, ti)
        if args:
            return make_generic(base, [self.adapt(a, origin) for a in args])
        return base

    def type_of(self, node: Any, expected: Optional[str] = None, need_value: bool = True) -> str:
        """检查一个表达式节点并返回它的类型。

        need_value=True 表示这个位置需要一个值（例如赋值的右边、运算的操作数）；
        只有语句位置（块里最后一句且不需要值）才传 False，此时 if 可以省略 else。
        """
        t = self._check_expr(node, expected, need_value)
        node.ty = t
        return t

    # ---- 顶层 ----

    def check_program(self, program: N.Program) -> None:
        for item in program.items:
            if isinstance(item, N.TypeDecl) and not getattr(item, "has_error", False):
                try:
                    self._check_type_decl(item)
                except CompileError as err:
                    self.errors.extend(err.diagnostics)
                    item.has_error = True
            elif isinstance(item, N.TraitDecl) and not getattr(item, "has_error", False):
                try:
                    self._check_trait(item)
                except CompileError as err:
                    self.errors.extend(err.diagnostics)
                    item.has_error = True
        for item in program.items:
            if isinstance(item, N.FnDecl) and not getattr(item, "has_error", False):
                try:
                    self._check_fn(item)
                except CompileError as err:
                    self.errors.extend(err.diagnostics)
                    item.has_error = True
        for item in program.items:
            if isinstance(item, N.ImplDecl) and not getattr(item, "has_error", False):
                try:
                    self._check_impl(item)
                except CompileError as err:
                    self.errors.extend(err.diagnostics)
                    item.has_error = True
        if self.errors:
            raise CompileError(self.errors)

    def check_item(self, item: Any) -> str:
        """REPL 增量检查：检查单个顶层条目，返回它的类型（语句为 Void）。"""
        if isinstance(item, N.TypeDecl):
            self._check_type_decl(item)
            return "Void"
        if isinstance(item, N.TraitDecl):
            self._check_trait(item)
            return "Void"
        if isinstance(item, N.ImplDecl):
            self._check_impl(item)
            return "Void"
        if isinstance(item, N.FnDecl):
            self._check_fn(item)
            return "Void"
        if isinstance(item, N.UseDecl):
            return "Void"
        self.ret = "Void"
        self.fn_name = ""
        self.fn_decl = None
        self.in_function = False
        return self._check_stmt(item, is_last=True, value=False)

    def _check_type_decl(self, td: N.TypeDecl) -> None:
        saved_vars = self.type_vars
        try:
            self.type_vars = dict(saved_vars)
            for tp in td.type_params:
                self.type_vars[tp] = tp
            for f in td.fields:
                self.decl_type(f[2], f[3])
            for v in td.variants:
                for f in v.fields:
                    self.decl_type(f[2], f[3])
        finally:
            self.type_vars = saved_vars

    def _check_trait(self, td: N.TraitDecl) -> None:
        for m in td.methods:
            sym = m.sym
            params: list[str] = []
            for p in m.params:
                if p.is_self:
                    canonical = td.name
                else:
                    canonical = self.decl_type(p.type_name, p.type_span)
                    p.type_name = canonical
                p.type_name = canonical
                p.sym.ty = canonical
                params.append(canonical)
            m.param_types = params
            if m.ret is not None:
                m.ret = self.decl_type(m.ret, m.ret_span)
            sym.params = params
            sym.ty = m.ret or "Void"

    def _check_impl(self, im: N.ImplDecl) -> None:
        ti: TypeInfo = im.sym.owner
        saved_vars = self.type_vars
        saved_constraints = self.constraints
        try:
            self.type_vars = dict(saved_vars)
            for tp in im.type_params:
                self.type_vars[tp] = tp
            type_name = im.type_name
            args = split_generic(type_name)[1]
            self_ty = make_generic(Session.qualify(self.module, ti),
                                   [self.decl_type(a, im.type_span) for a in args])
            trait_ti: TypeInfo | None = None
            if im.trait_name is not None:
                tb, _ = split_generic(im.trait_name)
                trait_ti = Session.lookup_type(self.module, tb)
            for fn in im.methods:
                if getattr(fn, "has_error", False):
                    continue
                self._check_fn(fn, owner=ti, self_ty=self_ty)
                if trait_ti is not None:
                    tm = trait_ti.methods.get(fn.name)
                    if tm is not None:
                        # 与接口签名比对（第一个参数是 self，跳过）
                        impl_params = fn.param_types[1:]
                        trait_params = [self.adapt(p, trait_ti.module)
                                        for p in tm.params[1:]]
                        impl_ret = fn.sym.ty
                        trait_ret = self.adapt(tm.ty, trait_ti.module)
                        if (len(impl_params) != len(trait_params)
                                or any(not self.same_type(a, b)
                                       for a, b in zip(impl_params, trait_params))
                                or not self.same_type(impl_ret, trait_ret)):
                            self.fail(
                                "E0301",
                                f"方法 {fn.name} 的签名与接口 {trait_ti.name} 的声明不一致",
                                fn.name_span,
                                f"接口里的签名是：{trait_ti.name}.{tm.name}(" +
                                ", ".join(trait_params) + ") -> " + trait_ret + "。",
                            )
        finally:
            self.type_vars = saved_vars
            self.constraints = saved_constraints

    def _check_fn(self, fn: N.FnDecl, owner: Optional[TypeInfo] = None,
                  self_ty: Optional[str] = None, local: bool = False) -> None:
        saved = (self.ret, self.fn_name, self.fn_decl, self.in_function,
                 self.type_vars, self.constraints)
        try:
            self.type_vars = dict(self.type_vars)
            self.constraints = {k: list(v) for k, v in self.constraints.items()}
            sym = fn.sym
            for tp in (sym.type_params if sym is not None else fn.type_params):
                self.type_vars[tp] = tp
            # where 约束
            for tp, trait_name in fn.constraints:
                if tp not in self.type_vars:
                    self.fail("E0304", f"where 约束里的「{tp}」不是类型参数", fn.name_span,
                              "where 里只能约束函数或 impl 声明的类型参数，例如 where T: Show。")
                trait_ti = Session.lookup_type(self.module, trait_name)
                if trait_ti is None or trait_ti.kind != "trait":
                    self.fail("E0304", f"「{trait_name}」不是接口，不能作为 where 约束", fn.name_span,
                              "先用 trait 接口名 { ... } 声明接口。")
                self.constraints.setdefault(tp, []).append(trait_name)

            self.fn_name = fn.name
            self.fn_decl = fn
            self.in_function = True
            params: list[str] = []
            for p in fn.params:
                if p.is_self:
                    canonical = self_ty or (owner.name if owner is not None else "Self")
                else:
                    canonical = self.decl_type(p.type_name, p.type_span)
                    p.type_name = canonical
                p.sym.ty = canonical
                params.append(canonical)
            fn.param_types = params
            if sym is not None:
                sym.params = params
                sym.ty = fn.ret or "Void"
            if fn.ret is not None:
                fn.ret = self.decl_type(fn.ret, fn.ret_span)
                if sym is not None:
                    sym.ty = fn.ret
            self.ret = fn.ret or "Void"

            body_ty = self._check_block(fn.body, value=fn.ret is not None, expected=fn.ret)
            if getattr(fn.body, "has_error", False) or body_ty == "Error":
                return

            if fn.ret is None:
                if body_ty not in ("Void", "Never"):
                    last = fn.body.items[-1] if fn.body.items else fn
                    self.fail(
                        "E0306",
                        f"函数 {fn.name} 没有声明返回类型，函数体却算出了一个{human(body_ty)}值",
                        last.span,
                        f"如果确实要返回这个值，把函数头写成 fn {fn.name}(...) -> {body_ty}；"
                        "如果只是想把它显示出来，改成 print(...)。",
                    )
                return

            if body_ty == "Never":
                return
            if body_ty == "Void":
                last = fn.body.items[-1] if fn.body.items else fn.body
                span = last.span if fn.body.items else fn.name_span
                related = (Related(fn.ret_span, f"这里声明了返回类型 {fn.ret}"),) if fn.ret_span else ()
                self.fail(
                    "E0305",
                    f"函数 {fn.name} 声明了返回 {human(fn.ret)}，但函数体没有算出这个值",
                    span,
                    f"把函数体的最后一句写成能算出 {fn.ret} 的表达式，或者用 return 提前返回一个值。",
                    related,
                )
            if not self.same_type(body_ty, fn.ret):
                last = fn.body.items[-1] if fn.body.items else fn
                related = (Related(fn.ret_span, f"函数声明返回 {fn.ret}"),) if fn.ret_span else ()
                self.fail(
                    "E0301",
                    f"函数 {fn.name} 声明返回 {human(fn.ret)}，函数体算出的却是 {human(body_ty)}",
                    last.span,
                    f"把函数体的结果改成 {fn.ret}；如果是想改变返回类型，就改函数头的 -> {fn.ret}。",
                    related,
                )
        finally:
            (self.ret, self.fn_name, self.fn_decl, self.in_function,
             self.type_vars, self.constraints) = saved

    # ---- 语句 / 块 ----

    def _check_block(self, block: N.Block, value: bool = False,
                     expected: Optional[str] = None) -> str:
        """检查代码块并收集互相独立的语句错误；有错误的块返回 Error 占位类型。"""
        last_ty = "Void"
        items = block.items
        for i, stmt in enumerate(items):
            is_last = i == len(items) - 1
            if getattr(stmt, "has_error", False):
                block.has_error = True
                continue
            try:
                last_ty = self._check_stmt(stmt, is_last=is_last, value=value,
                                           expected=expected if is_last else None)
            except CompileError as err:
                self.errors.extend(err.diagnostics)
                stmt.has_error = True
                block.has_error = True
                if isinstance(stmt, N.VarDecl) and stmt.sym is not None:
                    stmt.sym.ty = "Error"
                last_ty = "Error"
        return "Error" if getattr(block, "has_error", False) else last_ty

    def _check_stmt(self, node: Any, is_last: bool, value: bool,
                    expected: Optional[str] = None) -> str:
        if isinstance(node, N.FnDecl):
            # 局部函数：声明不是值，检查完函数体后语句类型为 Void。
            self._check_fn(node, local=True)
            return "Void"
        if isinstance(node, N.VarDecl):
            self._check_var_decl(node)
            return "Void"
        if isinstance(node, N.LetDestructure):
            self._check_let_destructure(node)
            return "Void"
        if isinstance(node, N.Assign):
            self._check_assign(node)
            return "Void"
        if isinstance(node, N.ReturnStmt):
            self._check_return(node)
            return "Never"
        if isinstance(node, (N.BreakStmt, N.ContinueStmt)):
            if self.loop_depth <= 0:
                what = "break" if isinstance(node, N.BreakStmt) else "continue"
                self.fail("E0207", f"{what} 只能写在循环里", node.span,
                          f"把 {what} 移进循环体；返回函数请用 return。")
            return "Never"
        if isinstance(node, N.WhileStmt):
            self._check_cond(node.cond, "while")
            self.loop_depth += 1
            try:
                self._check_block(node.body, value=False)
            finally:
                self.loop_depth -= 1
            return "Void"
        if isinstance(node, N.ForRangeStmt):
            self._check_for(node)
            return "Void"
        if isinstance(node, N.ExprStmt):
            return self.type_of(node.expr, expected=expected, need_value=(is_last and value))
        if isinstance(node, N.Block):
            return self._check_block(node, value=value, expected=expected)
        raise AssertionError(f"未处理的语句节点：{type(node).__name__}")

    def _check_var_decl(self, node: N.VarDecl) -> None:
        sym = node.sym
        annotation = (self.decl_type(node.annotation, node.annotation_span)
                      if node.annotation is not None else None)
        vt = self.type_of(node.value, expected=annotation)
        if vt == "Void":
            self.fail("E0301", f"等号右边没有产生值，不能用它来给 {node.name} 初始化", node.value.span,
                      "print(...) 这类调用只有输出、没有结果；把声明和输出分开写。")
        if vt == "Never":
            self.fail("E0301", f"等号右边的表达式不会算出值，不能用来给 {node.name} 初始化",
                      node.value.span, "换一个能算出结果的表达式。")
        if annotation is not None:
            vt = instantiate(vt, annotation)
            if not self.same_type(vt, annotation):
                self.fail(
                    "E0301",
                    f"{node.name} 标注为 {human(annotation)}，但等号右边是 {human(vt)}",
                    node.value.span,
                    f"把右边的值改成 {annotation}，或把标注改成 : {vt}，"
                    "也可以显式转换（例如 .to_float()）。",
                    (Related(node.annotation_span, f"这里写的是 {annotation}"),),
                )
            final = annotation
        else:
            final = vt
        sym.ty = final
        node.ty = "Void"

    def _check_assign(self, node: N.Assign) -> None:
        target = node.target
        if isinstance(target, N.IndexExpr):
            self._check_index_assign(node)
            return
        sym = target.sym
        if sym is None or sym.ty is None:
            self.type_of(node.value)
            return
        if node.op == "=":
            vt = self.type_of(node.value, expected=sym.ty)
            if vt not in ("Error", "Never") and not self.same_type(vt, sym.ty):
                self.fail(
                    "E0301",
                    f"{target.name} 是 {human(sym.ty)}，不能把 {human(vt)} 赋给它",
                    node.value.span,
                    f"把右边的值改成 {sym.ty}；芽语言不做隐式转换。",
                    (Related(sym.span, f"{target.name} 的类型是 {sym.ty}"),),
                )
        else:
            # 复合赋值 x += e 等价于 x = x + e，复用算术/位运算检查给出同样的中文诊断
            if target.ty is None:
                target.ty = sym.ty  # 供 JS 后端按元素类型选择 Int / Float / String 运算
            rt = self.type_of(node.value)
            base_op = node.op[:-1]
            fake = N.Binary(node.span, base_op, target, node.value)
            if base_op in _BIT or base_op in _SHIFT:
                self._check_bitwise(fake, base_op, sym.ty, rt)
            else:
                self._check_arith(fake, base_op, sym.ty, rt)
        node.ty = "Void"

    def _check_index_assign(self, node: N.Assign) -> None:
        target = node.target
        rty = self.type_of(target.receiver)
        ity = self.type_of(target.index)
        if ity != "Error" and ity != "Int":
            self.fail("E0301", f"下标必须是 Int，这里却是 {human(ity)}", target.index.span,
                      "列表下标从 0 开始，用整数表示，例如 xs[0]。")
        if rty == "Error" or ity == "Error":
            self.type_of(node.value)
            node.ty = "Void"
            return
        base, args = split_generic(rty)
        if base != "List" or not args:
            self.fail(
                "E0301",
                f"不能用下标给 {human(rty)} 赋值",
                node.span,
                "只有列表元素可以写成 xs[i] = 值或 xs[i] += 值；文本不可修改，映射请用 map.insert(key, value)。",
            )
        elem = args[0]
        if target.ty is None:
            target.ty = elem  # 供 JS 后端按元素类型选择 Int / Float / String 运算
        if node.op == "=":
            vt = self.type_of(node.value, expected=elem)
            if vt not in ("Error", "Never") and not self.same_type(vt, elem):
                self.fail(
                    "E0301",
                    f"列表元素是 {human(elem)}，不能把 {human(vt)} 赋给它",
                    node.value.span, f"把右边的值改成 {elem}；芽语言不做隐式转换。",
                )
        else:
            rt = self.type_of(node.value)
            base_op = node.op[:-1]
            fake = N.Binary(node.span, base_op, target, node.value)
            if base_op in _BIT or base_op in _SHIFT:
                self._check_bitwise(fake, base_op, elem, rt)
            else:
                self._check_arith(fake, base_op, elem, rt)
        node.ty = "Void"

    def _check_index(self, node: N.IndexExpr) -> str:
        recv = self.type_of(node.receiver)
        idx = self.type_of(node.index)
        if idx != "Error" and idx != "Int":
            self.fail("E0301", f"下标必须是 Int，这里却是 {human(idx)}", node.index.span,
                      "列表和文本的下标从 0 开始，用整数表示，例如 xs[0]。")
        if recv == "Error" or idx == "Error":
            return "Error"
        base, args = split_generic(recv)
        if base == "List" and args:
            return args[0]
        if recv == "String":
            return "String"
        self.fail(
            "E0301",
            f"只有列表和文本可以用下标取值，这里却是 {human(recv)}",
            node.span,
            "列表写 xs[i]，文本写 s[i]（得到单个字符组成的 String）；映射请用 map.get(key) 或 map.contains_key(key)。",
        )
        raise AssertionError("unreachable")

    def _check_return(self, node: N.ReturnStmt) -> None:
        if not self.in_function:
            self.fail(
                "E0206", "return 只能写在函数里", node.span,
                "REPL 里直接写要算的表达式；要在函数里提前返回，先用 fn 定义函数，再在函数体里写 return。",
            )
        if node.value is None:
            if self.ret != "Void":
                self.fail(
                    "E0301",
                    f"函数 {self.fn_name} 声明了返回 {human(self.ret)}，return 后面要跟一个 {self.ret} 值",
                    node.span,
                    f"写成 return 值 的形式；如果这个函数确实不需要返回值，就去掉 -> {self.ret}。",
                )
            return
        vt = self.type_of(node.value, expected=self.ret)
        if self.ret == "Void":
            self.fail(
                "E0306",
                f"函数 {self.fn_name} 没有声明返回类型，return 后面不能带值",
                node.value.span,
                f"把函数头改成 fn {self.fn_name}(...) -> {vt}，让它声明要返回的值。",
            )
        if vt == "Void":
            self.fail("E0301", "return 后面的表达式没有产生值", node.value.span,
                      f"这里需要一个 {self.ret} 值。")
        if vt == "Never":
            return
        vt = instantiate(vt, self.ret)
        if not self.same_type(vt, self.ret):
            related = (Related(self.fn_decl.ret_span, f"函数声明返回 {self.ret}"),) if self.fn_decl.ret_span else ()
            self.fail(
                "E0301",
                f"函数 {self.fn_name} 声明返回 {human(self.ret)}，这里 return 的是 {human(vt)}",
                node.value.span,
                f"把返回值改成 {self.ret}，或修改函数声明的返回类型。",
                related,
            )

    def _check_cond(self, node: Any, what: str) -> None:
        t = self.type_of(node)
        if t == "Error":
            return
        if t != "Bool":
            self.fail(
                "E0303",
                f"{what} 的条件必须是 Bool，这里却是 {human(t)}",
                node.span,
                "用一个比较式当条件，例如 n > 0 或 flag == true。",
            )

    def _check_for(self, node: N.ForRangeStmt) -> None:
        iterable = node.iterable
        sym = node.var.sym
        if isinstance(iterable, N.RangeExpr):
            for side, label in ((iterable.start, "起点"), (iterable.end, "终点")):
                t = self.type_of(side)
                if t != "Int":
                    self.fail("E0301", f"区间的{label}必须是 Int，这里却是 {human(t)}", side.span,
                              "for 的区间只能数整数，例如 for i in 1..=10 或 for i in 0..n。")
            sym.ty = "Int"
        else:
            t = self.type_of(iterable)
            if t == "Error":
                sym.ty = "Error"
                return
            if is_list(t):
                sym.ty = list_elem(t)
            elif t == "String":
                # 逐字符遍历：每次得到一个单字符组成的 String
                sym.ty = "String"
            elif split_generic(t)[0] == "HashMap" and len(split_generic(t)[1]) == 2:
                # 遍历映射得到键（按插入顺序），需要值时再 map.get(key)
                sym.ty = split_generic(t)[1][0]
            elif split_generic(t)[0] == "HashSet" and len(split_generic(t)[1]) == 1:
                sym.ty = split_generic(t)[1][0]
            else:
                self.fail(
                    "E0301", f"for 可以遍历区间、列表、文本、HashMap（按键）或 HashSet（按元素），这里却是 {human(t)}",
                    iterable.span,
                    "写成 for i in 1..=10 { ... }、for x in 列表 { ... }、for ch in 文本 { ... } 或 for k in 映射 { ... }。",
                )
        self.loop_depth += 1
        try:
            self._check_block(node.body, value=False)
        finally:
            self.loop_depth -= 1
        node.ty = "Void"

    # ---- 表达式 ----

    def _check_expr(self, node: N.Node, expected: Optional[str], need_value: bool) -> str:
        if isinstance(node, N.IntLit):
            return "Int"
        if isinstance(node, N.FloatLit):
            return "Float"
        if isinstance(node, N.BoolLit):
            return "Bool"
        if isinstance(node, N.StringLit):
            for part in node.parts:
                if part[0] == "expr":
                    t = self.type_of(part[1])
                    if t == "Void":
                        self.fail("E0301", "字符串插值里的 {…} 没有算出值，没法放进来",
                                  part[2], "插值里要写一个能算出结果的表达式，例如 {n} 或 {a + b}。")
            return "String"
        if isinstance(node, N.VarRef):
            return self._check_var_ref(node, expected)
        if isinstance(node, N.Unary):
            return self._check_unary(node)
        if isinstance(node, N.TryExpr):
            return self._check_try(node)
        if isinstance(node, N.Binary):
            return self._check_binary(node)
        if isinstance(node, N.RangeExpr):
            self.fail("E0307", "区间 a..b / a..=b 只能直接写在 for 循环里", node.span,
                      "写成 for i in 1..=10 { ... } 的形式；区间不能存进变量或当普通值用。")
        if isinstance(node, N.Call):
            return self._check_call(node, expected)
        if isinstance(node, N.CallExpr):
            return self._check_call_expr(node)
        if isinstance(node, N.LambdaExpr):
            return self._check_lambda(node, expected)
        if isinstance(node, N.MethodCall):
            return self._check_method(node, expected)
        if isinstance(node, N.Block):
            return self._check_block(node, value=True, expected=expected)
        if isinstance(node, N.IfExpr):
            return self._check_if(node, need_value, expected)
        if isinstance(node, N.ListLit):
            return self._check_list(node, expected)
        if isinstance(node, N.ConstructExpr):
            return self._check_construct(node, expected)
        if isinstance(node, N.MatchExpr):
            return self._check_match(node, expected, need_value)
        if isinstance(node, N.RecordLit):
            return self._check_record_lit(node)
        if isinstance(node, N.RecordUpdate):
            return self._check_record_update(node)
        if isinstance(node, N.FieldAccess):
            return self._check_field_access(node)
        if isinstance(node, N.IndexExpr):
            return self._check_index(node)
        raise AssertionError(f"未处理的表达式节点：{type(node).__name__}")

    def _check_try(self, node: N.TryExpr) -> str:
        rb, ra = split_generic(self.ret) if self.in_function and self.ret else ("", [])
        if rb not in ("Result", "Option"):
            self.fail(
                "E0301",
                "后缀 ? 只能写在返回 Result<T, E> 或 Option<T> 的函数里",
                node.span,
                "把当前函数返回类型改成 Result<T, E>（Result 的 T 与成功值一致）或 Option<T>，或者改用 match 处理这个值。",
            )
        ot = self.type_of(node.operand, expected=self.ret)
        if ot == "Error":
            return "Error"
        ob, oa = split_generic(ot)
        if ob != rb:
            self.fail(
                "E0301",
                f"函数的返回类型是 {human(self.ret)}，但 ? 后面是 {human(ot)}，两者不匹配",
                node.operand.span,
                f"? 会把 Err/None 原样提前返回；请让 ? 前后的 Result/Option 外层类型一致，或改成 match。",
            )
        if ob == "Result" and len(oa) == 2 and len(ra) == 2:
            if not self.same_type(oa[1], ra[1]):
                self.fail(
                    "E0301",
                    f"? 失败分支的错误类型是 {human(oa[1])}，函数返回的 Err 类型却是 {human(ra[1])}",
                    node.operand.span,
                    f"把两个 Result 的第二个类型参数统一成 {ra[1]}（例如都用 String），或用 match 转换错误类型。",
                )
            return oa[0]
        if ob == "Option" and len(oa) == 1:
            return oa[0]
        self.fail("E0301", f"? 只支持 Option<T> 和 Result<T, E>，这里却是 {human(ot)}",
                  node.operand.span, "先确认 ? 前面的表达式返回 Option 或 Result。")
        return "Error"

    def _check_unary(self, node: N.Unary) -> str:
        t = self.type_of(node.operand)
        if t == "Error":
            return "Error"
        if node.op == "-":
            if t in ("Int", "Float"):
                return t
            self.fail("E0301", f"负号 - 只能作用在 Int 或 Float 上，不能用在 {human(t)} 上", node.span,
                      "把 - 用在数字前面；文本取反没有意义。")
        if node.op == "not":
            if t == "Bool":
                return "Bool"
            self.fail("E0301", f"not 只能作用在 Bool 上，不能用在 {human(t)} 上", node.span,
                      "not 只能写成 not flag 或 not (a > b) 这样的形式。")
        raise AssertionError(node.op)

    def _check_binary(self, node: N.Binary) -> str:
        op = node.op
        lt = self.type_of(node.left)
        rt = self.type_of(node.right)
        if lt == "Error" or rt == "Error":
            return "Error"

        if op in ("and", "or"):
            for side, t in ((node.left, lt), (node.right, rt)):
                if t != "Bool":
                    self.fail("E0301", f"{op} 的两边都必须是 Bool，这里出现了 {human(t)}", side.span,
                              f"{op} 用来连接两个布尔条件，例如 a > 0 {op} b > 0。")
            return "Bool"

        if op in _ARITH or op in _POW:
            return self._check_arith(node, op, lt, rt)

        if op in _BIT or op in _SHIFT:
            return self._check_bitwise(node, op, lt, rt)

        if op in _ORDER:
            if not self.same_type(lt, rt):
                self.fail("E0301", f"{human(lt)} 和 {human(rt)} 不能直接比较大小", node.span,
                          "比较的两边类型要一致；芽语言不做隐式转换，先把它们变成同一类型。")
            if lt not in ("Int", "Float", "String"):
                self.fail("E0301", f"{human(lt)} 不能用 {op} 比较大小", node.span,
                          f"{human(lt)} 只能用 == 或 != 比较。")
            return "Bool"

        if op in _EQ:
            if not self.same_type(lt, rt):
                self.fail("E0301", f"{human(lt)} 和 {human(rt)} 不能直接比较是否相等", node.span,
                          "比较的两边类型要一致；芽语言不做隐式转换，先把它们变成同一类型。")
            return "Bool"

        raise AssertionError(op)

    def _check_bitwise(self, node: N.Binary, op: str, lt: str, rt: str) -> str:
        """位运算 & | ^ 与移位 << >>：两边都必须是 Int。"""
        if lt == "Error" or rt == "Error":
            return "Error"
        if not self.same_type(lt, rt):
            self.fail(
                "E0301",
                f"{human(lt)} 和 {human(rt)} 不能直接做 {op} 运算",
                node.span,
                "位运算的两边必须都是 Int；芽语言不做隐式转换，先把两边转成 Int。",
                (
                    Related(node.left.span, f"左边是 {human(lt)}"),
                    Related(node.right.span, f"右边是 {human(rt)}"),
                ),
            )
        if lt != "Int":
            self.fail("E0301", f"{human(lt)} 不能做位运算 {op}", node.span,
                      "位运算和移位只用于 Int；小数与文本请改用算术运算或比较运算。")
        return "Int"

    def _check_arith(self, node: N.Binary, op: str, lt: str, rt: str) -> str:
        if lt == "Error" or rt == "Error":
            return "Error"
        if not self.same_type(lt, rt):
            related = (
                Related(node.left.span, f"左边是 {human(lt)}"),
                Related(node.right.span, f"右边是 {human(rt)}"),
            )
            if {lt, rt} == {"Int", "Float"}:
                hint = ("整数和小数混算时，给整数一边加 .to_float()（例如 n.to_float()），"
                        "或把小数改成整数运算（例如 x.to_int()）。")
            elif lt == "String" or rt == "String":
                if op == "+":
                    hint = ("文本只能用 + 拼接 String：想把数字拼进文本，请给数字加 .to_string()；"
                            "想把文本转成数字计算，请确认内容是数字后用 .to_int()（安全解析可用 stdlib.text.to_int）。")
                else:
                    hint = "文本不支持这种算术运算；若文本里存的是数字，先确认格式并用 .to_int() 或 .to_float() 转换。"
            else:
                hint = f"芽语言不做隐式转换：请把两边的值改成同一类型，或检查是否用错了运算符 {op}。"
            self.fail(
                "E0301",
                f"{human(lt)} 和 {human(rt)} 不能直接做 {op} 运算",
                node.span,
                hint,
                related,
            )
        if lt == "Int":
            return "Int"
        if lt == "Float":
            if op == "%":
                self.fail("E0301", "小数 Float 不支持取余 %", node.span,
                          "取余只用于整数；先把小数转成整数（x.to_int()）再取余，或改用整数运算。")
            return "Float"
        if lt == "String":
            if op == "+":
                return "String"
            self.fail("E0301", f"文本不支持 {op} 运算", node.span,
                      "文本只支持 + 拼接；把文本转成数字请用 s.to_int() 或 s.to_float()。")
        self.fail("E0301", f"{human(lt)} 不支持 {op} 运算", node.span, "检查一下参与运算的值。")
        raise AssertionError("unreachable")

    def _expected_generic(self, expected: Optional[str], base: str) -> Optional[list[str]]:
        if expected is None:
            return None
        eb, ea = split_generic(expected)
        return ea if eb == base else None

    def _check_construct(self, node: N.ConstructExpr, expected: Optional[str]) -> str:
        ctor = node.ctor
        if ctor == "Some":
            want = self._expected_generic(expected, "Option")
            inner_want = want[0] if want else None
            # 泛型调用占位（TV#...）先按实参自身推断，交给调用方 _unify 绑定
            placeholder = inner_want is not None and "TV#" in inner_want
            if placeholder:
                inner_want = None
            if len(node.args) != 1:
                self.fail("E0302", f"Some 需要 1 个参数，这里给了 {len(node.args)} 个", node.span,
                          "写成 Some(值) 的形式。")
            inner = self.type_of(node.args[0], expected=inner_want)
            if inner_want is not None and not self.same_type(inner, inner_want):
                self.fail("E0301", f"Some 里应该是 {human(inner_want)}，这里却是 {human(inner)}",
                          node.args[0].span, f"把里面的值改成 {inner_want}，或修改 Option 的类型标注。")
            return make_generic("Option", [inner_want or inner])
        if ctor == "None":
            want = self._expected_generic(expected, "Option")
            if want is None:
                self.fail("E0309", "None 的类型无法推导，需要显式标注", node.span,
                          "给变量、参数或函数返回值标注 Option<T>，例如 let x: Option<Int> = None。")
            if node.args:
                self.fail("E0302", "None 后面不需要括号和参数", node.span,
                          "直接写 None；要带值请写 Some(值)。")
            return expected
        if ctor in ("Ok", "Err"):
            want = self._expected_generic(expected, "Result")
            if want is None:
                self.fail("E0309", f"{ctor} 缺少 Result<T, E> 的类型参数，需要显式标注", node.span,
                          f"给变量、参数或函数返回值标注 Result<T, E>，例如 let r: Result<Int, String> = {ctor}(...)。")
            if len(node.args) != 1:
                self.fail("E0302", f"{ctor} 需要 1 个参数，这里给了 {len(node.args)} 个", node.span,
                          f"写成 {ctor}(值) 的形式。")
            inner_want = want[0] if ctor == "Ok" else want[1]
            placeholder = "TV#" in inner_want
            got = self.type_of(node.args[0], expected=None if placeholder else inner_want)
            if placeholder:
                if ctor == "Ok":
                    return make_generic("Result", [got, want[1]])
                return make_generic("Result", [want[0], got])
            if not self.same_type(got, inner_want):
                self.fail("E0301", f"{ctor} 里应该是 {human(inner_want)}，这里却是 {human(got)}",
                          node.args[0].span, f"把值改成 {inner_want}，或修改 Result 的类型标注。")
            return expected
        raise AssertionError(ctor)

    def _check_list(self, node: N.ListLit, expected: Optional[str]) -> str:
        want = self._expected_generic(expected, "List")
        elem_want = want[0] if want else None
        # 泛型实参尚未定下来时，期望的元素类型里会出现内部占位名（TV#...）。
        # 这时先按元素自身推断，再交给调用方 _unify 把占位名绑定到真实类型。
        unresolved_want = elem_want is not None and "TV#" in elem_want
        if not node.items:
            if elem_want is None:
                self.fail("E0309", "空列表的元素类型无法推导，需要显式标注", node.span,
                          "写成 let xs: List<Int> = [] 这样的形式，给变量或参数标注元素类型。")
            return make_generic("List", [elem_want])
        first = self.type_of(node.items[0],
                             expected=None if (elem_want is None or unresolved_want) else elem_want)
        if elem_want is not None and not unresolved_want and not self.same_type(first, elem_want):
            self.fail("E0301", f"列表标注的元素类型是 {human(elem_want)}，第一个元素却是 {human(first)}",
                      node.items[0].span, f"把元素改成 {elem_want}，或修改列表的类型标注。")
        for item in node.items[1:]:
            t = self.type_of(item, expected=first)
            if not self.same_type(t, first):
                self.fail("E0310", f"列表元素类型不一致：前面是 {human(first)}，这里是 {human(t)}",
                          item.span,
                          "同一个列表里的元素必须类型一致；芽语言不做隐式转换，先统一类型再放进列表。")
        return make_generic("List", [first])

    def _check_let_destructure(self, node: N.LetDestructure) -> None:
        vt = self.type_of(node.value)
        if vt == "Void":
            self.fail("E0301", "等号右边没有产生值，不能用它来解构", node.value.span,
                      "print(...) 这类调用只有输出、没有结果；把解构和输出分开写。")
        if vt == "Never":
            self.fail("E0301", "等号右边的表达式不会算出值，不能用来解构", node.value.span,
                      "换一个能算出结果的表达式。")
        pat = node.pattern
        if not self._check_pattern(pat, vt):
            self.fail("E0312", "let 解构的模式必须一定能匹配，这里的子模式可能匹配失败",
                      pat.span,
                      "记录模式里嵌套字面量或枚举构造器时请改用 match；let 只支持记录字段、嵌套记录和变量绑定。")
        node.ty = "Void"

    def _check_pattern(self, pat: N.Pattern, ty: str) -> bool:
        """检查一个模式能否匹配类型 ty 的值；返回该模式是否一定匹配（不可失败）。"""
        if isinstance(pat, N.WildcardPattern):
            pat.irrefutable = True  # type: ignore[attr-defined]
            return True
        if isinstance(pat, N.BindPattern):
            if pat.sym is not None:
                pat.sym.ty = ty
            pat.irrefutable = True  # type: ignore[attr-defined]
            return True
        if isinstance(pat, N.LiteralPattern):
            pat.irrefutable = False  # type: ignore[attr-defined]
            if ty == "Error":
                return False
            if not self.same_type(pat.kind, ty):
                self.fail("E0312", f"字面量模式是 {human(pat.kind)}，而被匹配的是 {human(ty)}",
                          pat.span, f"把模式改成 {human(ty)} 字面量，或改成对应的变量类型。")
            return False
        if isinstance(pat, N.CtorPattern):
            pat.irrefutable = False  # type: ignore[attr-defined]
            variants = self.enum_variants(ty, pat.span)
            if variants is None:
                if ty == "Error":
                    for sub in pat.args:
                        self._check_pattern(sub, "Error")
                    return False
                if is_list(ty):
                    hint = "列表请写列表模式，如 []、[a]、[a, b]；或写 _ => ... 兜底。"
                else:
                    hint = f"写 {ty} 对应的字面量模式（如 1 => ...、\"文本\" => ...）、记录模式或 _ => ...。"
                self.fail("E0312", f"{human(ty)} 值不能用构造器模式「{pat.name}」匹配", pat.span, hint)
            if pat.name not in variants:
                names = "、".join(sorted(variants))
                self.fail("E0312", f"模式「{pat.name}」不属于被匹配的枚举类型 {human(ty)}", pat.span,
                          f"这个类型可用的构造器是：{names}。")
            field_types = variants[pat.name]
            if len(pat.args) != len(field_types):
                shown = (f"{pat.name}(" + ", ".join(f"v{j + 1}" for j in range(len(field_types))) + ")"
                         if field_types else pat.name)
                self.fail("E0302",
                          f"模式「{pat.name}」有 {len(field_types)} 个字段，这里写了 {len(pat.args)} 个子模式",
                          pat.span, f"写成 {shown} => ... 来匹配全部字段（不需要取出的字段写 _）。")
            all_irref = True
            for sub, ft in zip(pat.args, field_types):
                if not self._check_pattern(sub, ft):
                    all_irref = False
            # 只有「该枚举只有一个构造器，且子模式都一定匹配」时，构造器模式本身才一定匹配
            irref = len(variants) == 1 and all_irref
            pat.irrefutable = irref  # type: ignore[attr-defined]
            return irref
        if isinstance(pat, N.ListPattern):
            pat.irrefutable = False  # type: ignore[attr-defined]
            if ty == "Error":
                for sub in pat.items:
                    self._check_pattern(sub, "Error")
                return False
            if not is_list(ty):
                self.fail("E0312", f"列表模式 [ ... ] 只能匹配列表，这里却是 {human(ty)}", pat.span,
                          "列表模式如 []、[a]、[first, second]，列表长度必须完全一致；"
                          "其他类型请用字面量、构造器、记录模式或 _。")
            elem = list_elem(ty)
            for sub in pat.items:
                self._check_pattern(sub, elem)
            return False
        if isinstance(pat, N.RecordPattern):
            pat.irrefutable = True  # type: ignore[attr-defined]
            ti = pat.type_info
            if ti is None or ti.kind != "record":
                if ty == "Error":
                    for _, _, sub in pat.fields:
                        self._check_pattern(sub, "Error")
                    return True
                self.fail("E0304", f"未知的记录类型「{pat.type_name}」", pat.span,
                          "记录模式只能匹配用 type 名字 = { 字段: 类型, ... } 声明的记录类型。")
            if ti.type_params:
                self.fail("E0302", f"记录模式暂不支持泛型记录类型 {ti.name}", pat.span,
                          "先用变量接住记录，再用 p.字段名 逐个取出。")
            rec_ty = Session.qualify(self.module, ti)
            if ty != "Error" and not self.same_type(rec_ty, ty):
                self.fail("E0312", f"记录模式 {ti.name} 不能匹配 {human(ty)}", pat.span,
                          f"被匹配的值必须是 {ti.name} 类型；检查类型是否写错。")
            raw_fields = self.record_fields(ti)
            all_irref = True
            for fname, fspan, sub in pat.fields:
                if fname not in raw_fields:
                    self.fail("E0311", f"类型 {ti.name} 上没有名叫「{fname}」的字段", fspan,
                              f"可用的字段有：{'、'.join(sorted(raw_fields))}。")
                if not self._check_pattern(sub, raw_fields[fname]):
                    all_irref = False
            pat.irrefutable = all_irref  # type: ignore[attr-defined]
            return all_irref
        raise AssertionError(f"未处理的模式节点：{type(pat).__name__}")

    def _check_match(self, node: N.MatchExpr, expected: Optional[str], need_value: bool) -> str:
        st = self.type_of(node.scrutinee)
        if st == "Error":
            return "Error"
        variants = self.enum_variants(st, node.scrutinee.span)
        value_match = st in ("Int", "Float", "String", "Bool")
        list_match = is_list(st)
        rec_ti = (Session.lookup_type(self.module, split_generic(st)[0])
                  if self.module is not None else None)
        is_record = rec_ti is not None and rec_ti.kind == "record"
        if variants is None and not value_match and not is_record and not list_match:
            self.fail("E0503", f"match 目前只支持枚举、Option、Result、Int、Float、String、Bool，"
                      f"以及记录类型和列表，这里却是 {human(st)}",
                      node.scrutinee.span,
                      "对枚举/Option/Result 写构造器分支，对记录写 Point { x, y } 分支，对列表写 [a, b] 分支，"
                      "或对 String、Int、Float、Bool 写字面量分支并补 _ 兜底。")
        covered: set[str] = set()        # 已由「一定匹配」的无条件分支覆盖的构造器
        seen_variants: set[str] = set()  # 写过的所有无条件构造器分支（含嵌套可失败模式）
        covered_literals: set[tuple[str, Any]] = set()
        rows: list[list[Any]] = []       # 无条件分支的模式矩阵，用于穷尽性检查
        wildcard = False
        branch_expected = expected
        result = "Never"
        for i, arm in enumerate(node.arms):
            is_last = i == len(node.arms) - 1
            pat = arm.pattern
            guarded = arm.guard is not None
            irrefutable = self._check_pattern(pat, st)
            if not guarded:
                rows.append([pat])
            if guarded:
                cond_ty = self.type_of(arm.guard, expected="Bool")
                if cond_ty not in ("Error", "Never") and not self.same_type(cond_ty, "Bool"):
                    self.fail("E0301", f"分支条件 if 后面必须是 Bool，这里却是 {human(cond_ty)}",
                              arm.guard.span,
                              "写成 模式 if 条件 => 结果 的形式，例如 n if n > 0 => ...。")
            if isinstance(pat, (N.WildcardPattern, N.BindPattern)):
                if not guarded:
                    if not is_last:
                        what = "_" if isinstance(pat, N.WildcardPattern) else f"变量绑定「{pat.name}」"
                        self.fail("E0502", f"match 的 {what} 分支会匹配所有值，必须放在最后", pat.span,
                                  "把兜底分支挪到所有分支的末尾，后面的分支永远不会被执行。")
                    wildcard = True
            elif isinstance(pat, N.LiteralPattern):
                if not guarded:
                    key = (pat.kind, pat.value)
                    if key in covered_literals:
                        self.fail("E0502", f"字面量分支「{pat.text}」重复了，后面的永远走不到",
                                  pat.span, "每个字面量只写一次；其余情况用 _ 分支兜底。")
                    covered_literals.add(key)
            elif isinstance(pat, N.CtorPattern):
                if variants is not None:
                    if not guarded:
                        if pat.name in covered:
                            self.fail("E0502", f"分支「{pat.name}」重复了，后面的永远走不到",
                                      pat.span, "每个构造器只写一次；想兜底请在最后写一个 _ 分支。")
                        seen_variants.add(pat.name)
                        # 顶层的构造器模式只要子模式都一定匹配，就覆盖了这个构造器的所有值
                        args_irref = all(getattr(sub, "irrefutable", False) for sub in pat.args)
                        if args_irref:
                            covered.add(pat.name)
            elif isinstance(pat, N.RecordPattern):
                if not guarded and irrefutable:
                    if not is_last:
                        self.fail("E0502", f"match 的 {pat.type_name} {{ ... }} 分支会匹配所有值，必须放在最后",
                                  pat.span, "把兜底分支挪到所有分支的末尾，后面的分支永远不会被执行。")
                    wildcard = True
            body_ty = self.type_of(arm.body, expected=branch_expected,
                                   need_value=need_value)
            if branch_expected is None and body_ty not in ("Void", "Never"):
                branch_expected = body_ty
            result = self._merge_branches(result, body_ty, arm.span, "match")
        if variants is not None:
            if not self._matrix_exhaustive(rows, [st]):
                top_names = {row[0].name for row in rows if isinstance(row[0], N.CtorPattern)}
                missing = sorted(set(variants) - top_names)
                if missing:
                    names = "、".join(missing)
                    self.fail("E0501", f"match 没有覆盖所有情况，还少了：{names}", node.span,
                              f"补上 {names} 分支，或在最后写一个 _ => ... 兜底。")
                self.fail(
                    "E0501", "match 没有覆盖所有情况：嵌套模式没有覆盖全部可能的取值", node.span,
                    "把嵌套分支补全（例如写了 Some(Some(n)) 还要考虑 Some(None)），"
                    "或在最后写一个 _ => ... 或变量绑定兜底。")
        if is_record and not self._matrix_exhaustive(rows, [st]):
            self.fail("E0501", "match 没有覆盖所有情况：记录分支的字段子模式可能匹配失败", node.span,
                      "在最后补一个 _ => ... 或变量绑定分支兜底。")
        if list_match and not self._matrix_exhaustive(rows, [st]):
            self.fail("E0501", "match 没有覆盖所有情况：列表模式只匹配特定长度和内容", node.span,
                      "在最后补一个 _ => ... 或变量绑定分支兜底。")
        if value_match and not wildcard:
            if st == "Bool":
                missing_bools = [name for name, v in (("true", True), ("false", False))
                                 if ("Bool", v) not in covered_literals]
                if missing_bools:
                    self.fail("E0501", f"Bool 的 match 还少了：{', '.join(missing_bools)}", node.span,
                              f"补上 {', '.join(missing_bools)} 分支，或在最后写一个 _ => ... 兜底。")
            else:
                self.fail("E0501", f"匹配 {st} 时，列出部分字面量还不能覆盖所有可能的值", node.span,
                          "在 match 最后补一个 _ => 默认值 分支，处理所有未列出的值。")
        if result == "Never" and expected is not None:
            return expected
        return result

    # ---- match 穷尽性：按构造器逐层展开的模式矩阵 ----

    @staticmethod
    def _cell_wild(cell: Any) -> bool:
        return cell is None or isinstance(cell, (N.WildcardPattern, N.BindPattern))

    def _matrix_exhaustive(self, rows: list[list[Any]], types: list[str]) -> bool:
        """判断模式矩阵是否覆盖了所有取值（Maranget 风格的逐列展开）。

        rows 的每个元素是一行模式（单元格为 Pattern 或 None 表示通配）；
        types 是每一列对应的类型。守卫分支在调用前已被排除。
        """
        if not types:
            return len(rows) > 0
        t = types[0]
        rest = types[1:]
        if t == "Error":
            return True
        variants = self.enum_variants(t, None)  # type: ignore[arg-type]
        if variants is not None:
            for vname, ftypes in variants.items():
                sub_rows: list[list[Any]] = []
                for row in rows:
                    cell = row[0]
                    if isinstance(cell, N.CtorPattern) and cell.name == vname and len(cell.args) == len(ftypes):
                        sub_rows.append(list(cell.args) + row[1:])
                    elif self._cell_wild(cell):
                        sub_rows.append([None] * len(ftypes) + row[1:])
                if not sub_rows:
                    return False
                if not self._matrix_exhaustive(sub_rows, list(ftypes) + rest):
                    return False
            return True
        if t == "Bool":
            for want in (True, False):
                sub_rows = []
                for row in rows:
                    cell = row[0]
                    if isinstance(cell, N.LiteralPattern) and cell.kind == "Bool" and cell.value == want:
                        sub_rows.append(row[1:])
                    elif self._cell_wild(cell):
                        sub_rows.append(row[1:])
                if not sub_rows or not self._matrix_exhaustive(sub_rows, rest):
                    return False
            return True
        if t in ("Int", "Float", "String") or is_list(t):
            # 无限多种取值：只有通配（变量绑定 / _ / 更靠内的通配行）才能兜底
            defaults = [row[1:] for row in rows if self._cell_wild(row[0])]
            return self._matrix_exhaustive(defaults, rest)
        rec_ti = (Session.lookup_type(self.module, split_generic(t)[0])
                  if self.module is not None else None)
        if rec_ti is not None and rec_ti.kind == "record" and not rec_ti.type_params:
            raw_fields = self.record_fields(rec_ti)
            fnames = list(raw_fields)
            ftypes = [raw_fields[f] for f in fnames]
            sub_rows = []
            for row in rows:
                cell = row[0]
                if self._cell_wild(cell):
                    sub_rows.append([None] * len(fnames) + row[1:])
                elif isinstance(cell, N.RecordPattern):
                    mapping = {fname: sub for fname, _, sub in cell.fields}
                    sub_rows.append([mapping.get(f) for f in fnames] + row[1:])
            return self._matrix_exhaustive(sub_rows, ftypes + rest)
        # 其余类型（泛型记录等）不做穷尽性判断，避免误报
        return True

    # ---- 函数值、lambda 与泛型推断 ----

    def _is_var_type(self, ty: str) -> bool:
        """判断一个 canonical 类型字符串是不是尚未确定的类型变量。"""
        if not ty or not ty[0].isupper():
            return False
        if ty in BUILTIN_SCALARS or ty in ("Void", "Never", "Error"):
            return False
        base, args = split_generic(ty)
        if args:
            return False
        if self.module is not None and Session.lookup_type(self.module, base) is not None:
            return False
        # 带模块前缀的是具体类型，不是类型变量
        if "." in base:
            return False
        return True

    def _contains_unresolved(self, ty: str, unresolved: set[str]) -> bool:
        if not unresolved:
            return False
        if ty in unresolved:
            return True
        ft = parse_fn_type(ty)
        if ft is not None:
            params, ret = ft
            return any(self._contains_unresolved(p, unresolved) for p in params) \
                or self._contains_unresolved(ret, unresolved)
        base, args = split_generic(ty)
        if base in unresolved:
            return True
        return any(self._contains_unresolved(a, unresolved) for a in args)

    def _unify(self, pattern: str, actual: str, mapping: dict[str, str],
               unresolved: set[str]) -> None:
        """把 pattern 与 actual 对齐，为其中未确定的类型变量补上 mapping。"""
        if pattern == "Error" or actual == "Error":
            return
        if pattern in unresolved:
            if pattern in mapping:
                mapped = mapping[pattern]
                if mapped != pattern:
                    self._unify(mapped, actual, mapping, unresolved)
                return
            # 防止 T 被推断成 T 本身或含 T 的无限类型（例如 T = List<T>）
            if self._contains_unresolved(actual, {pattern}):
                return
            mapping[pattern] = actual
            return
        ft_p = parse_fn_type(pattern)
        if ft_p is not None:
            ft_a = parse_fn_type(actual)
            if ft_a is None:
                return
            pp, pr = ft_p
            ap, ar = ft_a
            if len(pp) == len(ap):
                for a, b in zip(pp, ap):
                    self._unify(a, b, mapping, unresolved)
                self._unify(pr, ar, mapping, unresolved)
            return
        base_p, args_p = split_generic(pattern)
        base_a, args_a = split_generic(actual)
        if args_p and args_a and len(args_p) == len(args_a) and self.same_type(base_p, base_a):
            for a, b in zip(args_p, args_a):
                self._unify(a, b, mapping, unresolved)

    def _fresh_type_var(self, hint: str) -> str:
        """给一次泛型推断生成一个不会和外层类型变量撞名的内部占位名。"""
        self._hole_counter += 1
        return f"TV#{self._hole_counter}#{hint}"

    def _apply_mapping(self, ty: str, mapping: dict[str, str]) -> str:
        """把 mapping 连续替换到完全展开，避免占位名互相指向。"""
        for _ in range(32):
            nxt = substitute(ty, mapping)
            if nxt == ty:
                break
            ty = nxt
        return ty

    def _check_constraints(self, sym, mapping: dict[str, str], span: Span) -> None:
        for tp, trait_name in sym.constraints:
            concrete = mapping.get(tp, tp)
            trait_base, _ = split_generic(trait_name)
            trait_ti = (Session.lookup_type(self.module, trait_base)
                        if self.module is not None else None)
            if trait_ti is None or trait_ti.kind != "trait":
                continue
            if concrete in self.type_vars:
                if trait_ti.name not in self.constraints.get(concrete, []):
                    self.fail(
                        "E0301",
                        f"类型参数 {concrete} 没有约束 {trait_ti.name}，不能在这里当作 {trait_ti.name} 使用",
                        span,
                        f"调用方需要在 where 里声明 {concrete}: {trait_ti.name}，或传入实现了该接口的类型。",
                    )
                continue
            cbase, _ = split_generic(concrete)
            c_ti = (Session.lookup_type(self.module, cbase)
                    if self.module is not None else None)
            if c_ti is None:
                # 内建类型通过 impl 实现的接口
                c_ti = builtin_impl_type(self.module, cbase)
            if c_ti is None or trait_ti.name not in c_ti.traits:
                self.fail(
                    "E0301",
                    f"类型 {human(concrete)} 没有实现接口 {trait_ti.name}",
                    span,
                    f"先写 impl {trait_ti.name} for {cbase} {{ ... }}，或在 where 里约束对应类型参数。",
                )

    def _infer_generic(self, sym, expected: Optional[str], mapping: dict[str, str],
                       unresolved: set[str], span: Span) -> None:
        if not unresolved:
            return
        origin = getattr(sym.decl, "module", None)
        ret_raw = self.adapt(sym.ty, origin)
        if expected is not None and expected != "Error":
            self._unify(ret_raw, expected, mapping, unresolved)
        remaining = sorted(tp for tp in unresolved if tp not in mapping)
        if remaining:
            self.fail(
                "E0309",
                "无法推断泛型参数：" + "、".join(remaining),
                span,
                "给相关实参或变量加上类型标注（例如 let r: 结果类型 = 调用(...)），"
                "让编译器能从实参或返回类型推断出类型参数。",
            )
        self._check_constraints(sym, mapping, span)

    def _check_generic_invocation(self, sym, name: str, name_span: Span,
                                  args: list[N.Node], span: Span,
                                  expected: Optional[str],
                                  mapping: Optional[dict[str, str]] = None,
                                  explicit: Optional[list[str]] = None) -> str:
        origin = getattr(sym.decl, "module", None)
        solved: dict[str, str] = dict(mapping) if mapping else {}
        if explicit:
            # 调用处显式写了类型实参（id<Int>(3)）：直接作为已知映射，跳过推断
            for tp, ty in zip(sym.type_params, explicit):
                solved[tp] = ty
        # 未被接收者定下来的类型参数换成内部占位名，避免和外层同名类型变量混淆
        rename: dict[str, str] = {}
        for tp in sym.type_params:
            if tp not in solved:
                rename[tp] = self._fresh_type_var(tp)
        repl: dict[str, str] = dict(solved)
        repl.update(rename)
        raw_params = [substitute(self.adapt(p, origin), repl) for p in sym.params]
        if sym.kind == "method":
            raw_params = raw_params[1:]
        raw_ret = substitute(self.adapt(sym.ty, origin), repl)
        unresolved = set(rename.values())
        n_args = len(args)
        if n_args != len(raw_params):
            shown = ", ".join(f"第{i + 1}个: {ty}" for i, ty in enumerate(raw_params)) or "无参数"
            self.fail(
                "E0302",
                f"「{name}」需要 {len(raw_params)} 个参数，这里给了 {n_args} 个",
                name_span,
                f"对照定义补全或删掉多余的参数（{shown}）。",
                (Related(sym.span, f"「{name}」在这里定义"),),
            )
        checked: list[str] = []
        for arg, raw in zip(args, raw_params):
            want_now = self._apply_mapping(raw, solved)
            t = self.type_of(arg, expected=None if want_now == "Error" else want_now)
            checked.append(t)
            self._unify(raw, t, solved, unresolved)
        # 仍然没定下来的类型变量，试着从期望的返回类型反向推断
        if any(ph not in solved for ph in unresolved) and expected is not None and expected != "Error":
            self._unify(raw_ret, expected, solved, unresolved)
        remaining = [tp for tp, ph in rename.items() if ph not in solved]
        if remaining:
            self.fail(
                "E0309",
                "无法推断泛型参数：" + "、".join(remaining),
                span,
                "给相关实参或变量加上类型标注（例如 let r: 结果类型 = 调用(...)），"
                "让编译器能从实参或返回类型推断出类型参数。",
            )
        cmap: dict[str, str] = {}
        for tp in sym.type_params:
            if tp in solved:
                cmap[tp] = self._apply_mapping(solved[tp], solved)
            elif tp in rename:
                cmap[tp] = self._apply_mapping(solved.get(rename[tp], rename[tp]), solved)
        self._check_constraints(sym, cmap, span)
        final_params = [self._apply_mapping(p, solved) for p in raw_params]
        for i, (arg, want, t) in enumerate(zip(args, final_params, checked), start=1):
            if t == "Never":
                continue
            if not self.same_type(t, want):
                self.fail(
                    "E0302",
                    f"调用 {name} 时第 {i} 个参数应该是 {human(want)}，这里给的却是 {human(t)}",
                    arg.span,
                    f"把第 {i} 个参数改成 {want}；需要转换就用 .to_float() 或 .to_int() 明确写出。",
                )
        return self._apply_mapping(raw_ret, solved)

    def _check_var_ref(self, node: N.VarRef, expected: Optional[str] = None) -> str:
        sym = node.sym
        if sym is None:
            return "Error"
        if sym.kind == "fn":
            origin = getattr(sym.decl, "module", None)
            raw_params = [self.adapt(p, origin) for p in sym.params]
            raw_ret = self.adapt(sym.ty, origin)
            if sym.type_params:
                if expected is not None:
                    ft = parse_fn_type(expected)
                    if ft is not None:
                        exp_params, exp_ret = ft
                        rename = {tp: self._fresh_type_var(tp) for tp in sym.type_params}
                        mapped_params = [substitute(p, rename) for p in raw_params]
                        mapped_ret = substitute(raw_ret, rename)
                        mapping: dict[str, str] = {}
                        unresolved = set(rename.values())
                        if len(exp_params) == len(mapped_params):
                            for p, a in zip(mapped_params, exp_params):
                                self._unify(p, a, mapping, unresolved)
                            self._unify(mapped_ret, exp_ret, mapping, unresolved)
                            if not [ph for ph in unresolved if ph not in mapping]:
                                cmap = {tp: self._apply_mapping(mapping.get(ph, ph), mapping)
                                        for tp, ph in rename.items()}
                                self._check_constraints(sym, cmap, node.span)
                                return make_fn_type(
                                    [self._apply_mapping(p, mapping) for p in mapped_params],
                                    self._apply_mapping(mapped_ret, mapping))
                self.fail(
                    "E0309",
                    f"泛型函数「{sym.name}」当作值使用时无法推断类型参数",
                    node.span,
                    f"把它放到需要明确函数类型的位置（例如 let f: fn(Int) -> Int = {sym.name}），"
                    "或者直接用调用表达式。",
                )
            return make_fn_type(raw_params, raw_ret)
        if sym.kind == "builtin":
            if sym.name in COLLECTION_CTORS:
                self.fail(
                    "E0309",
                    f"集合构造器「{sym.name}」不能当作函数值使用",
                    node.span,
                    f"直接写 {sym.name}()，并放在带明确集合类型的位置，例如 "
                    f"let m: {sym.name}<String, Int> = {sym.name}()。",
                )
            if sym.arity is None:
                self.fail(
                    "E0309",
                    f"内建函数「{sym.name}」的参数个数不固定，不能当作函数值使用",
                    node.span,
                    f"直接写 {sym.name}(...) 调用它。",
                )
            return make_fn_type(list(sym.params), sym.ty or "Void")
        if sym.kind == "ctor":
            ti = sym.owner
            if ti is None:
                return make_fn_type(list(sym.params), sym.ty or "Error")
            if sym.arity == 0 and not sym.params:
                ret = Session.qualify(self.module, ti)
                if ti.type_params:
                    if expected is not None:
                        eb, ea = split_generic(expected)
                        if eb == ret and len(ea) == len(ti.type_params):
                            return make_generic(eb, ea)
                    self.fail(
                        "E0309",
                        f"构造器「{sym.name}」当作值使用时无法推断类型参数",
                        node.span,
                        f"在明确类型的位置使用它，例如 let x: {ti.name}<Int> = {sym.name}。",
                    )
                return ret
            raw_params = [self.adapt(self.owner_type(ti, p, sym.span), ti.module)
                          for p in sym.params]
            raw_ret = Session.qualify(self.module, ti)
            if ti.type_params:
                ret_ty = make_generic(raw_ret, list(ti.type_params))
                if expected is not None:
                    ft = parse_fn_type(expected)
                    if ft is not None:
                        exp_params, exp_ret = ft
                        mapping: dict[str, str] = {}
                        unresolved = set(ti.type_params)
                        if len(exp_params) == len(raw_params):
                            for p, a in zip(raw_params, exp_params):
                                self._unify(p, a, mapping, unresolved)
                            self._unify(ret_ty, exp_ret, mapping, unresolved)
                            if not [tp for tp in unresolved if tp not in mapping]:
                                return make_fn_type([substitute(p, mapping) for p in raw_params],
                                                    substitute(ret_ty, mapping))
                self.fail(
                    "E0309",
                    f"泛型构造器「{sym.name}」当作值使用时无法推断类型参数",
                    node.span,
                    "把它放到需要明确函数类型的位置，或者直接调用它。",
                )
            return make_fn_type(raw_params, raw_ret)
        if sym.ty is None:
            return "Error"
        return sym.ty

    def _check_lambda(self, node: N.LambdaExpr, expected: Optional[str]) -> str:
        exp_params: Optional[list[str]] = None
        exp_ret: Optional[str] = None
        if expected is not None and expected != "Error":
            ft = parse_fn_type(expected)
            if ft is not None:
                exp_params, exp_ret = ft
            elif expected != "Void":
                self.fail(
                    "E0301",
                    f"这里需要 {human(expected)}，不能用函数（lambda）代替",
                    node.span,
                    "lambda 只能放在需要函数类型 fn(...) -> ... 的位置；如果你要调用它，请直接写调用。",
                )
        if exp_params is not None and len(exp_params) != len(node.params):
            self.fail(
                "E0302",
                f"这里需要 {human(expected)} 的函数，lambda 却有 {len(node.params)} 个参数",
                node.span,
                f"把 lambda 的参数个数改成 {len(exp_params)} 个，或者检查赋值的函数类型。",
            )
        params: list[str] = []
        missing: list[N.Param] = []
        for i, p in enumerate(node.params):
            if p.type_name:
                ty = self.decl_type(p.type_name, p.type_span)
            elif exp_params is not None and i < len(exp_params) \
                    and not self._is_var_type(exp_params[i]):
                ty = exp_params[i]
            else:
                missing.append(p)
                continue
            p.type_name = ty
            p.sym.ty = ty
            params.append(ty)
        if missing:
            names = "」「".join(p.name for p in missing)
            first_name = missing[0].name
            self.fail(
                "E0309",
                f"无法推断 lambda 参数「{names}」的类型",
                missing[0].name_span,
                f"给参数写上类型，例如 fn({first_name}: Int) -> Int {{ ... }}；或者把 lambda 直接传给"
                "需要明确函数类型的地方（例如 xs.sort_by(fn(a, b) { ... })、list.map(xs, fn(x) { ... })），"
                "或赋给带类型标注的变量 let f: fn(Int) -> Int = fn(x) { ... }。",
            )
        node.param_types = params

        declared_ret: Optional[str] = None
        if node.ret is not None:
            declared_ret = self.decl_type(node.ret, node.ret_span)
            node.ret = declared_ret
        elif exp_ret is not None and not self._is_var_type(exp_ret):
            declared_ret = exp_ret

        saved = (self.ret, self.fn_name, self.fn_decl, self.in_function)
        try:
            self.ret = declared_ret or "Void"
            self.fn_name = "<lambda>"
            self.fn_decl = node
            self.in_function = True
            if declared_ret is not None:
                bt = self._check_block(node.body, value=True, expected=declared_ret)
                if bt not in ("Error", "Never", "Void") and not self.same_type(bt, declared_ret):
                    last = node.body.items[-1] if node.body.items else node
                    self.fail(
                        "E0301",
                        f"lambda 声明返回 {human(declared_ret)}，函数体算出的却是 {human(bt)}",
                        last.span,
                        f"把函数体的结果改成 {declared_ret}，或修改 lambda 的返回类型标注。",
                    )
                ret_ty = declared_ret
            else:
                bt = self._check_block(node.body, value=True, expected=None)
                if bt == "Never":
                    ret_ty = exp_ret if (exp_ret is not None and not self._is_var_type(exp_ret)) else "Never"
                else:
                    ret_ty = bt
        finally:
            (self.ret, self.fn_name, self.fn_decl, self.in_function) = saved
        node.ret = node.ret or ret_ty
        if node.sym is not None:
            node.sym.params = params
            node.sym.ty = ret_ty
        return make_fn_type(params, ret_ty)

    def _check_call(self, node: N.Call, expected: Optional[str] = None) -> str:
        sym = node.sym
        if sym is None:
            for arg in node.args:
                self.type_of(arg)
            return "Error"
        if sym.kind in ("fn", "builtin", "ctor"):
            return self._check_invocation(sym, node.name, node.name_span,
                                          node.args, node.span, expected,
                                          type_args=list(node.type_args),
                                          type_args_span=node.type_args_span)
        # 变量、参数等保存的函数值
        if node.type_args:
            self.fail("E0302", f"只有泛型函数才能写类型实参，「{node.name}」不是泛型函数", node.type_args_span or node.name_span,
                      f"去掉 <...>，直接写 {node.name}(...)。")
        if sym.ty == "Error":
            # 变量声明本身已经报过错（例如 lambda 参数无法推断），这里不再级联报「不是函数」
            for arg in node.args:
                self.type_of(arg)
            return "Error"
        ft = parse_fn_type(sym.ty or "")
        if ft is None:
            self.fail(
                "E0302",
                f"「{node.name}」不是函数，不能这样调用",
                node.name_span,
                "只有函数、lambda、保存了函数值的变量才能加 (...) 调用。",
            )
        return self._check_fn_value_call(ft, node.name, node.name_span, node.args, node.span)

    def _check_fn_value_call(self, ft: tuple[list[str], str], name: str,
                             name_span: Span, args: list[N.Node], span: Span) -> str:
        params, ret = ft
        if len(args) != len(params):
            self.fail(
                "E0302",
                f"「{name}」需要 {len(params)} 个参数，这里给了 {len(args)} 个",
                name_span,
                f"这个函数值的类型是 {make_fn_type(params, ret)}。",
            )
        for i, (arg, want) in enumerate(zip(args, params), start=1):
            t = self.type_of(arg, expected=want)
            if t != "Never" and not self.same_type(t, want):
                self.fail(
                    "E0302",
                    f"调用 {name} 时第 {i} 个参数应该是 {human(want)}，这里给的却是 {human(t)}",
                    arg.span,
                    f"把第 {i} 个参数改成 {want}。",
                )
        return ret

    def _check_call_expr(self, node: N.CallExpr) -> str:
        callee_ty = self.type_of(node.callee)
        if callee_ty == "Error":
            for arg in node.args:
                self.type_of(arg)
            return "Error"
        ft = parse_fn_type(callee_ty)
        if ft is None:
            self.fail(
                "E0302",
                f"这里算出的 {human(callee_ty)} 不是函数，不能加 (...) 调用",
                node.callee.span,
                "只有函数类型 fn(...) -> ... 的值才能被调用；如果你想调用具名函数，直接写 函数名(...)。",
            )
        # 具名函数/lambda 值直接调用时回填 sym，便于后端生成
        if isinstance(node.callee, N.VarRef) and getattr(node.callee, "sym", None) is not None:
            node.sym = node.callee.sym
        return self._check_fn_value_call(ft, "这个函数值", node.callee.span, node.args, node.span)

    def _check_invocation(self, sym, name: str, name_span: Span,
                          args: list[N.Node], span: Span,
                          expected: Optional[str] = None,
                          method_mapping: Optional[dict[str, str]] = None,
                          type_args: Optional[list[str]] = None,
                          type_args_span: Optional[Span] = None) -> str:
        if sym is None or sym.ty is None:
            for arg in args:
                self.type_of(arg)
            return "Error"
        if sym.kind in ("fn", "method") and sym.type_params:
            explicit: Optional[list[str]] = None
            if type_args:
                tspan = type_args_span or name_span
                if len(type_args) != len(sym.type_params):
                    self.fail(
                        "E0309",
                        f"泛型函数「{name}」有 {len(sym.type_params)} 个类型参数，这里写了 {len(type_args)} 个",
                        tspan,
                        f"写成 {name}<{', '.join(sym.type_params)}>(...) 的形式，或省略 <...> 让编译器自动推断。",
                    )
                explicit = [self.decl_type(text, tspan) for text in type_args]
            return self._check_generic_invocation(sym, name, name_span, args, span,
                                                  expected, method_mapping, explicit)
        if type_args:
            if sym.kind == "builtin" and sym.name in COLLECTION_CTORS:
                hint = f"把集合类型写在变量标注上，例如 let m: {sym.name}<...>()；{name}() 括号里留空。"
            elif sym.kind == "fn":
                hint = f"去掉 <...>，直接写 {name}(...)；只有带 <T> 类型参数的泛型函数才能显式指定类型实参。"
            else:
                hint = f"去掉 <...>，直接写 {name}(...)；构造器由参数和上下文推断类型。"
            self.fail(
                "E0302",
                f"「{name}」不是泛型函数，不能写类型实参 <...>",
                type_args_span or span,
                hint,
            )
        if sym.kind == "builtin" and sym.name in COLLECTION_CTORS:
            base = "HashMap" if sym.name in ("HashMap", "Map") else "HashSet"
            arity = 2 if base == "HashMap" else 1
            shape = "HashMap<K, V>" if base == "HashMap" else "HashSet<T>"
            if args:
                self.fail(
                    "E0302",
                    f"{name}() 不需要参数，这里却给了 {len(args)} 个",
                    name_span,
                    f"先写 {name}() 创建空集合，再用 .insert(...) 添加元素。",
                )
            eb, ea = split_generic(expected) if expected else ("", [])
            if expected is None or expected == "Error" or eb != base or len(ea) != arity:
                self.fail(
                    "E0309",
                    f"无法推断 {name}() 的元素类型",
                    span,
                    f"把它放在明确的集合类型位置，例如 let m: {shape} = {name}()。",
                )
            key_types = ea[:1] if base == "HashSet" else [ea[0]]
            for kt in key_types:
                if kt not in HASHABLE_SCALARS:
                    self.fail(
                        "E0302",
                        f"{name} 的键类型必须是 Int、Float、Bool 或 String，这里却是 {human(kt)}",
                        span,
                        "集合按键的哈希值查找元素；可变容器和自定义记录不能作为键。",
                    )
            return expected
        n_args = len(args)
        if sym.arity is not None and n_args != sym.arity:
            if sym.kind == "builtin":
                msg = (f"{name}() 需要 {sym.arity} 个参数，这里一个都没给" if n_args == 0
                       else f"{name}() 不需要参数，这里却给了 {n_args} 个")
                hint = f"{name}() 的用法：写成 {name}()，括号里留空。"
                related: tuple[Related, ...] = ()
            else:
                shown = ", ".join(f"第{i + 1}个: {ty}" for i, ty in enumerate(sym.params)) or "无参数"
                msg = f"「{name}」需要 {sym.arity} 个参数，这里给了 {n_args} 个"
                hint = f"对照定义补全或删掉多余的参数（{shown}）。"
                related = (Related(sym.span, f"「{name}」在这里定义"),)
            self.fail("E0302", msg, name_span, hint, related)

        if sym.kind == "builtin":
            param_types = getattr(sym, "params", [])
            for i, arg in enumerate(args):
                want = param_types[i] if i < len(param_types) else None
                t = self.type_of(arg, expected=want)
                if t == "Void":
                    self.fail("E0301", f"{name}() 的参数没有产生值，没有东西可以输出", arg.span,
                              "只能把算得出结果的值放进 print，例如变量、数字或文本。")
                if want is not None and not self.same_type(t, want):
                    self.fail("E0302",
                              f"调用 {name} 时第 {i + 1} 个参数应该是 {human(want)}，这里给的却是 {human(t)}",
                              arg.span, f"把第 {i + 1} 个参数改成 {want}。")
            return sym.ty

        if sym.kind == "ctor":
            ti = sym.owner
            if ti is not None and ti.type_params:
                rename = {tp: self._fresh_type_var(tp) for tp in ti.type_params}
                mapping: dict[str, str] = {}
                unresolved = set(rename.values())
                raw_fields = [substitute(self.owner_type(ti, p, sym.span), rename)
                              for p in sym.params]
                checked: list[str] = []
                for arg, raw in zip(args, raw_fields):
                    want_now = self._apply_mapping(raw, mapping)
                    t = self.type_of(arg, expected=want_now)
                    checked.append(t)
                    self._unify(raw, t, mapping, unresolved)
                if any(ph not in mapping for ph in unresolved):
                    if expected is not None:
                        eb, ea = split_generic(expected)
                        ret_ty = make_generic(Session.qualify(self.module, ti),
                                              [rename[tp] for tp in ti.type_params])
                        if eb == Session.qualify(self.module, ti) and len(ea) == len(ti.type_params):
                            self._unify(ret_ty, expected, mapping, unresolved)
                remaining = [tp for tp, ph in rename.items() if ph not in mapping]
                if remaining:
                    self.fail(
                        "E0309",
                        f"无法推断构造器「{name}」的类型参数：" + "、".join(remaining),
                        span,
                        "给实参写明确类型，或把结果放到带类型标注的位置（例如 let x: 类型名<Int> = ...）。",
                    )
                ret = make_generic(Session.qualify(self.module, ti),
                                   [self._apply_mapping(mapping.get(rename[tp], rename[tp]), mapping)
                                    for tp in ti.type_params])
                for i, (arg, raw, t) in enumerate(zip(args, raw_fields, checked), start=1):
                    want = self._apply_mapping(raw, mapping)
                    if t != "Never" and not self.same_type(t, want):
                        self.fail(
                            "E0301",
                            f"构造器「{name}」第 {i} 个字段应该是 {human(want)}，这里却是 {human(t)}",
                            arg.span, f"把参数改成 {want}。",
                        )
                return ret
            want = ([self.adapt(self.owner_type(ti, p, sym.span), ti.module)
                     for p in sym.params]
                    if ti is not None else sym.params)
            ret = (Session.qualify(self.module, ti) if ti is not None else sym.ty)
            for i, (arg, want_i) in enumerate(zip(args, want), start=1):
                t = self.type_of(arg, expected=want_i)
                if not self.same_type(t, want_i):
                    self.fail("E0301",
                              f"构造器「{name}」第 {i} 个字段应该是 {human(want_i)}，这里却是 {human(t)}",
                              arg.span, f"把参数改成 {want_i}。")
            return ret

        origin = getattr(sym.decl, "module", None)
        params = [self.adapt(p, origin) for p in sym.params]
        if sym.kind == "method" and method_mapping:
            params = [substitute(p, method_mapping) for p in params]
        for i, (arg, want) in enumerate(zip(args, params), start=1):
            t = self.type_of(arg, expected=want)
            if not self.same_type(t, want):
                self.fail(
                    "E0302",
                    f"调用 {name} 时第 {i} 个参数应该是 {human(want)}，这里给的却是 {human(t)}",
                    arg.span,
                    f"把第 {i} 个参数改成 {want}；需要转换就用 .to_float() 或 .to_int() 明确写出。",
                )
        ret = self.adapt(sym.ty, origin)
        if sym.kind == "method" and method_mapping:
            ret = substitute(ret, method_mapping)
        return ret

    def _builtin_impl_method(self, base: str, name: str) -> Optional[tuple[TypeInfo, Any]]:
        """查内建类型上通过 impl 定义的方法；没有就返回 None。"""
        ti = builtin_impl_type(self.module, base)
        if ti is None:
            return None
        msym = ti.methods.get(name)
        return (ti, msym) if msym is not None else None

    def _check_user_method(self, ti: TypeInfo, msym, node: N.MethodCall,
                           recv_ty: str) -> str:
        _, args = split_generic(recv_ty)
        # impl 自己声明的类型参数名优先（内建类型 impl 的参数名与合成 TypeInfo 无关）。
        impl_decl = getattr(msym, "impl_decl", None)
        tp_names = list(getattr(impl_decl, "type_params", []) or [])
        if not tp_names or len(tp_names) != len(args):
            tp_names = list(ti.type_params)
        mapping = dict(zip(tp_names, args)) if tp_names else {}
        node.user_method = msym
        if msym.type_params:
            extra = {tp: mapping[tp] for tp in msym.type_params if tp in mapping}
            return self._check_generic_invocation(msym, node.name, node.name_span,
                                                  node.args, node.span, None, extra)
        origin = getattr(msym.decl, "module", None)
        params = [self.adapt(p, origin) for p in msym.params][1:]
        params = [substitute(p, mapping) for p in params]
        if len(node.args) != len(params):
            self.fail(
                "E0302",
                f"方法 {node.name} 需要 {len(params)} 个参数，这里给了 {len(node.args)} 个",
                node.name_span,
                f"方法签名的参数是：{', '.join(params) or '无参数'}。",
            )
        for i, (arg, want) in enumerate(zip(node.args, params), start=1):
            t = self.type_of(arg, expected=want)
            if t != "Never" and not self.same_type(t, want):
                self.fail(
                    "E0302",
                    f"方法 {node.name} 第 {i} 个参数应该是 {human(want)}，这里却是 {human(t)}",
                    arg.span, f"把参数改成 {want}。",
                )
        return substitute(self.adapt(msym.ty, origin), mapping)

    def _check_type_var_method(self, node: N.MethodCall, base: str) -> str:
        for trait_name in self.constraints.get(base, []):
            trait_ti = (Session.lookup_type(self.module, split_generic(trait_name)[0])
                        if self.module is not None else None)
            if trait_ti is None:
                continue
            tm = trait_ti.methods.get(node.name)
            if tm is None:
                continue
            node.user_method = tm
            origin = getattr(tm.decl, "module", None)
            params = [self.adapt(p, origin) for p in tm.params][1:]
            if len(node.args) != len(params):
                self.fail(
                    "E0302",
                    f"方法 {node.name} 需要 {len(params)} 个参数，这里给了 {len(node.args)} 个",
                    node.name_span,
                    "对照接口声明的签名补全或删掉多余参数。",
                )
            for i, (arg, want) in enumerate(zip(node.args, params), start=1):
                t = self.type_of(arg, expected=want)
                if t != "Never" and not self.same_type(t, want):
                    self.fail(
                        "E0302",
                        f"方法 {node.name} 第 {i} 个参数应该是 {human(want)}，这里却是 {human(t)}",
                        arg.span, f"把参数改成 {want}。",
                    )
            return self.adapt(tm.ty, origin)
        allowed = []
        for trait_name in self.constraints.get(base, []):
            tt = (Session.lookup_type(self.module, split_generic(trait_name)[0])
                  if self.module is not None else None)
            if tt is not None:
                allowed.extend(tt.methods.keys())
        self.fail(
            "E0308",
            f"类型参数 {base} 上没有名叫 {node.name} 的方法",
            node.name_span,
            ("约束里可用的方法有：" + "、".join(sorted(set(allowed))) + "。") if allowed
            else f"先确认 where 约束里包含定义了 {node.name} 的接口。",
        )

    @staticmethod
    def _fill_placeholders(text: str, mapping: dict[str, str]) -> str:
        out = text
        for key, value in mapping.items():
            out = out.replace(key, value)
        return out

    def _check_placeholder_method(self, node: N.MethodCall, table: dict[str, tuple[list[str], str]],
                                  mapping: dict[str, str], label: str) -> str:
        """检查泛型内建类型（集合、Option、Result）上的方法调用。"""
        info = table.get(node.name)
        if info is None:
            self.fail(
                "E0308",
                f"{label} 上没有名叫 {node.name} 的方法",
                node.name_span,
                f"{label} 可用的方法有：" + "、".join(sorted(table)) + "。",
            )
        want_args, ret = info
        if len(node.args) != len(want_args):
            self.fail(
                "E0302",
                f"方法 {node.name} 需要 {len(want_args)} 个参数，这里给了 {len(node.args)} 个",
                node.name_span,
                f"写成 值.{node.name}({', '.join(['参数'] * len(want_args))}) 的形式。",
            )
        for arg, want in zip(node.args, want_args):
            want_t = self._fill_placeholders(want, mapping)
            t = self.type_of(arg, expected=want_t)
            if t != "Never" and not self.same_type(t, want_t):
                self.fail(
                    "E0301",
                    f"方法 {node.name} 的参数应该是 {human(want_t)}，这里却是 {human(t)}",
                    arg.span,
                    f"把参数改成 {want_t}。",
                )
        return self._fill_placeholders(ret, mapping)

    def _check_list_sort(self, node: N.MethodCall, elem: str) -> str:
        if node.name == "sort":
            if node.args:
                self.fail("E0302", f"方法 sort 不接受参数，这里给了 {len(node.args)} 个", node.name_span,
                          "升序排序直接写 xs.sort()；自定义顺序用 xs.sort_by(fn(a, b) { ... })。")
            if elem not in ("Int", "Float", "String"):
                self.fail(
                    "E0301",
                    f"sort() 只能给 Int、Float 或 String 列表排序，这里元素是 {human(elem)}",
                    node.name_span,
                    "自定义比较用 xs.sort_by(fn(a, b) { ... })，比较函数返回 Int。",
                )
            return make_generic("List", [elem])
        cmp_ty = make_fn_type([elem, elem], "Int")
        if len(node.args) != 1:
            self.fail("E0302", f"方法 sort_by 需要 1 个参数，这里给了 {len(node.args)} 个", node.name_span,
                      "写成 xs.sort_by(fn(a, b) { ... }) 的形式：比较函数接收两个元素，返回 Int。")
        t = self.type_of(node.args[0], expected=cmp_ty)
        if t not in ("Error", "Never") and not self.same_type(t, cmp_ty):
            self.fail(
                "E0301",
                f"sort_by 的比较函数应该是 {human(cmp_ty)}，这里却是 {human(t)}",
                node.args[0].span,
                "比较函数接收两个元素，返回 Int：负数表示第一个排前面，0 表示相等，正数表示第二个排前面。",
            )
        return make_generic("List", [elem])

    def _check_method(self, node: N.MethodCall, expected: Optional[str] = None) -> str:
        if getattr(node, "sym", None) is not None:
            return self._check_invocation(node.sym, node.name, node.name_span,
                                          node.args, node.span, expected,
                                          type_args=list(node.type_args),
                                          type_args_span=node.type_args_span)
        if node.type_args:
            self.fail("E0302", f"只有泛型函数才能写类型实参，方法 {node.name} 不支持 <...>", node.type_args_span or node.name_span,
                      f"去掉 <...>；泛型函数（如 list.map）的显式类型实参写在函数名后面，例如 list.map<Int, Int>(xs, fn(x) {{ ... }})。")
        recv = self.type_of(node.receiver)
        if recv == "Error":
            return "Error"
        if is_list(recv):
            elem = list_elem(recv)
            if node.name in ("sort", "sort_by"):
                return self._check_list_sort(node, elem)
            info = LIST_METHODS.get(node.name)
            if info is None:
                found = self._builtin_impl_method("List", node.name)
                if found is not None:
                    return self._check_user_method(found[0], found[1], node, recv)
                self.fail("E0308", f"{human(recv)} 上没有名叫 {node.name} 的方法", node.name_span,
                          "列表可用的方法有：" + "、".join(sorted(LIST_METHODS)) + "。")
            want_args, ret = info
            if len(node.args) != len(want_args):
                self.fail("E0302", f"方法 {node.name} 需要 {len(want_args)} 个参数，这里给了 {len(node.args)} 个",
                          node.name_span, f"写成 列表.{node.name}({', '.join(want_args)}) 的形式。")
            for arg, want in zip(node.args, want_args):
                t = self.type_of(arg)
                expected_t = elem if want == "$ELEM" else want
                if not self.same_type(t, expected_t):
                    self.fail("E0301", f"方法 {node.name} 的参数应该是 {human(expected_t)}，这里却是 {human(t)}",
                              arg.span, f"把参数改成 {expected_t}。")
            return ret.replace("$ELEM", elem)

        base, targs = split_generic(recv)
        if base == "HashMap" and len(targs) == 2:
            k, v = targs
            # 键类型是类型参数时不在这里判定：构造集合的位置已经校验过键类型可哈希。
            if k not in HASHABLE_SCALARS and k not in self.type_vars:
                self.fail(
                    "E0302",
                    f"HashMap 的键类型必须是 Int、Float、Bool 或 String，这里却是 {human(k)}",
                    node.receiver.span,
                    "集合按键的哈希值查找元素；可变容器和自定义记录不能作为键。",
                )
            if node.name not in MAP_METHODS:
                found = self._builtin_impl_method("HashMap", node.name)
                if found is not None:
                    return self._check_user_method(found[0], found[1], node, recv)
            return self._check_placeholder_method(node, MAP_METHODS, {"$K": k, "$V": v}, "HashMap")
        if base == "HashSet" and len(targs) == 1:
            t = targs[0]
            # 元素类型是类型参数时不在这里判定：构造集合的位置已经校验过元素类型可哈希。
            if t not in HASHABLE_SCALARS and t not in self.type_vars:
                self.fail(
                    "E0302",
                    f"HashSet 的元素类型必须是 Int、Float、Bool 或 String，这里却是 {human(t)}",
                    node.receiver.span,
                    "集合按哈希值查找元素；可变容器和自定义记录不能作为元素。",
                )
            if node.name not in SET_METHODS:
                found = self._builtin_impl_method("HashSet", node.name)
                if found is not None:
                    return self._check_user_method(found[0], found[1], node, recv)
            return self._check_placeholder_method(node, SET_METHODS, {"$T": t}, "HashSet")
        if base == "Option" and len(targs) == 1:
            t = targs[0]
            if node.name == "ok_or":
                if len(node.args) != 1:
                    self.fail("E0302", f"方法 ok_or 需要 1 个参数，这里给了 {len(node.args)} 个",
                              node.name_span, "写成 选项.ok_or(错误值) 的形式。")
                et = self.type_of(node.args[0])
                if et == "Void":
                    self.fail("E0301", "ok_or 的错误值没有产生值", node.args[0].span,
                              "传一个具体的错误值，例如 ok_or(\"缺少名字\")。")
                return make_generic("Result", [t, et])
            if node.name not in OPTION_METHODS:
                found = self._builtin_impl_method("Option", node.name)
                if found is not None:
                    return self._check_user_method(found[0], found[1], node, recv)
            return self._check_placeholder_method(node, OPTION_METHODS, {"$T": t}, "Option")
        if base == "Result" and len(targs) == 2:
            t, e = targs
            if node.name == "map_err":
                if len(node.args) != 1:
                    self.fail("E0302", f"方法 map_err 需要 1 个参数，这里给了 {len(node.args)} 个",
                              node.name_span, "写成 结果.map_err(转换函数) 的形式。")
                ft = parse_fn_type(self.type_of(node.args[0]))
                if ft is None or len(ft[0]) != 1:
                    self.fail(
                        "E0301",
                        "map_err 需要一个把旧错误类型转换成新错误类型的函数值",
                        node.args[0].span,
                        f"例如 fn(err: {e}) -> String {{ ... }}。",
                    )
                params, new_e = ft
                old_e = params[0]
                if not self.same_type(old_e, e):
                    self.fail(
                        "E0301",
                        f"map_err 的转换函数应该接收 {human(e)}，这里却是 {human(old_e)}",
                        node.args[0].span,
                        f"把函数的参数类型改成 {e}。",
                    )
                return make_generic("Result", [t, new_e])
            if node.name not in RESULT_METHODS and node.name != "map_err":
                found = self._builtin_impl_method("Result", node.name)
                if found is not None:
                    return self._check_user_method(found[0], found[1], node, recv)
            return self._check_placeholder_method(node, RESULT_METHODS, {"$T": t, "$E": e}, "Result")

        table = METHODS.get(recv, {})
        if table:
            info = table.get(node.name)
            if info is None:
                found = self._builtin_impl_method(recv, node.name)
                if found is not None:
                    return self._check_user_method(found[0], found[1], node, recv)
                self.fail("E0308", f"{human(recv)} 上没有名叫 {node.name} 的方法", node.name_span,
                          f"{recv} 上可用的方法有：" + "、".join(sorted(table)) + "。")
            want_args, ret = info
            if len(node.args) != len(want_args):
                self.fail("E0302", f"方法 {node.name} 需要 {len(want_args)} 个参数，这里给了 {len(node.args)} 个",
                          node.name_span,
                          f"写成 值.{node.name}({', '.join(['参数'] * len(want_args))}) 的形式。")
            for arg, want in zip(node.args, want_args):
                t = self.type_of(arg, expected=want)
                if not self.same_type(t, want):
                    self.fail("E0301", f"方法 {node.name} 的参数应该是 {human(want)}，这里却是 {human(t)}",
                              arg.span, f"把参数改成 {want}。")
            return ret

        base, _ = split_generic(recv)
        if base in self.type_vars:
            return self._check_type_var_method(node, base)
        ti = Session.lookup_type(self.module, base) if self.module is not None else None
        if ti is not None and ti.kind in ("record", "enum"):
            msym = ti.methods.get(node.name)
            if msym is None:
                self.fail(
                    "E0308",
                    f"{human(recv)} 上没有名叫 {node.name} 的方法",
                    node.name_span,
                    ("可用的方法有：" + "、".join(sorted(ti.methods)) + "。") if ti.methods
                    else f"可以先写 impl {ti.name} {{ fn {node.name}(...) ... }} 给它加方法。",
                )
            return self._check_user_method(ti, msym, node, recv)
        self.fail(
            "E0308",
            f"{human(recv)} 上没有名叫 {node.name} 的方法",
            node.name_span,
            "检查方法名；列表、文本、数字等内建类型有各自支持的方法，用户类型需要通过 impl 定义方法。",
        )

    def _check_record_lit(self, node: N.RecordLit) -> str:
        ti = node.type_info
        if ti is None or ti.kind != "record":
            self.fail("E0304", f"未知的记录类型「{node.type_name}」", node.name_span,
                      "用 type 名字 = { 字段: 类型, ... } 声明记录后再构造。")
        raw_fields = self.record_fields(ti)
        provided: dict[str, tuple[Span, N.Node]] = {}
        for fname, fspan, value in node.fields:
            if fname not in raw_fields:
                self.fail("E0311", f"类型 {ti.name} 上没有名叫「{fname}」的字段", fspan,
                          f"可用的字段有：{'、'.join(sorted(raw_fields))}。")
            if fname in provided:
                self.fail("E0402", f"字段「{fname}」重复写了", fspan,
                          "每个字段只写一次。")
            provided[fname] = (fspan, value)
        missing = [f for f in raw_fields if f not in provided]
        if missing:
            self.fail("E0302", f"构造记录 {node.type_name} 时缺少字段：{'、'.join(missing)}",
                      node.name_span,
                      f"写成 {node.type_name}(" +
                      ", ".join(f"{f}: 值" for f in raw_fields) + ") 的形式。")
        if ti.type_params:
            rename = {tp: self._fresh_type_var(tp) for tp in ti.type_params}
            raw_fields = {f: substitute(raw, rename) for f, raw in raw_fields.items()}
            mapping: dict[str, str] = {}
            unresolved = set(rename.values())
            checked: dict[str, str] = {}
            for fname, (fspan, value) in provided.items():
                raw = raw_fields[fname]
                want_now = self._apply_mapping(raw, mapping)
                t = self.type_of(value, expected=want_now if not self._contains_unresolved(want_now, unresolved) else None)
                checked[fname] = t
                self._unify(raw, t, mapping, unresolved)
            remaining = [tp for tp, ph in rename.items() if ph not in mapping]
            if remaining:
                self.fail(
                    "E0309",
                    f"无法推断记录 {ti.name} 的类型参数：" + "、".join(remaining),
                    node.name_span,
                    "给字段值写明确类型，或把结果放到带类型标注的位置，例如 let x: "
                    + ti.name + "<" + ", ".join(ti.type_params) + "> = ...。",
                )
            for fname, (fspan, value) in provided.items():
                want = self._apply_mapping(raw_fields[fname], mapping)
                t = checked[fname]
                if t != "Never" and not self.same_type(t, want):
                    self.fail("E0301", f"字段「{fname}」应该是 {human(want)}，这里却是 {human(t)}",
                              value.span, f"把值改成 {want}。")
            return make_generic(Session.qualify(self.module, ti),
                                [self._apply_mapping(mapping.get(rename[tp], rename[tp]), mapping)
                                 for tp in ti.type_params])
        fields = raw_fields
        for fname, (fspan, value) in provided.items():
            want = fields[fname]
            t = self.type_of(value, expected=want)
            if not self.same_type(t, want):
                self.fail("E0301", f"字段「{fname}」应该是 {human(want)}，这里却是 {human(t)}",
                          value.span, f"把值改成 {want}。")
        return Session.qualify(self.module, ti)

    def _check_record_update(self, node: N.RecordUpdate) -> str:
        recv_ty = self.type_of(node.base)
        if recv_ty == "Error":
            return "Error"
        base, args = split_generic(recv_ty)
        ti = Session.lookup_type(self.module, base) if self.module is not None else None
        if ti is None or ti.kind != "record":
            self.fail("E0301", f"with 记录更新只能用在记录类型上，这里却是 {human(recv_ty)}",
                      node.base.span, "先用 type 名字 = { 字段: 类型, ... } 声明记录类型。")
        raw_fields = self.record_fields(ti)
        mapping = dict(zip(ti.type_params, args)) if ti.type_params else {}
        fields = {f: substitute(w, mapping) for f, w in raw_fields.items()}
        seen: set[str] = set()
        for fname, fspan, value in node.fields:
            if fname not in fields:
                self.fail("E0311", f"类型 {ti.name} 上没有名叫「{fname}」的字段", fspan,
                          f"可更新的字段有：{'、'.join(sorted(fields))}。")
            if fname in seen:
                self.fail("E0402", f"with 更新里字段「{fname}」重复写了", fspan,
                          "每个要更新的字段只写一次。")
            seen.add(fname)
            want = fields[fname]
            t = self.type_of(value, expected=want)
            if not self.same_type(t, want):
                self.fail("E0301", f"更新字段「{fname}」需要 {human(want)}，这里给的却是 {human(t)}",
                          value.span, f"把新值改成 {want} 类型。")
        node.ty = recv_ty
        return recv_ty

    def _check_field_access(self, node: N.FieldAccess) -> str:
        recv = self.type_of(node.receiver)
        if recv == "Error":
            return "Error"
        base, args = split_generic(recv)
        ti = Session.lookup_type(self.module, base) if self.module is not None else None
        if ti is None or ti.kind != "record":
            self.fail("E0311", f"{human(recv)} 上没有字段「{node.name}」", node.name_span,
                      "只有记录类型能用 .字段名 访问字段；枚举用 match 取出内容。")
        raw_fields = self.record_fields(ti)
        mapping = dict(zip(ti.type_params, args)) if ti.type_params else {}
        fields = {f: substitute(w, mapping) for f, w in raw_fields.items()}
        if node.name not in fields:
            self.fail("E0311", f"类型 {base} 上没有名叫「{node.name}」的字段", node.name_span,
                      f"可用的字段有：{'、'.join(sorted(fields))}。")
        return fields[node.name]

    def _check_if(self, node: N.IfExpr, need_value: bool,
                  expected: Optional[str] = None) -> str:
        self._check_cond(node.cond, "if")
        then_ty = self._check_block(node.then_block, value=True, expected=expected)
        branch = node.else_branch
        if branch is None:
            if need_value:
                self.fail(
                    "E0301",
                    "if 没有 else 分支，不能当作值来用",
                    node.span,
                    "给 if 补上 else { ... }，或者不要把它放在需要值的位置（例如改成一句单独的 if 语句）。",
                )
            return "Void"
        else_ty = self._check_else(branch, need_value, expected)
        return self._merge_branches(then_ty, else_ty, node.span, "if")

    def _check_else(self, branch: Any, need_value: bool,
                    expected: Optional[str] = None) -> str:
        if isinstance(branch, N.Block):
            return self._check_block(branch, value=True, expected=expected)
        # else if
        return self._check_if(branch, need_value, expected)

    def _merge_branches(self, a: str, b: str, span: Span, what: str) -> str:
        if a == "Error":
            return b
        if b == "Error":
            return a
        if a == "Never":
            return b
        if b == "Never":
            return a
        if not self.same_type(a, b):
            self.fail(
                "E0301",
                f"{what} 的分支类型不一致：一个算出 {human(a)}，另一个算出 {human(b)}",
                span,
                "让所有分支都算出同一种类型的值，例如两边都是整数或两边都是文本。",
            )
        return a


def _literal_type(value: Any) -> str:
    if isinstance(value, bool):
        return "Bool"
    if isinstance(value, int):
        return "Int"
    if isinstance(value, float):
        return "Float"
    return "String"


def new_checker(module: Any = None) -> _Checker:
    """创建一个可跨多次输入复用的类型检查器（REPL 会话用）。"""
    return _Checker(module)


def check(program: N.Program, module: Any = None) -> N.Program:
    """对程序做类型检查（就地写回类型），返回同一棵语法树。"""
    if module is None:
        module = getattr(program, "module", None)
    _Checker(module).check_program(program)
    return program
