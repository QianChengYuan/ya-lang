"""阶段 6：后端——树遍历求值器（evaluator）。

输入：类型检查后的语法树（降级为 IR 的计划在后续版本落地）
输出：程序运行结果，标准输出写到 out

v0.1 定死的边界语义（对应 docs/SPEC.md 的 Q1、Q6、Q7）：
- Int 是 64 位有符号整数，溢出报 E0702（不回绕）；
- 除数为 0（Int 或 Float）报 E0701；
- and / or 短路：左边已能决定结果时不再计算右边；
- 字符串插值里 {表达式} 的结果转成文本后插入；
- 文本长度按字符数计（len）；Float 转 Int 时向 0 截断；
- 文本转数字失败报 E0703；input() 在输入结束时用尽报 E0704。

v0.2 新增：
- 列表是可增长的 Python list（let 绑定不可变 ≠ 列表内容不可变）；
- 枚举值 EnumValue、记录值 RecordValue，match 按分支取字段；
- 列表下标越界（含负数）报 E0705；半开区间 a..b 不含终点。
"""

from __future__ import annotations

import random
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, TextIO

from . import nodes as N
from .diagnostics import CompileError, Diagnostic, RuntimeFault, Span
from .resolve import Sym

INT_MIN = -(2 ** 63)
INT_MAX = 2 ** 63 - 1

VOID = object()  # 「没有值」的单例


@dataclass(frozen=True)
class EnumValue:
    """一个枚举构造出来的值：Option / Result / 用户枚举。"""

    type_name: str
    variant: str
    fields: tuple[Any, ...] = ()


@dataclass
class RecordValue:
    """一个记录值。"""

    type_name: str
    fields: dict[str, Any] = field(default_factory=dict)


class _Return(Exception):
    """return 语句（以及 ? 提前传播）的内部控制流信号。"""

    def __init__(self, value: Any) -> None:
        self.value = value


class _Break(Exception):
    """跳出最内层循环的内部信号。"""


class _Continue(Exception):
    """跳到最内层循环下一次迭代的内部信号。"""


