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
from .modules import Session, TypeInfo
from .types import (
    BUILTIN_GENERICS, BUILTIN_SCALARS, GENERIC_ARITY,
    human, instantiate, is_list, list_elem, make_generic, split_generic,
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
}

_ARITH = {"+", "-", "*", "/", "%"}
_ORDER = {"<", "<=", ">", ">="}
_EQ = {"==", "!="}


def _canonical_type(module: Any, text: str, span: Span, fail) -> str:
    """把源码里写的类型名解析为 canonical 字符串（含泛型参数与跨模块限定）。"""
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
        return make_generic(base, [_canonical_type(module, a, span, fail) for a in args])
    ti = Session.lookup_type(module, base) if module is not None else None
    if ti is None:
        fail("E0304", f"未知的类型名「{base}」", span,
             "可用的类型：Int、Float、Bool、String，List<T>、Option<T>、Result<T,E>，"
             "以及本文件声明或 use 导入的类型。")
    if args:
        fail("E0302", f"类型 {base} 是自己声明的类型，不带泛型参数", span,
             f"直接写 {base}，不要加 <...>。")
    return Session.qualify(module, ti)


class _Checker:
    def __init__(self, module: Any = None) -> None:
        self.module = module
        self.ret: str = "Void"          # 当前函数的返回类型
        self.fn_name: str = ""
        self.fn_decl: Any = None
        self.in_function: bool = False
        self.errors: list[Diagnostic] = []
        self.loop_depth = 0

    # ---- 工具 ----

    def fail(self, code: str, message: str, span: Span, hint: str = "",
             related: tuple[Related, ...] = ()) -> None:
        raise CompileError([Diagnostic(code, message, span, hint, related)])

    def decl_type(self, text: str, span: Span) -> str:
        return _canonical_type(self.module, text, span, self.fail)

    def owner_type(self, ti: TypeInfo, text: str, span: Span) -> str:
        """解析声明在 ti 所属模块里的类型文本。"""
        return _canonical_type(ti.module, text, span, self.fail)

    def record_fields(self, ti: TypeInfo) -> dict[str, str]:
        return {f[0]: self.adapt(self.owner_type(ti, f[2], f[3]), ti.module)
                for f in ti.fields}

    def enum_variants(self, ty: str, span: Span) -> Optional[dict[str, list[str]]]:
        """返回枚举的 {构造器名: [字段类型]}；非枚举返回 None。"""
        base, args = split_generic(ty)
        if base == "Option" and len(args) == 1:
            return {"Some": [args[0]], "None": []}
        if base == "Result" and len(args) == 2:
            return {"Ok": [args[0]], "Err": [args[1]]}
        ti = Session.lookup_type(self.module, base) if self.module is not None else None
        if ti is not None and ti.kind == "enum":
            return {
                v.name: [self.adapt(self.owner_type(ti, f[2], f[3]), ti.module)
                         for f in v.fields]
                for v in ti.variants
            }
        return None

    def _type_key(self, ty: str) -> Any:
        """跨模块比较类型用的身份键：同一 TypeInfo 在不同模块里的名字不同但身份相同。"""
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
        for item in program.items:
            if isinstance(item, N.FnDecl) and not getattr(item, "has_error", False):
                try:
                    self._check_fn(item)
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
        for f in td.fields:
            self.decl_type(f[2], f[3])
        for v in td.variants:
            for f in v.fields:
                self.decl_type(f[2], f[3])

    def _check_fn(self, fn: N.FnDecl) -> None:
        self.ret = fn.ret or "Void"
        self.fn_name = fn.name
        self.fn_decl = fn
        self.in_function = True
        params: list[str] = []
        for i, p in enumerate(fn.params):
            canonical = self.decl_type(p.type_name, p.type_span)
            p.type_name = canonical
            p.sym.ty = canonical
            params.append(canonical)
        fn.param_types = params
        fn.sym.params = params
        fn.sym.ty = self.ret
        if fn.ret is not None:
            fn.ret = self.decl_type(fn.ret, fn.ret_span)
            fn.sym.ty = fn.ret
            self.ret = fn.ret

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
        if isinstance(node, N.VarDecl):
            self._check_var_decl(node)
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
        sym = node.target.sym
        if sym is None or sym.ty is None:
            self.type_of(node.value)
            return
        vt = self.type_of(node.value, expected=sym.ty)
        if not self.same_type(vt, sym.ty):
            self.fail(
                "E0301",
                f"{node.target.name} 是 {human(sym.ty)}，不能把 {human(vt)} 赋给它",
                node.value.span,
                f"把右边的值改成 {sym.ty}；芽语言不做隐式转换。",
                (Related(sym.span, f"{node.target.name} 的类型是 {sym.ty}"),),
            )
        node.ty = "Void"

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
            if not is_list(t):
                self.fail("E0301", f"for 只能遍历区间或列表，这里却是 {human(t)}", iterable.span,
                          "写成 for i in 1..=10 { ... } 或 for x in 列表 { ... } 的形式。")
            sym.ty = list_elem(t)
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
            if node.sym is None:
                return "Error"
            if node.sym.kind == "ctor":
                return (Session.qualify(self.module, node.sym.owner)
                        if node.sym.owner is not None else (node.sym.ty or "Error"))
            return node.sym.ty or "Error"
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
            return self._check_call(node)
        if isinstance(node, N.MethodCall):
            return self._check_method(node)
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

        if op in _ARITH:
            return self._check_arith(node, op, lt, rt)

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
            got = self.type_of(node.args[0], expected=inner_want)
            if not self.same_type(got, inner_want):
                self.fail("E0301", f"{ctor} 里应该是 {human(inner_want)}，这里却是 {human(got)}",
                          node.args[0].span, f"把值改成 {inner_want}，或修改 Result 的类型标注。")
            return expected
        raise AssertionError(ctor)

    def _check_list(self, node: N.ListLit, expected: Optional[str]) -> str:
        want = self._expected_generic(expected, "List")
        elem_want = want[0] if want else None
        if not node.items:
            if elem_want is None:
                self.fail("E0309", "空列表的元素类型无法推导，需要显式标注", node.span,
                          "写成 let xs: List<Int> = [] 这样的形式，给变量或参数标注元素类型。")
            return make_generic("List", [elem_want])
        first = self.type_of(node.items[0], expected=elem_want)
        if elem_want is not None and not self.same_type(first, elem_want):
            self.fail("E0301", f"列表标注的元素类型是 {human(elem_want)}，第一个元素却是 {human(first)}",
                      node.items[0].span, f"把元素改成 {elem_want}，或修改列表的类型标注。")
        for item in node.items[1:]:
            t = self.type_of(item, expected=first)
            if not self.same_type(t, first):
                self.fail("E0310", f"列表元素类型不一致：前面是 {human(first)}，这里是 {human(t)}",
                          item.span,
                          "同一个列表里的元素必须类型一致；芽语言不做隐式转换，先统一类型再放进列表。")
        return make_generic("List", [first])

    def _check_match(self, node: N.MatchExpr, expected: Optional[str], need_value: bool) -> str:
        st = self.type_of(node.scrutinee)
        if st == "Error":
            return "Error"
        variants = self.enum_variants(st, node.scrutinee.span)
        value_match = st in ("Int", "Float", "String", "Bool")
        if variants is None and not value_match:
            self.fail("E0503", f"match 目前只支持枚举、Option、Result、Int、Float、String、Bool，这里却是 {human(st)}",
                      node.scrutinee.span,
                      "对枚举/Option/Result 写构造器分支，或对 String、Int、Float、Bool 写字面量分支并补 _ 兜底。")
        covered: set[str] = set()
        covered_literals: set[tuple[str, Any]] = set()
        wildcard = False
        branch_expected = expected
        result = "Never"
        for i, arm in enumerate(node.arms):
            is_last = i == len(node.arms) - 1
            if arm.pattern_name == "_" and arm.pattern_kind != "literal":
                if not is_last:
                    self.fail("E0502", "match 的 _ 通配分支必须放在最后", arm.pattern_span,
                              "把 _ => ... 挪到所有分支的末尾，后面的分支永远不会被执行。")
                if arm.bindings:
                    self.fail("E0502", "_ 通配分支不能绑定字段", arm.pattern_span,
                              "写 _ => ...；要取出字段就写具体的构造器名。")
                wildcard = True
            elif arm.pattern_kind == "literal":
                if variants is not None:
                    self.fail("E0312", f"不能用字面量「{arm.pattern_name}」匹配枚举类型 {human(st)}",
                              arm.pattern_span, "枚举请写具体的分支名，例如 Circle(r) => ... 或 _ => ...。")
                lit_ty = _literal_type(arm.literal)
                if not self.same_type(lit_ty, st):
                    self.fail("E0312", f"字面量模式是 {human(lit_ty)}，而被匹配的是 {human(st)}",
                              arm.pattern_span, f"把模式改成 {human(st)} 字面量，或改成对应的变量类型。")
                key = (lit_ty, arm.literal)
                if key in covered_literals:
                    self.fail("E0502", f"字面量分支「{arm.pattern_name}」重复了，后面的永远走不到",
                              arm.pattern_span, "每个字面量只写一次；其余情况用 _ 分支兜底。")
                covered_literals.add(key)
            else:
                if variants is None:
                    self.fail("E0312", f"{human(st)} 值不能用构造器模式「{arm.pattern_name}」匹配",
                              arm.pattern_span, f"写 {st} 对应的字面量模式（如 1 => ...、\"文本\" => ...），或写 _ => ...。")
                if arm.pattern_name not in variants:
                    names = "、".join(sorted(variants))
                    self.fail("E0312", f"模式「{arm.pattern_name}」不属于被匹配的枚举类型 {human(st)}",
                              arm.pattern_span,
                              f"这个类型可用的构造器是：{names}。")
                if arm.pattern_name in covered:
                    self.fail("E0502", f"分支「{arm.pattern_name}」重复了，后面的永远走不到",
                              arm.pattern_span,
                              "每个构造器只写一次；想兜底请在最后写一个 _ 分支。")
                covered.add(arm.pattern_name)
                field_types = variants[arm.pattern_name]
                if len(arm.bindings) != len(field_types):
                    shown = (f"{arm.pattern_name}(" + ", ".join(f"v{j + 1}" for j in range(len(field_types))) + ")"
                             if field_types else arm.pattern_name)
                    self.fail("E0302",
                              f"模式「{arm.pattern_name}」有 {len(field_types)} 个字段，这里却绑定了 {len(arm.bindings)} 个名字",
                              arm.pattern_span,
                              f"写成 {shown} => ... 来取出全部字段。")
                for b, ft in zip(arm.bindings, field_types):
                    b.sym.ty = ft
            body_ty = self.type_of(arm.body, expected=branch_expected,
                                   need_value=need_value)
            if branch_expected is None and body_ty not in ("Void", "Never"):
                branch_expected = body_ty
            result = self._merge_branches(result, body_ty, arm.span, "match")
        if variants is not None and not wildcard and len(covered) < len(variants):
            missing = "、".join(sorted(set(variants) - covered))
            self.fail("E0501", f"match 没有覆盖所有情况，还少了：{missing}", node.span,
                      f"补上 {missing} 分支，或在最后写一个 _ => ... 兜底。")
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

    def _check_call(self, node: N.Call) -> str:
        return self._check_invocation(node.sym, node.name, node.name_span,
                                      node.args, node.span)

    def _check_invocation(self, sym, name: str, name_span: Span,
                          args: list[N.Node], span: Span) -> str:
        if sym is None or sym.ty is None:
            for arg in args:
                self.type_of(arg)
            return "Error"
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
            want = ([self.adapt(self.owner_type(ti, p, sym.span), ti.module)
                     for p in sym.params]
                    if ti is not None else sym.params)
            ret = (Session.qualify(self.module, ti) if ti is not None else sym.ty)
            for i, (arg, expected) in enumerate(zip(args, want), start=1):
                t = self.type_of(arg, expected=expected)
                if not self.same_type(t, expected):
                    self.fail("E0301",
                              f"构造器「{name}」第 {i} 个字段应该是 {human(expected)}，这里却是 {human(t)}",
                              arg.span, f"把参数改成 {expected}。")
            return ret

        origin = getattr(sym.decl, "module", None)
        params = [self.adapt(p, origin) for p in sym.params]
        for i, (arg, want) in enumerate(zip(args, params), start=1):
            t = self.type_of(arg, expected=want)
            if not self.same_type(t, want):
                self.fail(
                    "E0302",
                    f"调用 {name} 时第 {i} 个参数应该是 {human(want)}，这里给的却是 {human(t)}",
                    arg.span,
                    f"把第 {i} 个参数改成 {want}；需要转换就用 .to_float() 或 .to_int() 明确写出。",
                )
        return self.adapt(sym.ty, origin)

    def _check_method(self, node: N.MethodCall) -> str:
        if getattr(node, "sym", None) is not None:
            return self._check_invocation(node.sym, node.name, node.name_span,
                                          node.args, node.span)
        recv = self.type_of(node.receiver)
        if recv == "Error":
            return "Error"
        if is_list(recv):
            elem = list_elem(recv)
            info = LIST_METHODS.get(node.name)
            if info is None:
                self.fail("E0308", f"{human(recv)} 上没有名叫 {node.name} 的方法", node.name_span,
                          "列表可用的方法有：" + "、".join(sorted(LIST_METHODS)) + "。")
            want_args, ret = info
            if len(node.args) != len(want_args):
                self.fail("E0302", f"方法 {node.name} 需要 {len(want_args)} 个参数，这里给了 {len(node.args)} 个",
                          node.name_span, f"写成 列表.{node.name}({', '.join(want_args)}) 的形式。")
            for arg, want in zip(node.args, want_args):
                t = self.type_of(arg)
                expected = elem if want == "$ELEM" else want
                if not self.same_type(t, expected):
                    self.fail("E0301", f"方法 {node.name} 的参数应该是 {human(expected)}，这里却是 {human(t)}",
                              arg.span, f"把参数改成 {expected}。")
            return elem if ret == "$ELEM" else ret

        table = METHODS.get(recv, {})
        info = table.get(node.name)
        if info is None:
            available = "、".join(sorted(table)) if table else "没有可用的方法"
            self.fail("E0308", f"{human(recv)} 上没有名叫 {node.name} 的方法", node.name_span,
                      f"{recv} 上可用的方法有：{available}。")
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

    def _check_record_lit(self, node: N.RecordLit) -> str:
        ti = node.type_info
        if ti is None or ti.kind != "record":
            self.fail("E0304", f"未知的记录类型「{node.type_name}」", node.name_span,
                      "用 type 名字 = { 字段: 类型, ... } 声明记录后再构造。")
        fields = self.record_fields(ti)
        provided: dict[str, tuple[Span, N.Node]] = {}
        for fname, fspan, value in node.fields:
            if fname not in fields:
                self.fail("E0311", f"类型 {ti.name} 上没有名叫「{fname}」的字段", fspan,
                          f"可用的字段有：{'、'.join(sorted(fields))}。")
            if fname in provided:
                self.fail("E0402", f"字段「{fname}」重复写了", fspan,
                          "每个字段只写一次。")
            provided[fname] = (fspan, value)
        missing = [f for f in fields if f not in provided]
        if missing:
            self.fail("E0302", f"构造记录 {node.type_name} 时缺少字段：{'、'.join(missing)}",
                      node.name_span,
                      f"写成 {node.type_name}(" +
                      ", ".join(f"{f}: 值" for f in fields) + ") 的形式。")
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
        base, _ = split_generic(recv_ty)
        ti = Session.lookup_type(self.module, base) if self.module is not None else None
        if ti is None or ti.kind != "record":
            self.fail("E0301", f"with 记录更新只能用在记录类型上，这里却是 {human(recv_ty)}",
                      node.base.span, "先用 type 名字 = { 字段: 类型, ... } 声明记录类型。")
        fields = self.record_fields(ti)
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
        base, _ = split_generic(recv)
        ti = Session.lookup_type(self.module, base) if self.module is not None else None
        if ti is None or ti.kind != "record":
            self.fail("E0311", f"{human(recv)} 上没有字段「{node.name}」", node.name_span,
                      "只有记录类型能用 .字段名 访问字段；枚举用 match 取出内容。")
        fields = self.record_fields(ti)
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