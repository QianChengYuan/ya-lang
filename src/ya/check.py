"""阶段 4：类型检查（checker）。

输入：名称解析后的语法树（每个名字已绑定 Sym）
输出：同一棵语法树，每个表达式节点带上 node.ty（Int / Float / Bool / String / Void / Never），
      每个变量声明把最终确定的类型写回 VarDecl.sym.ty。

v0.1 规则（见 docs/SPEC.md）：
- 函数参数与返回值必须写类型；局部变量可推导，也可显式标注；
- 禁止隐式转换：Int 与 Float 不能直接混算，String 不能和数字相加；
- 条件必须是 Bool（E0303）；
- 返回类型与实际算出的值不一致：缺返回值 E0305，多返回值 E0306，类型不同 E0301；
- 函数调用参数个数或类型不对 E0302；类型上没有的方法 E0308；
- 区间 a..=b 只能出现在 for 里（E0307）。
"""

from __future__ import annotations

from typing import Any, Optional

from . import nodes as N
from .diagnostics import CompileError, Diagnostic, Related, Span

CN = {
    "Int": "整数 Int",
    "Float": "小数 Float",
    "Bool": "布尔 Bool",
    "String": "文本 String",
    "Void": "无返回值",
    "Never": "不会返回",
}

# 内建方法：类型 → {方法名: (参数个数, 返回类型)}
METHODS: dict[str, dict[str, tuple[int, str]]] = {
    "Int": {"to_float": (0, "Float"), "to_string": (0, "String")},
    "Float": {"to_int": (0, "Int"), "to_string": (0, "String")},
    "String": {"len": (0, "Int"), "to_int": (0, "Int"), "to_float": (0, "Float"), "to_string": (0, "String")},
    "Bool": {"to_string": (0, "String")},
}

_ARITH = {"+", "-", "*", "/", "%"}
_ORDER = {"<", "<=", ">", ">="}
_EQ = {"==", "!="}


