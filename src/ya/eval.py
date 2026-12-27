"""阶段 6：后端——树遍历求值器（evaluator）。

输入：类型检查后的语法树（v0.1 直接按语法树求值；降级为 IR 的计划在后续版本落地）
输出：程序运行结果，标准输出写到 out

v0.1 定死的边界语义（对应 docs/SPEC.md 的 Q1、Q6、Q7）：
- Int 是 64 位有符号整数，溢出报 E0702（不回绕）；
- 除数为 0（Int 或 Float）报 E0701；
- and / or 短路：左边已能决定结果时不再计算右边；
- 字符串插值里 {表达式} 的结果转成文本后插入；
- 文本长度按字符数计（len）；Float 转 Int 时向 0 截断；
- 文本转数字失败报 E0703；input() 在输入结束时用尽报 E0704。
"""

from __future__ import annotations

import sys
from typing import Any, Optional, TextIO

from . import nodes as N
from .diagnostics import CompileError, Diagnostic, RuntimeFault, Span
from .resolve import Sym

INT_MIN = -(2 ** 63)
INT_MAX = 2 ** 63 - 1

VOID = object()  # 「没有值」的单例


class _Return(Exception):
    """return 语句的内部控制流信号。"""

    def __init__(self, value: Any) -> None:
        self.value = value