class _Interpreter:
    def __init__(self, out: TextIO, inp: TextIO) -> None:
        self.out = out
        self.inp = inp
        self.globals: dict[Sym, Any] = {}
        self.env: dict[Sym, Any] = self.globals
        self.functions: dict[str, Sym] = {}
        self.call_depth = 0

    # ---- 运行时错误 ----

    def fault(self, code: str, message: str, span: Span, hint: str = "",
              node: Any = None) -> None:
        mod = getattr(node, "module", None) if node is not None else None
        diag = Diagnostic(code, message, span, hint,
                          path=getattr(mod, "display", ""),
                          source=getattr(mod, "source", ""))
        raise RuntimeFault(diag)

    # ---- 入口 ----

    def run_program(self, program: N.Program) -> None:
        for fn in program.items:
            if isinstance(fn, N.FnDecl) and getattr(fn, "sym", None) is not None:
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

    def run_item(self, item: Any) -> Any:
        """REPL 模式：执行单个顶层条目，表达式语句返回它的值。"""
        if isinstance(item, N.FnDecl):
            if getattr(item, "sym", None) is not None:
                self.functions[item.name] = item.sym
            return VOID
        if isinstance(item, (N.TypeDecl, N.UseDecl)):
            return VOID
        if isinstance(item, N.ExprStmt):
            return self._eval_expr(item.expr)
        if isinstance(item, N.Block):
            return self._eval_block(item)
        self._eval_stmt(item)
        return VOID

    def format_value(self, value: Any) -> str:
        """REPL 展示值：文本带引号，其余与 print 的写法一致。"""
        return self._to_text(value, quote=True)

    def _load(self, sym: Sym) -> Any:
        if sym in self.env:
            return self.env[sym]
        return self.globals[sym]

    def _store(self, sym: Sym, value: Any) -> None:
        if sym in self.env:
            self.env[sym] = value
        elif sym in self.globals:
            self.globals[sym] = value
        else:
            self.env[sym] = value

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
            self._store(node.target.sym, self._eval_expr(node.value))
            return
        if isinstance(node, N.ReturnStmt):
            val = self._eval_expr(node.value) if node.value is not None else VOID
            raise _Return(val)
        if isinstance(node, N.BreakStmt):
            raise _Break()
        if isinstance(node, N.ContinueStmt):
            raise _Continue()
        if isinstance(node, N.WhileStmt):
            while self._truth(self._eval_expr(node.cond)):
                try:
                    self._eval_block(node.body)
                except _Break:
                    break
                except _Continue:
                    continue
            return
        if isinstance(node, N.ForRangeStmt):
            iterable = node.iterable
            if isinstance(iterable, N.RangeExpr):
                start = self._eval_expr(iterable.start)
                end = self._eval_expr(iterable.end)
                if iterable.inclusive:
                    if end == INT_MAX and start <= end:
                        self.fault("E0702", "for 的区间终点是 Int 的最大值，无法再多算一次",
                                   iterable.span,
                                   "把终点改小一点；要数到最大值可以先数到 最大值 - 1 再单独处理最后一步。",
                                   iterable)
                    values = range(start, end + 1)
                else:
                    values = range(start, end)
            else:
                values = list(self._eval_expr(iterable))
            for v in values:
                self.env[node.var.sym] = v
                try:
                    self._eval_block(node.body, new_frame=False)
                except _Break:
                    break
                except _Continue:
                    continue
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
            if node.sym.kind == "ctor":
                type_name = node.sym.owner.name if node.sym.owner is not None else node.sym.ty
                return EnumValue(type_name, node.sym.variant, ())
            return self._load(node.sym)
        if isinstance(node, N.Unary):
            return self._eval_unary(node)
        if isinstance(node, N.TryExpr):
            val = self._eval_expr(node.operand)
            if isinstance(val, EnumValue) and val.variant in ("Err", "None"):
                raise _Return(val)
            return val.fields[0]
        if isinstance(node, N.Binary):
            return self._eval_binary(node)
        if isinstance(node, N.Call):
            return self._eval_call(node)
        if isinstance(node, N.MethodCall):
            return self._eval_method(node)
        if isinstance(node, N.Block):
            return self._eval_block(node)
        if isinstance(node, N.IfExpr):
            if self._truth(self._eval_expr(node.cond)):
                return self._eval_block(node.then_block)
            branch = node.else_branch
            if branch is None:
                return VOID
            if isinstance(branch, N.Block):
                return self._eval_block(branch)
            return self._eval_expr(branch)
        if isinstance(node, N.ListLit):
            return [self._eval_expr(item) for item in node.items]
        if isinstance(node, N.ConstructExpr):
            owner = "Option" if node.ctor in ("Some", "None") else "Result"
            return EnumValue(owner, node.ctor, tuple(self._eval_expr(a) for a in node.args))
        if isinstance(node, N.RecordLit):
            return RecordValue(node.type_info.name if node.type_info else node.type_name,
                               {fname: self._eval_expr(value) for fname, _, value in node.fields})
        if isinstance(node, N.RecordUpdate):
            base_val = self._eval_expr(node.base)
            merged = dict(base_val.fields)
            for fname, _, value in node.fields:
                merged[fname] = self._eval_expr(value)
            return RecordValue(base_val.type_name, merged)
        if isinstance(node, N.FieldAccess):
            rec = self._eval_expr(node.receiver)
            if isinstance(rec, RecordValue) and node.name in rec.fields:
                return rec.fields[node.name]
            self.fault("E0311", f"这个值上没有字段「{node.name}」", node.name_span,
                       "检查记录类型里声明了哪些字段。", node)
        if isinstance(node, N.MatchExpr):
            return self._eval_match(node)
        raise AssertionError(f"未处理的表达式节点：{type(node).__name__}")

    def _eval_match(self, node: N.MatchExpr) -> Any:
        scrut = self._eval_expr(node.scrutinee)
        chosen: N.MatchArm | None = None
        for candidate in node.arms:
            if candidate.pattern_kind == "literal":
                if candidate.literal == scrut:
                    chosen = candidate
                    break
            elif candidate.pattern_name == "_":
                chosen = candidate
                break
            elif isinstance(scrut, EnumValue) and candidate.pattern_name == scrut.variant:
                chosen = candidate
                break
        if chosen is None:
            self.fault("E0501", "match 没有覆盖这个值的分支", node.span,
                       "补上对应分支，或在最后写一个 _ => ...。", node)
        added: list[Sym] = []
        try:
            fields = scrut.fields if isinstance(scrut, EnumValue) else ()
            for b, v in zip(chosen.bindings, fields):
                self.env[b.sym] = v
                added.append(b.sym)
            return self._eval_expr(chosen.body)
        finally:
            for s in added:
                self.env.pop(s, None)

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
                               "插值里要写一个能算出结果的表达式。", node)
                chunks.append(self._to_text(value))
        return "".join(chunks)

    def _to_text(self, value: Any, quote: bool = False) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, str):
            return f'"{value}"' if quote else value
        if isinstance(value, float):
            if value == int(value) and abs(value) < 1e16:
                return f"{value:.1f}"
            return repr(value)
        if isinstance(value, list):
            return "[" + ", ".join(self._to_text(v, quote=True) for v in value) + "]"
        if isinstance(value, EnumValue):
            if not value.fields:
                return value.variant
            inner = ", ".join(self._to_text(v, quote=True) for v in value.fields)
            return f"{value.variant}({inner})"
        if isinstance(value, RecordValue):
            inner = ", ".join(f"{k}: {self._to_text(v, quote=True)}"
                              for k, v in value.fields.items())
            return f"{value.type_name}({inner})"
        if value is VOID:
            return "无返回值"
        return str(value)

    def _eval_unary(self, node: N.Unary) -> Any:
        if node.op == "-":
            v = self._eval_expr(node.operand)
            if isinstance(v, int) and not isinstance(v, bool) and v == INT_MIN:
                self._overflow(node.span, "取负", node)
            return -v
        if node.op == "not":
            return not self._truth(self._eval_expr(node.operand))
        raise AssertionError(node.op)

    def _overflow(self, span: Span, what: str, node: Any = None) -> None:
        self.fault(
            "E0702", f"整数运算溢出：{what}的结果超出了 Int 的范围",
            span,
            "Int 是 64 位有符号整数（约 -9.2e18 到 9.2e18）；缩小数值，或者改用 Float（小数）。",
            node,
        )

    def _check_range(self, value: int, span: Span, what: str, node: Any = None) -> int:
        if value < INT_MIN or value > INT_MAX:
            self._overflow(span, what, node)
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
            return self._check_range(left + right, node.span, "加法", node)
        if op == "-":
            if isinstance(left, float):
                return left - right
            return self._check_range(left - right, node.span, "减法", node)
        if op == "*":
            if isinstance(left, float):
                return left * right
            return self._check_range(left * right, node.span, "乘法", node)
        if op == "/":
            if right == 0 or right == 0.0:
                self.fault("E0701", "除数不能为 0", node.span,
                           "在做除法前先检查除数是不是 0，例如用 if b == 0 { ... } 单独处理。",
                           node)
            if isinstance(left, float):
                return left / right
            q = abs(left) // abs(right)
            if (left < 0) != (right < 0):
                q = -q
            return self._check_range(q, node.span, "除法", node)
        if op == "%":
            if right == 0:
                self.fault("E0701", "除数不能为 0，取余也一样", node.span,
                           "做取余前先检查除数是不是 0。", node)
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
        return self._eval_invocation(node.sym, node.name, node.args, node.span, node)

    def _eval_invocation(self, sym: Sym, name: str,
                         args: list[N.Node], span: Span, node: Any = None) -> Any:
        values = [self._eval_expr(a) for a in args]
        if sym.kind == "builtin":
            if sym.name == "print":
                text = " ".join(self._to_text(a) for a in values)
                self.out.write(text + "\n")
                return VOID
            if sym.name == "input":
                line = self.inp.readline()
                if line == "":
                    self.fault("E0704", "程序在等待输入，但输入已经结束了", span,
                               "确认运行时提供了足够的输入，或者用重定向把输入文件传给 ya run。", node)
                return line.rstrip("\r\n")
            if sym.name == "read_file":
                path = Path(values[0])
                try:
                    if not path.is_file():
                        return EnumValue("Result", "Err", (f"找不到文件：{values[0]}",))
                    return EnumValue("Result", "Ok", (path.read_text(encoding="utf-8"),))
                except (OSError, UnicodeDecodeError) as exc:
                    return EnumValue("Result", "Err", (f"读文件失败：{exc}",))
            if sym.name == "write_file":
                path = Path(values[0])
                try:
                    path.write_text(values[1], encoding="utf-8", newline="\n")
                    return EnumValue("Result", "Ok", (True,))
                except OSError as exc:
                    return EnumValue("Result", "Err", (f"写文件失败：{exc}",))
            if sym.name == "random":
                return random.random()
            if sym.name == "abort":
                self.fault("E0706", f"断言失败：{values[0]}", span,
                           "检查断言条件或输入数据；assert_* 失败说明程序没有满足预期。", node)
            raise AssertionError(sym.name)
        if sym.kind == "ctor":
            type_name = sym.owner.name if sym.owner is not None else sym.ty
            return EnumValue(type_name, name, tuple(values))
        return self._call(sym, values, span)

    def _eval_string_method(self, recv: str, name: str, node: N.MethodCall) -> Any:
        span = node.name_span
        args = [self._eval_expr(a) for a in node.args]

        def index_error(idx: int, hint: str) -> None:
            self.fault("E0707",
                       f"文本下标 {idx} 越界了，文本一共有 {len(recv)} 个字符（下标 0 到 {len(recv) - 1}）",
                       span, hint, node)

        if name == "len":
            return len(recv)
        if name == "to_string":
            return recv
        if name == "to_int":
            text = recv.strip()
            body = text[1:] if text[:1] in "+-" else text
            if not body.isdigit() or not body.isascii():
                self.fault("E0703", f"没法把文本「{recv}」转成整数 Int", span,
                           '确认文本里写的是一个整数，例如 "42".to_int()；带小数点或字母都转不了。', node)
            value = int(text)
            if value < INT_MIN or value > INT_MAX:
                self.fault("E0703", f"文本「{recv}」超出了 Int 的范围", span,
                           "Int 是 64 位有符号整数，换一个小一点的数。", node)
            return value
        if name == "to_float":
            try:
                return float(recv.strip())
            except ValueError:
                self.fault("E0703", f"没法把文本「{recv}」转成小数 Float", span,
                           '确认文本里写的是一个数，例如 "3.14".to_float()；空文本和带字母的文本都转不了。',
                           node)
        if name == "at":
            idx = args[0]
            if idx < 0 or idx >= len(recv):
                index_error(idx, "检查下标范围，或用 len() 先确认文本长度。")
            return recv[idx]
        if name == "slice":
            start, end = args
            if start < 0 or end > len(recv) or start > end:
                self.fault("E0707", f"文本截取范围 {start}..{end} 超出了长度 {len(recv)} 的文本",
                           span, "确保 0 <= 起点 <= 终点 <= 文本.len()。", node)
            return recv[start:end]
        if name == "find":
            pos = recv.find(args[0])
            return EnumValue("Option", "None") if pos < 0 else EnumValue("Option", "Some", (pos,))
        if name == "contains":
            return args[0] in recv
        if name == "starts_with":
            return recv.startswith(args[0])
        if name == "ends_with":
            return recv.endswith(args[0])
        if name == "replace":
            return recv.replace(args[0], args[1])
        if name == "split":
            sep = args[0]
            if sep == "":
                self.fault("E0707", "切分文本时分隔符不能是空文本", span,
                           '写一个非空分隔符，例如 "a,b".split(",")。', node)
            return recv.split(sep)
        if name == "trim":
            return recv.strip()
        raise AssertionError(name)

    def _eval_method(self, node: N.MethodCall) -> Any:
        if getattr(node, "sym", None) is not None:
            return self._eval_invocation(node.sym, node.name, node.args, node.span, node)
        recv = self._eval_expr(node.receiver)
        name = node.name
        span = node.name_span
        if isinstance(recv, str):
            return self._eval_string_method(recv, name, node)
        if isinstance(recv, list):
            if name == "len":
                return len(recv)
            if name == "get":
                idx = self._eval_expr(node.args[0])
                if idx < 0 or idx >= len(recv):
                    self.fault("E0705",
                               f"列表下标 {idx} 越界了，列表一共有 {len(recv)} 个元素（下标 0 到 {len(recv) - 1}）",
                               span, "检查下标范围，或用 len() 先确认列表长度。", node)
                return recv[idx]
            if name == "push":
                recv.append(self._eval_expr(node.args[0]))
                return VOID

            def check_list_index(idx: int) -> None:
                if idx < 0 or idx >= len(recv):
                    self.fault("E0705",
                               f"列表下标 {idx} 越界了，列表一共有 {len(recv)} 个元素（下标 0 到 {len(recv) - 1}）",
                               span, "检查下标范围，或用 len() 先确认列表长度。", node)

            if name == "set":
                idx = self._eval_expr(node.args[0])
                val = self._eval_expr(node.args[1])
                check_list_index(idx)
                recv[idx] = val
                return VOID
            if name == "remove_at":
                idx = self._eval_expr(node.args[0])
                check_list_index(idx)
                return recv.pop(idx)
            if name == "contains":
                target = self._eval_expr(node.args[0])
                return any(item == target for item in recv)
            raise AssertionError(name)
        if name == "to_string":
            return self._to_text(recv)
        if isinstance(recv, bool):
            raise AssertionError(name)
        if name == "to_float":
            if isinstance(recv, int):
                return float(recv)
            raise AssertionError(name)
        if name == "to_int":
            if isinstance(recv, float):
                return int(recv)  # 向 0 截断
            raise AssertionError(name)
        raise AssertionError(name)