class _Checker:
    def __init__(self) -> None:
        self.ret: str = "Void"          # 当前函数的返回类型
        self.fn_name: str = ""
        self.fn_decl: Any = None

    # ---- 工具 ----

    def fail(self, code: str, message: str, span: Span, hint: str = "",
             related: tuple[Related, ...] = ()) -> None:
        raise CompileError([Diagnostic(code, message, span, hint, related)])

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
        for fn in program.items:
            self._check_fn(fn)

    def _check_fn(self, fn: N.FnDecl) -> None:
        self.ret = fn.ret or "Void"
        self.fn_name = fn.name
        self.fn_decl = fn
        fn.param_types = [p.type_name for p in fn.params]
        body_ty = self._check_block(fn.body, value=fn.ret is not None)

        if fn.ret is None:
            if body_ty not in ("Void", "Never"):
                last = fn.body.items[-1] if fn.body.items else fn
                self.fail(
                    "E0306",
                    f"函数 {fn.name} 没有声明返回类型，函数体却算出了一个{CN[body_ty]}值",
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
                f"函数 {fn.name} 声明了返回 {fn.ret}，但函数体没有算出这个值",
                span,
                f"把函数体的最后一句写成能算出 {fn.ret} 的表达式，或者用 return 提前返回一个值。",
                related,
            )
        if body_ty != fn.ret:
            last = fn.body.items[-1] if fn.body.items else fn
            related = (Related(fn.ret_span, f"函数声明返回 {fn.ret}"),) if fn.ret_span else ()
            self.fail(
                "E0301",
                f"函数 {fn.name} 声明返回 {fn.ret}，函数体算出的却是 {body_ty}",
                last.span,
                f"把函数体的结果改成 {fn.ret}；如果是想改变返回类型，就改函数头的 -> {fn.ret}。",
                related,
            )

    # ---- 语句 / 块 ----

    def _check_block(self, block: N.Block, value: bool = False) -> str:
        """检查代码块，返回块作为表达式的类型（最后一项的类型；空块为 Void）。"""
        last_ty = "Void"
        items = block.items
        for i, stmt in enumerate(items):
            is_last = i == len(items) - 1
            last_ty = self._check_stmt(stmt, is_last=is_last, value=value)
        return last_ty

    def _check_stmt(self, node: Any, is_last: bool, value: bool) -> str:
        if isinstance(node, N.VarDecl):
            self._check_var_decl(node)
            return "Void"
        if isinstance(node, N.Assign):
            self._check_assign(node)
            return "Void"
        if isinstance(node, N.ReturnStmt):
            self._check_return(node)
            return "Never"
        if isinstance(node, N.WhileStmt):
            self._check_cond(node.cond, "while")
            self._check_block(node.body, value=False)
            return "Void"
        if isinstance(node, N.ForRangeStmt):
            self._check_for(node)
            return "Void"
        if isinstance(node, N.ExprStmt):
            return self.type_of(node.expr, need_value=(is_last and value))
        if isinstance(node, N.Block):
            return self._check_block(node, value=value)
        raise AssertionError(f"未处理的语句节点：{type(node).__name__}")

    def _check_var_decl(self, node: N.VarDecl) -> None:
        sym = node.sym
        vt = self.type_of(node.value)
        if vt == "Void":
            self.fail("E0301", f"等号右边没有产生值，不能用它来给 {node.name} 初始化", node.value.span,
                      "print(...) 这类调用只有输出、没有结果；把声明和输出分开写。")
        if vt == "Never":
            vt = "Void"
            self.fail("E0301", f"等号右边的表达式不会算出值，不能用来给 {node.name} 初始化",
                      node.value.span, "换一个能算出结果的表达式。")
        if node.annotation is not None:
            if vt != node.annotation:
                self.fail(
                    "E0301",
                    f"{node.name} 标注为 {node.annotation}，但等号右边是 {vt}",
                    node.value.span,
                    f"把右边的值改成 {node.annotation}，或把标注改成 : {vt}，"
                    "也可以显式转换（例如 .to_float()）。",
                    (Related(node.annotation_span, f"这里写的是 {node.annotation}"),),
                )
            final = node.annotation
        else:
            final = vt
        sym.ty = final
        node.ty = "Void"

    def _check_assign(self, node: N.Assign) -> None:
        sym = node.target.sym
        vt = self.type_of(node.value, expected=sym.ty)
        if vt != sym.ty:
            self.fail(
                "E0301",
                f"{node.target.name} 是 {sym.ty}，不能把 {vt} 赋给它",
                node.value.span,
                f"把右边的值改成 {sym.ty}；芽语言不做隐式转换。",
                (Related(sym.span, f"{node.target.name} 的类型是 {sym.ty}"),),
            )
        node.ty = "Void"

    def _check_return(self, node: N.ReturnStmt) -> None:
        if node.value is None:
            if self.ret != "Void":
                self.fail(
                    "E0301",
                    f"函数 {self.fn_name} 声明了返回 {self.ret}，return 后面要跟一个 {self.ret} 值",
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
        if vt != self.ret:
            related = (Related(self.fn_decl.ret_span, f"函数声明返回 {self.ret}"),) if self.fn_decl.ret_span else ()
            self.fail(
                "E0301",
                f"函数 {self.fn_name} 声明返回 {self.ret}，这里 return 的是 {vt}",
                node.value.span,
                f"把返回值改成 {self.ret}，或修改函数声明的返回类型。",
                related,
            )

    def _check_cond(self, node: Any, what: str) -> None:
        t = self.type_of(node)
        if t != "Bool":
            self.fail(
                "E0303",
                f"{what} 的条件必须是 Bool，这里却是 {t}",
                node.span,
                "用一个比较式当条件，例如 n > 0 或 flag == true。",
            )

    def _check_for(self, node: N.ForRangeStmt) -> None:
        rng = node.iterable
        for side, label in ((rng.start, "起点"), (rng.end, "终点")):
            t = self.type_of(side)
            if t != "Int":
                self.fail("E0301", f"区间的{label}必须是 Int，这里却是 {t}", side.span,
                          "for 的区间只能数整数，例如 for i in 1..=10。")
        sym = node.var.sym
        sym.ty = "Int"
        self._check_block(node.body, value=False)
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
            return node.sym.ty
        if isinstance(node, N.Unary):
            return self._check_unary(node)
        if isinstance(node, N.Binary):
            return self._check_binary(node)
        if isinstance(node, N.RangeExpr):
            self.fail("E0307", "区间 a..=b 只能直接写在 for 循环里", node.span,
                      "写成 for i in 1..=10 { ... } 的形式；区间不能存进变量或当普通值用。")
        if isinstance(node, N.Call):
            return self._check_call(node)
        if isinstance(node, N.MethodCall):
            return self._check_method(node)
        if isinstance(node, N.IfExpr):
            return self._check_if(node, need_value)
        raise AssertionError(f"未处理的表达式节点：{type(node).__name__}")

    def _check_unary(self, node: N.Unary) -> str:
        t = self.type_of(node.operand)
        if node.op == "-":
            if t in ("Int", "Float"):
                return t
            self.fail("E0301", f"负号 - 只能作用在 Int 或 Float 上，不能用在 {t} 上", node.span,
                      "把 - 用在数字前面；文本取反没有意义。")
        if node.op == "not":
            if t == "Bool":
                return "Bool"
            self.fail("E0301", f"not 只能作用在 Bool 上，不能用在 {t} 上", node.span,
                      "not 只能写成 not flag 或 not (a > b) 这样的形式。")
        raise AssertionError(node.op)

    def _check_binary(self, node: N.Binary) -> str:
        op = node.op
        lt = self.type_of(node.left)
        rt = self.type_of(node.right)

        if op in ("and", "or"):
            for side, t in ((node.left, lt), (node.right, rt)):
                if t != "Bool":
                    self.fail("E0301", f"{op} 的两边都必须是 Bool，这里出现了 {t}", side.span,
                              f"{op} 用来连接两个布尔条件，例如 a > 0 {op} b > 0。")
            return "Bool"

        if op in _ARITH:
            return self._check_arith(node, op, lt, rt)

        if op in _ORDER:
            if lt != rt:
                self.fail("E0301", f"{lt} 和 {rt} 不能直接比较大小", node.span,
                          "比较的两边类型要一致；芽语言不做隐式转换，先把它们变成同一类型。")
            if lt not in ("Int", "Float", "String"):
                self.fail("E0301", f"{lt} 不能用 {op} 比较大小", node.span,
                          f"{lt} 只能用 == 或 != 比较。")
            return "Bool"

        if op in _EQ:
            if lt != rt:
                self.fail("E0301", f"{lt} 和 {rt} 不能直接比较是否相等", node.span,
                          "比较的两边类型要一致；芽语言不做隐式转换，先把它们变成同一类型。")
            return "Bool"

        raise AssertionError(op)

    def _check_arith(self, node: N.Binary, op: str, lt: str, rt: str) -> str:
        if lt != rt:
            self.fail(
                "E0301",
                f"{lt} 和 {rt} 不能直接做 {op} 运算",
                node.span,
                "芽语言不允许隐式转换：把其中一个先转成另一边的类型，"
                "例如整数转小数写 n.to_float()，小数转整数写 x.to_int()。",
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
        if lt == "Bool":
            self.fail("E0301", f"布尔值不支持 {op} 运算", node.span,
                      "布尔值只能做 and、or、not 和 ==、!= 运算。")
        self.fail("E0301", f"{lt} 不支持 {op} 运算", node.span, "检查一下参与运算的值。")
        raise AssertionError("unreachable")

    def _check_call(self, node: N.Call) -> str:
        sym = node.sym
        n_args = len(node.args)
        if sym.arity is not None and n_args != sym.arity:
            if sym.kind == "builtin":
                msg = (f"{node.name}() 需要 {sym.arity} 个参数，这里一个都没给" if n_args == 0
                       else f"{node.name}() 不需要参数，这里却给了 {n_args} 个")
                hint = f"{node.name}() 的用法：写成 {node.name}()，括号里留空。"
                related: tuple[Related, ...] = ()
            else:
                shown = ", ".join(f"第{i + 1}个: {t}" for i, t in enumerate(sym.params)) or "无参数"
                msg = f"函数 {node.name} 需要 {sym.arity} 个参数，这里给了 {n_args} 个"
                hint = f"对照定义 fn {node.name}(...)（{shown}）补全或删掉多余的参数。"
                related = (Related(sym.span, f"函数 {node.name} 在这里定义"),)
            self.fail("E0302", msg, node.name_span, hint, related)

        if sym.kind == "builtin":
            for arg in node.args:
                t = self.type_of(arg)
                if t == "Void":
                    self.fail("E0301", f"{node.name}() 的参数没有产生值，没有东西可以输出", arg.span,
                              "只能把算得出结果的值放进 print，例如变量、数字或文本。")
            return sym.ty

        for i, (arg, want) in enumerate(zip(node.args, sym.params), start=1):
            t = self.type_of(arg, expected=want)
            if t != want:
                self.fail(
                    "E0302",
                    f"调用 {node.name} 时第 {i} 个参数应该是 {want}，这里给的却是 {t}",
                    arg.span,
                    f"把第 {i} 个参数改成 {want}；需要转换就用 .to_float() 或 .to_int() 明确写出。",
                )
        return sym.ty

    def _check_method(self, node: N.MethodCall) -> str:
        recv = self.type_of(node.receiver)
        table = METHODS.get(recv, {})
        info = table.get(node.name)
        if info is None:
            available = "、".join(sorted(table)) if table else "没有可用的方法"
            self.fail("E0308", f"{CN.get(recv, recv)} 上没有名叫 {node.name} 的方法", node.name_span,
                      f"{recv} 上可用的方法有：{available}。")
        arity, ret = info
        if len(node.args) != arity:
            self.fail("E0302", f"方法 {node.name} 需要 {arity} 个参数，这里给了 {len(node.args)} 个",
                      node.name_span, f"写成 值.{node.name}() 的形式，括号里留空。")
        for arg in node.args:
            self.type_of(arg)
        return ret

    def _check_if(self, node: N.IfExpr, need_value: bool) -> str:
        self._check_cond(node.cond, "if")
        then_ty = self._check_block(node.then_block, value=True)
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
        else_ty = self._check_else(branch, need_value)
        return self._merge_branches(then_ty, else_ty, node.span)

    def _check_else(self, branch: Any, need_value: bool) -> str:
        if isinstance(branch, N.Block):
            return self._check_block(branch, value=True)
        # else if
        return self._check_if(branch, need_value)

    def _merge_branches(self, a: str, b: str, span: Span) -> str:
        if a == "Never":
            return b
        if b == "Never":
            return a
        if a != b:
            self.fail(
                "E0301",
                f"if 的两个分支类型不一致：一个算出 {a}，另一个算出 {b}",
                span,
                "让两个分支都算出同一种类型的值，例如两边都是整数或两边都是文本。",
            )
        return a


def check(program: N.Program) -> N.Program:
    """对程序做类型检查（就地写回类型），返回同一棵语法树。"""
    _Checker().check_program(program)
    return program