class _Interpreter:
    def __init__(self, out: TextIO, inp: TextIO) -> None:
        self.out = out
        self.inp = inp
        self.env: dict[Sym, Any] = {}
        self.functions: dict[str, Sym] = {}
        self.call_depth = 0

    # ---- 运行时错误 ----

    def fault(self, code: str, message: str, span: Span, hint: str = "") -> None:
        raise RuntimeFault(Diagnostic(code, message, span, hint))

    # ---- 入口 ----

    def run_program(self, program: N.Program) -> None:
        for fn in program.items:
            if getattr(fn, "sym", None) is not None:
                self.functions[fn.name] = fn.sym
        main_sym = self.functions.get("main")
        if main_sym is None:
            raise CompileError([Diagnostic(
                "E0401", "程序里找不到入口函数 main",
                Span(1, 1, 1),
                "在文件里写一个 fn main() { ... }，程序会从这里开始运行。",
            )])
        if len(main_sym.decl.params) != 0:
            raise CompileError([Diagnostic(
                "E0302", f"入口函数 main 不能有参数，这里却写了 {len(main_sym.decl.params)} 个",
                main_sym.span,
                "把 main 写成 fn main() { ... } 的形式；需要读输入可以用 input()。",
            )])
        self._call(main_sym, [], Span(1, 1, 1))

    def _call(self, sym: Sym, args: list[Any], span: Span) -> Any:
        self.call_depth += 1
        if self.call_depth > 1000:
            self.fault("E0702", "函数调用的层数太深了（超过 1000 层），可能是无限递归",
                       span, "检查递归函数有没有写出会结束的条件。")
        fn: N.FnDecl = sym.decl
        saved = self.env
        frame: dict[Sym, Any] = {}
        for p, v in zip(fn.params, args):
            frame[p.sym] = v
        self.env = frame
        try:
            result = self._eval_block(fn.body, new_frame=False)
        except _Return as ret:
            result = ret.value if ret.value is not None else VOID
        finally:
            self.env = saved
            self.call_depth -= 1
        return VOID if result is VOID else result

    # ---- 语句 ----

    def _eval_block(self, block: N.Block, new_frame: bool = True) -> Any:
        # 环境以 Sym 对象为键：不同作用域里同名的变量是不同的 Sym，天然支持遮蔽；
        # 块内给外层变量赋值（var）会直接改到外层的 Sym，效果与源码一致。
        result: Any = VOID
        items = block.items
        for i, item in enumerate(items):
            is_last = i == len(items) - 1
            if isinstance(item, N.ExprStmt):
                value = self._eval_expr(item.expr)
                result = value if is_last else VOID
            else:
                self._eval_stmt(item)
                result = VOID
        return result

    def _eval_stmt(self, node: Any) -> None:
        if isinstance(node, N.VarDecl):
            self.env[node.sym] = self._eval_expr(node.value)
            return
        if isinstance(node, N.Assign):
            self.env[node.target.sym] = self._eval_expr(node.value)
            return
        if isinstance(node, N.ReturnStmt):
            val = self._eval_expr(node.value) if node.value is not None else VOID
            raise _Return(val)
        if isinstance(node, N.WhileStmt):
            while self._truth(self._eval_expr(node.cond)):
                try:
                    self._eval_block(node.body)
                except _Return:
                    raise
            return
        if isinstance(node, N.ForRangeStmt):
            rng: N.RangeExpr = node.iterable
            start = self._eval_expr(rng.start)
            end = self._eval_expr(rng.end)
            if end == INT_MAX and start <= end:
                self.fault("E0702", "for 的区间终点是 Int 的最大值，无法再多算一次", rng.span,
                           "把终点改小一点；要数到最大值可以先数到 最大值 - 1 再单独处理最后一步。")
            for v in range(start, end + 1):
                self.env[node.var.sym] = v
                self._eval_block(node.body, new_frame=False)
            return
        if isinstance(node, N.Block):
            self._eval_block(node)
            return
        if isinstance(node, N.ExprStmt):
            self._eval_expr(node.expr)
            return
        raise AssertionError(f"未处理的语句节点：{type(node).__name__}")

    # ---- 表达式 ----

    def _eval_expr(self, node: N.Node) -> Any:
        if isinstance(node, N.IntLit):
            return node.value
        if isinstance(node, N.FloatLit):
            return node.value
        if isinstance(node, N.BoolLit):
            return node.value
        if isinstance(node, N.StringLit):
            return self._eval_string(node)
        if isinstance(node, N.VarRef):
            return self.env[node.sym]
        if isinstance(node, N.Unary):
            return self._eval_unary(node)
        if isinstance(node, N.Binary):
            return self._eval_binary(node)
        if isinstance(node, N.Call):
            return self._eval_call(node)
        if isinstance(node, N.MethodCall):
            return self._eval_method(node)
        if isinstance(node, N.IfExpr):
            if self._truth(self._eval_expr(node.cond)):
                return self._eval_block(node.then_block)
            branch = node.else_branch
            if branch is None:
                return VOID
            if isinstance(branch, N.Block):
                return self._eval_block(branch)
            return self._eval_expr(branch)
        raise AssertionError(f"未处理的表达式节点：{type(node).__name__}")

    def _truth(self, value: Any) -> bool:
        return bool(value)

    def _eval_string(self, node: N.StringLit) -> str:
        chunks: list[str] = []
        for part in node.parts:
            if part[0] == "text":
                chunks.append(part[1])
            else:
                value = self._eval_expr(part[1])
                if value is VOID:
                    self.fault("E0301", "字符串插值里的表达式没有算出值", part[2],
                               "插值里要写一个能算出结果的表达式。")
                chunks.append(self._to_text(value))
        return "".join(chunks)

    def _to_text(self, value: Any) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, str):
            return value
        if isinstance(value, float):
            if value == int(value) and abs(value) < 1e16:
                return f"{value:.1f}"
            return repr(value)
        return str(value)

    def _eval_unary(self, node: N.Unary) -> Any:
        if node.op == "-":
            v = self._eval_expr(node.operand)
            if isinstance(v, int) and not isinstance(v, bool) and v == INT_MIN:
                self._overflow(node.span, "取负")
            return -v
        if node.op == "not":
            return not self._truth(self._eval_expr(node.operand))
        raise AssertionError(node.op)

    def _overflow(self, span: Span, what: str) -> None:
        self.fault(
            "E0702", f"整数运算溢出：{what}的结果超出了 Int 的范围",
            span,
            "Int 是 64 位有符号整数（约 -9.2e18 到 9.2e18）；缩小数值，或者改用 Float（小数）。",
        )

    def _check_range(self, value: int, span: Span, what: str) -> int:
        if value < INT_MIN or value > INT_MAX:
            self._overflow(span, what)
        return value

    def _eval_binary(self, node: N.Binary) -> Any:
        op = node.op
        # 短路运算
        if op == "and":
            left = self._eval_expr(node.left)
            if not left:
                return False
            return bool(self._eval_expr(node.right))
        if op == "or":
            left = self._eval_expr(node.left)
            if left:
                return True
            return bool(self._eval_expr(node.right))

        left = self._eval_expr(node.left)
        right = self._eval_expr(node.right)

        if op == "+":
            if isinstance(left, str):
                return left + right
            if isinstance(left, float):
                return left + right
            return self._check_range(left + right, node.span, "加法")
        if op == "-":
            if isinstance(left, float):
                return left - right
            return self._check_range(left - right, node.span, "减法")
        if op == "*":
            if isinstance(left, float):
                return left * right
            return self._check_range(left * right, node.span, "乘法")
        if op == "/":
            if right == 0 or right == 0.0:
                self.fault("E0701", "除数不能为 0", node.span,
                           "在做除法前先检查除数是不是 0，例如用 if b == 0 { ... } 单独处理。")
            if isinstance(left, float):
                return left / right
            q = abs(left) // abs(right)
            if (left < 0) != (right < 0):
                q = -q
            return self._check_range(q, node.span, "除法")
        if op == "%":
            if right == 0:
                self.fault("E0701", "除数不能为 0，取余也一样", node.span,
                           "做取余前先检查除数是不是 0。")
            r = abs(left) % abs(right)
            if left < 0:
                r = -r
            return r
        if op == "<":
            return left < right
        if op == "<=":
            return left <= right
        if op == ">":
            return left > right
        if op == ">=":
            return left >= right
        if op == "==":
            return left == right
        if op == "!=":
            return left != right
        raise AssertionError(op)

    def _eval_call(self, node: N.Call) -> Any:
        sym: Sym = node.sym
        args = [self._eval_expr(a) for a in node.args]
        if sym.kind == "builtin":
            if sym.name == "print":
                text = " ".join(self._to_text(a) for a in args)
                self.out.write(text + "\n")
                return VOID
            if sym.name == "input":
                line = self.inp.readline()
                if line == "":
                    self.fault("E0704", "程序在等待输入，但输入已经结束了", node.span,
                               "确认运行时提供了足够的输入，或者用重定向把输入文件传给 ya run。")
                return line.rstrip("\r\n")
            raise AssertionError(sym.name)
        return self._call(sym, args, node.span)

    def _eval_method(self, node: N.MethodCall) -> Any:
        recv = self._eval_expr(node.receiver)
        name = node.name
        span = node.name_span
        if name == "to_string":
            return self._to_text(recv)
        if isinstance(recv, bool):
            raise AssertionError(name)
        if name == "to_float":
            if isinstance(recv, int):
                return float(recv)
            # String → Float
            text = recv.strip()
            try:
                return float(text)
            except ValueError:
                self.fault("E0703", f"没法把文本「{recv}」转成小数 Float", span,
                           '确认文本里写的是一个数，例如 "3.14".to_float()；空文本和带字母的文本都转不了。')
        if name == "to_int":
            if isinstance(recv, float):
                return int(recv)  # 向 0 截断
            text = recv.strip()
            body = text[1:] if text[:1] in "+-" else text
            if not body.isdigit() or not body.isascii():
                self.fault("E0703", f"没法把文本「{recv}」转成整数 Int", span,
                           '确认文本里写的是一个整数，例如 "42".to_int()；带小数点或字母都转不了。')
            value = int(text)
            if value < INT_MIN or value > INT_MAX:
                self.fault("E0703", f"文本「{recv}」超出了 Int 的范围", span,
                           "Int 是 64 位有符号整数，换一个小一点的数。")
            return value
        if name == "len":
            return len(recv)
        raise AssertionError(name)


def evaluate(program: N.Program, out: Optional[TextIO] = None, inp: Optional[TextIO] = None) -> Any:
    """执行类型检查后的程序（调用 main），返回 main 的返回值或 None。"""
    interp = _Interpreter(out if out is not None else sys.stdout, inp if inp is not None else sys.stdin)
    interp.run_program(program)
    return None