def new_interpreter(out: Optional[TextIO] = None,
                    inp: Optional[TextIO] = None) -> _Interpreter:
    """创建一个可跨多次输入复用的求值器（REPL 会话用）。"""
    return _Interpreter(out if out is not None else sys.stdout,
                        inp if inp is not None else sys.stdin)


def evaluate_function(program: N.Program, fn_name: str, out: Optional[TextIO] = None,
                      inp: Optional[TextIO] = None) -> None:
    """在新的解释器状态中调用指定无参函数（供 ya test 隔离执行独立测试用例）。"""
    interp = _Interpreter(out if out is not None else sys.stdout,
                          inp if inp is not None else io.StringIO(""))
    for fn in program.items:
        if isinstance(fn, N.FnDecl) and getattr(fn, "sym", None) is not None:
            interp.functions[fn.name] = fn.sym
    target = interp.functions.get(fn_name)
    if target is None:
        raise CompileError([Diagnostic(
            "E0401", f"程序里找不到函数「{fn_name}」", Span(1, 1, 1),
            "在测试文件里写 fn main() { ... } 或一个无参数的 fn test_名字() { ... }。",
        )])
    if target.decl.params:
        raise CompileError([Diagnostic(
            "E0302", f"测试入口函数 {fn_name} 不能有参数", target.span,
            f"把函数头改成 fn {fn_name}() {{ ... }} 的无参数形式。",
        )])
    interp._call(target, [], Span(1, 1, 1))


def evaluate(program: N.Program, out: Optional[TextIO] = None,
             inp: Optional[TextIO] = None) -> Any:
    """执行类型检查后的程序（调用 main），返回 main 的返回值或 None。"""
    interp = _Interpreter(out if out is not None else sys.stdout,
                          inp if inp is not None else sys.stdin)
    interp.run_program(program)
    return None