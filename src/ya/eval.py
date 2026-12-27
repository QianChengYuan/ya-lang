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

import math
import os
import random
import re
import sys
import time
from dataclasses import dataclass, field
from functools import cmp_to_key
from pathlib import Path
from typing import Any, Optional, TextIO

from . import nodes as N
from .diagnostics import CompileError, Diagnostic, RuntimeFault, Span
from .regex_compat import REGEX_INVALID, translate_for_python


class ExitRequest(Exception):
    """exit(code) 触发的正常退出请求。

    这不是错误：解释器立刻停止执行，由 CLI / REPL / 演练场把它换算成进程退出码
    （取 code 的低 8 位，与 Node 端 process.exitCode 的行为一致）。
    """

    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = int(code)

# ---- 调用深度（解释器与 JS 后端共用同一上限与文案，见 docs/ERRORS.md E0708）----

CALL_DEPTH_LIMIT = 1000
CALL_DEPTH_MESSAGE = "函数调用的层数太深了（超过 1000 层），可能是无限递归"
CALL_DEPTH_HINT = "检查递归函数有没有写出会结束的条件；如果确实需要很深，请改写为循环。"

# 每次芽语言函数调用大约占用十几层 Python 帧。进入求值前把 Python 的递归上限临时抬高，
# 保证先触发的是芽语言自己的 E0708 四段式报错，而不是 Python 的 RecursionError。
_PY_FRAMES_PER_CALL = 24


class _CallDepthGuard:
    """临时抬高 Python 递归上限，并把漏网的 RecursionError 转成 Ya 的 E0708。"""

    def __init__(self, path: str = "", source: str = "", span: Optional[Span] = None) -> None:
        self.path = path
        self.source = source
        self.span = span or Span(1, 1, 1)
        self._old_limit = 0

    def __enter__(self) -> "_CallDepthGuard":
        self._old_limit = sys.getrecursionlimit()
        needed = CALL_DEPTH_LIMIT * _PY_FRAMES_PER_CALL + 2000
        if needed > self._old_limit:
            sys.setrecursionlimit(needed)
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        if sys.getrecursionlimit() != self._old_limit:
            sys.setrecursionlimit(self._old_limit)
        if exc_type is not None and issubclass(exc_type, RecursionError):
            raise RuntimeFault(Diagnostic(
                "E0708", CALL_DEPTH_MESSAGE, self.span, CALL_DEPTH_HINT,
                path=self.path, source=self.source,
            )) from None
        return False


# ---- Float 文本格式（解释器与 JS 后端的 __formatFloat 必须逐字一致）----

def format_float(value: float) -> str:
    """把 Float 转成文本：两端共用同一套规则（等价于 Python 的 repr）。

    - 非有限值：inf / -inf / nan；
    - 负零保留符号：-0.0；
    - 有限值取最短往返数字；十进制指数在 [-4, 16) 内用定点写法（整数值补 .0），
      否则用科学计数法且指数至少两位（如 1e+16、1.5e-07）。
    """
    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    if value == 0.0:
        return "-0.0" if math.copysign(1.0, value) < 0 else "0.0"
    digits, exp10 = _shortest_digits(abs(value))
    return _render_float_digits(value < 0, digits, exp10)


def _shortest_digits(value: float) -> tuple[str, int]:
    """由 Python repr（最短往返表示）拆出有效数字与最高位十进制指数。"""
    text = repr(value)
    if "e" in text or "E" in text:
        mant, _, exp_s = text.lower().partition("e")
        exp = int(exp_s)
    else:
        mant, exp = text, 0
    if "." in mant:
        int_part, frac_part = mant.split(".")
    else:
        int_part, frac_part = mant, ""
    stripped_int = int_part.lstrip("0")
    if stripped_int:
        combined = stripped_int + frac_part
        exp10 = exp + len(stripped_int) - 1
    else:
        stripped_frac = frac_part.lstrip("0")
        combined = stripped_frac
        exp10 = exp - (len(frac_part) - len(stripped_frac)) - 1
    digits = combined.rstrip("0") or "0"
    return digits, exp10


def _render_float_digits(negative: bool, digits: str, exp10: int) -> str:
    if -4 <= exp10 < 16:
        if exp10 >= len(digits) - 1:
            body = digits + "0" * (exp10 - (len(digits) - 1)) + ".0"
        elif exp10 >= 0:
            body = digits[: exp10 + 1] + "." + digits[exp10 + 1:]
        else:
            body = "0." + "0" * (-exp10 - 1) + digits
    else:
        mantissa = digits[0] + "." + digits[1:] if len(digits) > 1 else digits
        sign = "-" if exp10 < 0 else "+"
        body = f"{mantissa}e{sign}{abs(exp10):02d}"
    return ("-" if negative else "") + body


_FLOAT_TEXT_RE = re.compile(r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$")


def parse_float_text(text: str) -> Optional[float]:
    """文本转 Float 的唯一入口：与 JS 后端 __strToFloat 的接受范围一致。"""
    stripped = text.strip()
    if not _FLOAT_TEXT_RE.match(stripped):
        return None
    return float(stripped)


from .resolve import Sym

INT_MIN = -(2 ** 63)
INT_MAX = 2 ** 63 - 1

VOID = object()  # 「没有值」的单例


class YaSet:
    """HashSet 的运行时表示：按插入顺序遍历的集合（与 JS 的 Set 顺序一致）。"""

    def __init__(self) -> None:
        self._d: dict[Any, None] = {}

    def add(self, v: Any) -> None:
        self._d[v] = None

    def discard(self, v: Any) -> None:
        self._d.pop(v, None)

    def remove(self, v: Any) -> None:
        self._d.pop(v, None)

    def __contains__(self, v: Any) -> bool:
        return v in self._d

    def __len__(self) -> int:
        return len(self._d)

    def __iter__(self):
        return iter(self._d)

    def __bool__(self) -> bool:
        return bool(self._d)

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, YaSet):
            return NotImplemented
        return self._d.keys() == other._d.keys()

    def clear(self) -> None:
        self._d.clear()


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


class _Env:
    """词法作用域帧链：frames[0] 是最内层。闭包共享外层帧字典。"""

    def __init__(self, frames: list[dict[Sym, Any]]) -> None:
        self.frames = frames

    def __contains__(self, key: Sym) -> bool:
        return any(key in frame for frame in self.frames)

    def __getitem__(self, key: Sym) -> Any:
        for frame in self.frames:
            if key in frame:
                return frame[key]
        raise KeyError(key)

    def __setitem__(self, key: Sym, value: Any) -> None:
        # var 赋值改到声明它的那一帧；新声明的 Sym 只存在于最内层。
        for frame in self.frames:
            if key in frame:
                frame[key] = value
                return
        self.frames[0][key] = value

    def declare(self, key: Sym, value: Any) -> None:
        # 声明永远绑定在当前最内层帧。递归调用共享同一份 AST，也就共享
        # 同一个 Sym；如果这里像赋值那样向外层找，内层递归的局部变量会
        # 覆盖外层同名的局部变量（例如 parse_object 里的 fields）。
        self.frames[0][key] = value

    def pop(self, key: Sym, default: Any = None) -> Any:
        for frame in self.frames:
            if key in frame:
                return frame.pop(key)
        return default


class FnValue:
    """函数值：lambda、局部函数，或全局函数/内建函数可作为值的引用。"""

    def __init__(self, params: list[Sym], body: Any, env: Optional[_Env],
                 name: str = "<lambda>", sym: Any = None,
                 builtin: Optional[str] = None,
                 ctor: Optional[tuple[str, str]] = None) -> None:
        self.params = params
        self.body = body
        self.env = env          # None 表示全局函数/内建，调用时走 _call 或内建分支
        self.name = name
        self.sym = sym
        self.builtin = builtin
        self.ctor = ctor      # (类型名, 分支名)：把构造器当作函数值使用


class _Interpreter:
    def __init__(self, out: TextIO, inp: TextIO, args: Optional[list[str]] = None,
                 err: Optional[TextIO] = None) -> None:
        self.out = out
        self.inp = inp
        self.err = err if err is not None else sys.stderr
        self.args: list[str] = list(args or [])
        self.globals: dict[Sym, Any] = {}
        self.env: _Env = _Env([self.globals])
        self.functions: dict[str, Sym] = {}
        self.methods: dict[tuple[str, str], Sym] = {}
        self.entry_module: Any = None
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
                if self.entry_module is None:
                    self.entry_module = getattr(fn, "module", None)
        for item in program.items:
            mod = getattr(item, "module", None)
            if mod is not None:
                self._index_module(mod)
                break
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
        main_mod = getattr(main_sym.decl, "module", None)
        with _CallDepthGuard(getattr(main_mod, "display", ""), getattr(main_mod, "source", ""),
                             main_sym.span):
            self._call(main_sym, [], Span(1, 1, 1))

    def run_item(self, item: Any) -> Any:
        """REPL 模式：执行单个顶层条目，表达式语句返回它的值。"""
        mod = getattr(item, "module", None)
        with _CallDepthGuard(getattr(mod, "display", ""), getattr(mod, "source", ""),
                             getattr(item, "span", None)):
            return self._run_item(item)

    def _run_item(self, item: Any) -> Any:
        if isinstance(item, N.FnDecl):
            if getattr(item, "sym", None) is not None:
                self.functions[item.name] = item.sym
            return VOID
        if isinstance(item, (N.TypeDecl, N.UseDecl, N.TraitDecl)):
            return VOID
        if isinstance(item, N.ImplDecl):
            self._index_impl(item)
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

    def _index_impl(self, im: N.ImplDecl) -> None:
        owner = getattr(getattr(im, "sym", None), "owner", None)
        type_name = owner.name if owner is not None else im.type_name.split("<")[0].strip()
        for fn in im.methods:
            sym = getattr(fn, "sym", None)
            if sym is not None:
                self.methods[(type_name, fn.name)] = sym

    def _index_module(self, module: Any, seen: Optional[set[int]] = None) -> None:
        if module is None:
            return
        if seen is None:
            seen = set()
        if id(module) in seen:
            return
        seen.add(id(module))
        for im in getattr(module, "impls", []) or []:
            self._index_impl(im)
        for imp in getattr(module, "imports", {}).values():
            self._index_module(imp, seen)

    def _dispatch(self, recv: Any, name: str, span: Span, node: Any = None) -> Sym:
        """按运行时类型把接口方法调用分派到具体 impl 方法。"""
        type_name = getattr(recv, "type_name", None)
        if type_name is None:
            if isinstance(recv, bool):
                type_name = "Bool"
            elif isinstance(recv, int):
                type_name = "Int"
            elif isinstance(recv, float):
                type_name = "Float"
            elif isinstance(recv, str):
                type_name = "String"
            elif isinstance(recv, list):
                type_name = "List"
            elif isinstance(recv, dict):
                type_name = "HashMap"
            elif isinstance(recv, YaSet):
                type_name = "HashSet"
        impl = self.methods.get((type_name, name))
        if impl is None and self.entry_module is not None:
            self._index_module(self.entry_module)
            impl = self.methods.get((type_name, name))
        if impl is None:
            self.fault("E0311", f"类型 {type_name} 没有找到方法「{name}」的实现",
                       span, "确认该类型已经用 impl 实现了对应接口方法。", node)
        return impl

    def _call(self, sym: Sym, args: list[Any], span: Span) -> Any:
        self.call_depth += 1
        if self.call_depth > CALL_DEPTH_LIMIT:
            self.call_depth -= 1
            self.fault("E0708", CALL_DEPTH_MESSAGE, span, CALL_DEPTH_HINT)
        fn: N.FnDecl = sym.decl
        saved = self.env
        frame: dict[Sym, Any] = {}
        for p, v in zip(fn.params, args):
            frame[p.sym] = v
        self.env = _Env([frame] + saved.frames)
        try:
            result = self._eval_block(fn.body, new_frame=False)
        except _Return as ret:
            result = ret.value if ret.value is not None else VOID
        finally:
            self.env = saved
            self.call_depth -= 1
        return VOID if result is VOID else result

    def _call_fnvalue(self, fnval: Any, args: list[Any], span: Span,
                      node: Any = None) -> Any:
        if not isinstance(fnval, FnValue):
            self.fault("E0302", "这个值不是函数，不能调用", span,
                       "确认赋值的是函数；用 fn 类型标注这个变量。", node)
        if fnval.builtin is not None:
            return self._eval_builtin(fnval.builtin, args, span, node)
        if fnval.ctor is not None:
            type_name, variant = fnval.ctor
            return EnumValue(type_name, variant, tuple(args))
        if fnval.env is None and fnval.sym is not None:
            return self._call(fnval.sym, args, span)
        self.call_depth += 1
        if self.call_depth > CALL_DEPTH_LIMIT:
            self.call_depth -= 1
            self.fault("E0708", CALL_DEPTH_MESSAGE, span, CALL_DEPTH_HINT)
        saved = self.env
        frame: dict[Sym, Any] = {}
        for p, v in zip(fnval.params, args):
            frame[p] = v
        self.env = _Env([frame] + fnval.env.frames)
        try:
            result = self._eval_block(fnval.body, new_frame=False)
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
        saved = self.env
        if new_frame:
            self.env = _Env([{}] + saved.frames)
        try:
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
        finally:
            if new_frame:
                self.env = saved

    def _eval_stmt(self, node: Any) -> None:
        if isinstance(node, N.FnDecl):
            fnval = FnValue([p.sym for p in node.params], node.body, self.env,
                            name=node.name, sym=node.sym)
            self.env.declare(node.sym, fnval)
            return
        if isinstance(node, N.VarDecl):
            self.env.declare(node.sym, self._eval_expr(node.value))
            return
        if isinstance(node, N.LetDestructure):
            value = self._eval_expr(node.value)
            binds: dict[Sym, Any] = {}
            self._match_pattern(node.pattern, value, binds)
            for sym, v in binds.items():
                self.env.declare(sym, v)
            return
        if isinstance(node, N.Assign):
            self._exec_assign(node)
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
                saved = self.env
                iter_frame: dict[Sym, Any] = {node.var.sym: v}
                self.env = _Env([iter_frame] + saved.frames)
                try:
                    self._eval_block(node.body, new_frame=False)
                except _Break:
                    break
                except _Continue:
                    continue
                finally:
                    self.env = saved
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
                variant = node.sym.variant or node.sym.name
                if node.sym.arity and node.sym.arity > 0:
                    # 带字段的构造器当作值：Circle 表示 fn(Float) -> Shape。
                    return FnValue([], None, None, name=node.sym.name,
                                   ctor=(type_name, variant))
                return EnumValue(type_name, variant, ())
            if node.sym.kind == "fn" and node.sym not in self.env:
                # 把一个具名函数当作值使用（不立即调用）。
                return FnValue([], None, None, name=node.sym.name, sym=node.sym)
            if node.sym.kind == "builtin" and node.sym not in self.env:
                return FnValue([], None, None, name=node.sym.name, builtin=node.sym.name)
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
        if isinstance(node, N.CallExpr):
            return self._eval_call_expr(node)
        if isinstance(node, N.LambdaExpr):
            return FnValue([p.sym for p in node.params], node.body, self.env,
                           name="<lambda>", sym=node.sym)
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
        if isinstance(node, N.IndexExpr):
            recv = self._eval_expr(node.receiver)
            idx = self._eval_expr(node.index)
            if isinstance(recv, list):
                self._check_list_index(recv, idx, node.index, node)
                return recv[idx]
            if isinstance(recv, str):
                if idx < 0 or idx >= len(recv):
                    self.fault("E0707",
                               f"文本下标 {idx} 越界了，文本一共有 {len(recv)} 个字符（下标 0 到 {len(recv) - 1}）",
                               node.index.span, "检查下标范围，或用 len() 先确认文本长度。", node)
                return recv[idx]
            raise AssertionError(f"下标访问了非列表/文本：{type(recv).__name__}")
        if isinstance(node, N.MatchExpr):
            return self._eval_match(node)
        raise AssertionError(f"未处理的表达式节点：{type(node).__name__}")

    def _check_list_index(self, recv: list, idx: int, idx_node: Any, node: Any) -> None:
        if idx < 0 or idx >= len(recv):
            self.fault("E0705",
                       f"列表下标 {idx} 越界了，列表一共有 {len(recv)} 个元素（下标 0 到 {len(recv) - 1}）",
                       getattr(idx_node, "span", node.span),
                       "检查下标范围，或用 len() 先确认列表长度。", node)

    def _exec_assign(self, node: N.Assign) -> None:
        target = node.target
        if isinstance(target, N.IndexExpr):
            recv = self._eval_expr(target.receiver)
            idx = self._eval_expr(target.index)
            if not isinstance(recv, list):
                raise AssertionError("下标赋值目标不是列表")
            self._check_list_index(recv, idx, target.index, node)
            if node.op == "=":
                recv[idx] = self._eval_expr(node.value)
            else:
                right = self._eval_expr(node.value)
                recv[idx] = self._apply_binary(node.op[:-1], recv[idx], right, node)
            return
        if node.op == "=":
            self._store(target.sym, self._eval_expr(node.value))
            return
        current = self._load(target.sym)
        right = self._eval_expr(node.value)
        self._store(target.sym, self._apply_binary(node.op[:-1], current, right, node))

    def _match_pattern(self, pat: N.Pattern, value: Any, binds: dict[Sym, Any]) -> bool:
        """尝试用模式 pat 匹配 value；成功时把绑定写进 binds 并返回 True。"""
        if isinstance(pat, N.WildcardPattern):
            return True
        if isinstance(pat, N.BindPattern):
            binds[pat.sym] = value
            return True
        if isinstance(pat, N.LiteralPattern):
            if isinstance(value, bool) != isinstance(pat.value, bool):
                return False
            return value == pat.value
        if isinstance(pat, N.CtorPattern):
            if not isinstance(value, EnumValue) or value.variant != pat.name:
                return False
            if len(value.fields) != len(pat.args):
                return False
            for sub, field_value in zip(pat.args, value.fields):
                if not self._match_pattern(sub, field_value, binds):
                    return False
            return True
        if isinstance(pat, N.ListPattern):
            if not isinstance(value, list) or len(value) != len(pat.items):
                return False
            for sub, item in zip(pat.items, value):
                if not self._match_pattern(sub, item, binds):
                    return False
            return True
        if isinstance(pat, N.RecordPattern):
            if not isinstance(value, RecordValue):
                return False
            for fname, _, sub in pat.fields:
                if fname not in value.fields:
                    return False
                if not self._match_pattern(sub, value.fields[fname], binds):
                    return False
            return True
        raise AssertionError(f"未处理的模式节点：{type(pat).__name__}")

    def _eval_match(self, node: N.MatchExpr) -> Any:
        scrut = self._eval_expr(node.scrutinee)
        for candidate in node.arms:
            binds: dict[Sym, Any] = {}
            if not self._match_pattern(candidate.pattern, scrut, binds):
                continue
            added: list[Sym] = []
            try:
                for sym, v in binds.items():
                    self.env.declare(sym, v)
                    added.append(sym)
                if candidate.guard is not None and not self._truth(self._eval_expr(candidate.guard)):
                    continue
                return self._eval_expr(candidate.body)
            finally:
                for s in added:
                    self.env.pop(s, None)
        self.fault("E0501", "match 没有覆盖这个值的分支", node.span,
                   "补上对应分支，或在最后写一个 _ => ...。", node)
        raise AssertionError("unreachable")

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
            return format_float(value)
        if isinstance(value, list):
            return "[" + ", ".join(self._to_text(v, quote=True) for v in value) + "]"
        if isinstance(value, dict):
            inner = ", ".join(
                f"{self._to_text(k, quote=True)}: {self._to_text(v, quote=True)}"
                for k, v in value.items())
            return "{" + inner + "}"
        if isinstance(value, YaSet):
            return "{" + ", ".join(self._to_text(v, quote=True) for v in value) + "}"
        if isinstance(value, EnumValue):
            if not value.fields:
                return value.variant
            inner = ", ".join(self._to_text(v, quote=True) for v in value.fields)
            return f"{value.variant}({inner})"
        if isinstance(value, RecordValue):
            inner = ", ".join(f"{k}: {self._to_text(v, quote=True)}"
                              for k, v in value.fields.items())
            return f"{value.type_name}({inner})"
        if isinstance(value, FnValue):
            return f"<fn {value.name}>"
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

    # ---- 幂运算（与 JS 后端的 __ipow / __fpow 逐条对齐）----

    def _int_pow(self, base: int, exp: int, node: Any) -> int:
        if exp < 0:
            self.fault("E0710", f"Int 的 ** 指数不能是负数，这里是 {exp}", node.span,
                       "负数次幂会得到小数，Int 装不下；把底数改成 Float，例如 2.0 ** -1。", node)
        if exp == 0:
            return 1
        if base == 0:
            return 0
        # 快速幂；|base| >= 2 时中间结果的绝对值单调不减，提前溢出即可判定最终也溢出
        result = 1
        b = base
        e = exp
        while e > 0:
            if e & 1:
                result = self._check_range(result * b, node.span, "乘方", node)
            e >>= 1
            if e > 0:
                b = self._check_range(b * b, node.span, "乘方", node)
        return result

    def _float_pow(self, base: float, exp: float, node: Any) -> float:
        if exp == 0.0 or base == 1.0:
            return 1.0
        if base == 0.0 and exp < 0.0:
            self.fault("E0701", "0 的负数次幂等于除以 0", node.span,
                       "检查指数是不是负数；0 的正数次幂是 0.0。", node)
        if base == -1.0 and math.isinf(exp):
            return 1.0
        if base < 0.0 and math.isfinite(exp) and exp != math.floor(exp):
            self.fault("E0711", f"负数 {format_float(base)} 的非整数次幂（{format_float(exp)}）不是实数", node.span,
                       "把底数改成正数，或把指数改成整数。", node)
        try:
            return math.pow(base, exp)
        except OverflowError:
            sign = -1.0 if (base < 0.0 and math.isfinite(exp) and exp == math.floor(exp)
                            and int(exp) % 2 == 1) else 1.0
            return math.copysign(math.inf, sign)
        except ValueError:
            return math.nan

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
        return self._apply_binary(op, left, right, node)

    def _apply_binary(self, op: str, left: Any, right: Any, node: Any) -> Any:
        """对已求值好的左右操作数做二元运算（也用于复合赋值 += 等）。"""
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
        if op == "**":
            if isinstance(left, float):
                return self._float_pow(left, right, node)
            return self._int_pow(left, right, node)
        if op == "&":
            return self._check_range(left & right, node.span, "按位与", node)
        if op == "|":
            return self._check_range(left | right, node.span, "按位或", node)
        if op == "^":
            return self._check_range(left ^ right, node.span, "按位异或", node)
        if op == "<<":
            if right < 0 or right > 63:
                self.fault("E0712", f"左移的位数必须在 0 到 63 之间，这里是 {right}", node.span,
                           "移位位数不能是负数，也不能超过 63（Int 是 64 位有符号整数）。", node)
            return self._check_range(left << right, node.span, "左移", node)
        if op == ">>":
            if right < 0 or right > 63:
                self.fault("E0712", f"右移的位数必须在 0 到 63 之间，这里是 {right}", node.span,
                           "移位位数不能是负数，也不能超过 63（Int 是 64 位有符号整数）。", node)
            return left >> right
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
        sym = node.sym
        if sym.kind in ("fn", "builtin", "ctor"):
            if sym.kind == "fn" and sym in self.env:
                # 局部函数是闭包值，必须带着捕获的词法环境调用。
                callee = self._load(sym)
                values = [self._eval_expr(a) for a in node.args]
                return self._call_fnvalue(callee, values, node.span, node)
            return self._eval_invocation(sym, node.name, node.args, node.span, node)
        callee = self._load(sym)
        values = [self._eval_expr(a) for a in node.args]
        return self._call_fnvalue(callee, values, node.span, node)

    def _eval_call_expr(self, node: N.CallExpr) -> Any:
        callee = self._eval_expr(node.callee)
        values = [self._eval_expr(a) for a in node.args]
        return self._call_fnvalue(callee, values, node.span, node)

    def _eval_invocation(self, sym: Sym, name: str,
                         args: list[N.Node], span: Span, node: Any = None) -> Any:
        values = [self._eval_expr(a) for a in args]
        if sym.kind == "builtin":
            return self._eval_builtin(sym.name, values, span, node)
        if sym.kind == "ctor":
            type_name = sym.owner.name if sym.owner is not None else sym.ty
            return EnumValue(type_name, name, tuple(values))
        return self._call(sym, values, span)

    def _eval_builtin(self, name: str, values: list[Any], span: Span,
                      node: Any = None) -> Any:
        if name == "print":
                text = " ".join(self._to_text(a) for a in values)
                self.out.write(text + "\n")
                return VOID
        if name == "print_err":
                text = " ".join(self._to_text(a) for a in values)
                self.err.write(text + "\n")
                return VOID
        if name == "input":
                line = self.inp.readline()
                if line == "":
                    self.fault("E0704", "程序在等待输入，但输入已经结束了", span,
                               "确认运行时提供了足够的输入，或者用重定向把输入文件传给 ya run。", node)
                return line.rstrip("\r\n")
        if name == "read_file":
                path = Path(values[0])
                try:
                    if not path.is_file():
                        return EnumValue("Result", "Err", (f"找不到文件：{values[0]}",))
                    return EnumValue("Result", "Ok", (path.read_text(encoding="utf-8"),))
                except (OSError, UnicodeDecodeError) as exc:
                    return EnumValue("Result", "Err", (f"读文件失败：{exc}",))
        if name == "write_file":
                path = Path(values[0])
                try:
                    path.write_text(values[1], encoding="utf-8", newline="\n")
                    return EnumValue("Result", "Ok", (True,))
                except OSError as exc:
                    return EnumValue("Result", "Err", (f"写文件失败：{exc}",))
        if name == "append_file":
                path = Path(values[0])
                try:
                    with path.open("a", encoding="utf-8", newline="\n") as handle:
                        handle.write(values[1])
                    return EnumValue("Result", "Ok", (True,))
                except OSError as exc:
                    return EnumValue("Result", "Err", (f"追加文件失败：{exc}",))
        if name == "env_get":
                found = os.environ.get(values[0])
                if found is None:
                    return EnumValue("Option", "None")
                return EnumValue("Option", "Some", (found,))
        if name == "join_text":
                parts, sep = values[0], values[1]
                # 类型检查保证元素都是文本；这里仍按文本渲染兜底，与 JS 端 __joinText 对齐。
                return sep.join(p if isinstance(p, str) else self._to_text(p) for p in parts)
        if name == "exit":
                raise ExitRequest(values[0])
        if name == "random":
                return random.random()
        if name in ("HashMap", "Map"):
                return {}
        if name in ("HashSet", "Set"):
                return YaSet()
        if name == "command_args":
                return list(self.args)
        if name == "time_now":
                return int(time.time())
        if name == "time_now_ms":
                return int(time.time() * 1000)
        if name == "from_code_point":
                code = values[0]
                if 0 <= code <= 0x10FFFF and not (0xD800 <= code <= 0xDFFF):
                    return EnumValue("Option", "Some", (chr(code),))
                return EnumValue("Option", "None")
        if name.startswith("regex_"):
                pattern = values[0]
                text = values[1]
                translated, pattern_err = translate_for_python(pattern)
                if pattern_err is not None:
                    return EnumValue("Result", "Err", (pattern_err,))
                try:
                    # 公共子集语义：\d、\w、\b 等只认 ASCII，与 JS RegExp(u) 对齐
                    compiled = re.compile(translated, re.ASCII)
                except re.error:
                    return EnumValue("Result", "Err", (REGEX_INVALID,))
                if name == "regex_matches":
                    return EnumValue("Result", "Ok", (compiled.search(text) is not None,))
                if name == "regex_find_all":
                    found = [m.group(0) for m in compiled.finditer(text)]
                    return EnumValue("Result", "Ok", (found,))
                if name == "regex_replace":
                    replaced = compiled.sub(lambda _m: values[2], text)
                    return EnumValue("Result", "Ok", (replaced,))
                if name == "regex_split":
                    return EnumValue("Result", "Ok", (compiled.split(text),))
                raise AssertionError(name)
        if name in ("abort", "panic"):
                self.fault("E0706", f"断言失败：{values[0]}", span,
                           "检查断言条件或输入数据；assert_* 失败说明程序没有满足预期。", node)
        raise AssertionError(name)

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
            parsed = parse_float_text(recv)
            if parsed is None:
                self.fault("E0703", f"没法把文本「{recv}」转成小数 Float", span,
                           '确认文本里写的是一个数，例如 "3.14".to_float()；空文本和带字母的文本都转不了。',
                           node)
            return parsed
        if name == "try_to_int":
            text = recv.strip()
            body = text[1:] if text[:1] in "+-" else text
            if not body.isdigit() or not body.isascii():
                return EnumValue("Option", "None")
            value = int(text)
            if value < INT_MIN or value > INT_MAX:
                return EnumValue("Option", "None")
            return EnumValue("Option", "Some", (value,))
        if name == "try_to_float":
            parsed = parse_float_text(recv)
            if parsed is None:
                return EnumValue("Option", "None")
            return EnumValue("Option", "Some", (parsed,))
        if name == "try_at":
            idx = args[0]
            if idx < 0 or idx >= len(recv):
                return EnumValue("Option", "None")
            return EnumValue("Option", "Some", (recv[idx],))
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
        user = getattr(node, "user_method", None)
        if user is not None:
            values = [recv]
            values.extend(self._eval_expr(a) for a in node.args)
            target = user
            if isinstance(getattr(user, "decl", None), N.TraitMethod):
                # 通过接口约束（类型变量）调用：按运行时类型动态分派。
                target = self._dispatch(recv, name, span, node)
            return self._call(target, values, span)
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
            if name == "sort":
                return sorted(recv)
            if name == "sort_by":
                cmp_fn = self._eval_expr(node.args[0])

                def compare(a: Any, b: Any) -> int:
                    r = self._call_fnvalue(cmp_fn, [a, b], node.span, node)
                    return -1 if r < 0 else (1 if r > 0 else 0)

                return sorted(recv, key=cmp_to_key(compare))
            if name == "try_get":
                idx = self._eval_expr(node.args[0])
                if idx < 0 or idx >= len(recv):
                    return EnumValue("Option", "None")
                return EnumValue("Option", "Some", (recv[idx],))
            raise AssertionError(name)
        if isinstance(recv, dict):
            if name == "len":
                return len(recv)
            if name == "is_empty":
                return len(recv) == 0
            if name == "get":
                key = self._eval_expr(node.args[0])
                if key in recv:
                    return EnumValue("Option", "Some", (recv[key],))
                return EnumValue("Option", "None")
            if name == "contains_key":
                return self._eval_expr(node.args[0]) in recv
            if name == "insert":
                key = self._eval_expr(node.args[0])
                val = self._eval_expr(node.args[1])
                had = key in recv
                old = recv.get(key)
                recv[key] = val
                return EnumValue("Option", "Some", (old,)) if had else EnumValue("Option", "None")
            if name == "remove":
                key = self._eval_expr(node.args[0])
                if key in recv:
                    return EnumValue("Option", "Some", (recv.pop(key),))
                return EnumValue("Option", "None")
            if name == "keys":
                return list(recv.keys())
            if name == "values":
                return list(recv.values())
            if name == "clear":
                recv.clear()
                return VOID
            raise AssertionError(name)
        if isinstance(recv, YaSet):
            if name == "len":
                return len(recv)
            if name == "is_empty":
                return len(recv) == 0
            if name == "contains":
                return self._eval_expr(node.args[0]) in recv
            if name == "insert":
                val = self._eval_expr(node.args[0])
                if val in recv:
                    return False
                recv.add(val)
                return True
            if name == "remove":
                val = self._eval_expr(node.args[0])
                if val in recv:
                    recv.remove(val)
                    return True
                return False
            if name == "clear":
                recv.clear()
                return VOID
            raise AssertionError(name)
        if isinstance(recv, EnumValue) and recv.type_name in ("Option", "Result"):
            if recv.type_name == "Option":
                if name == "is_some":
                    return recv.variant == "Some"
                if name == "is_none":
                    return recv.variant == "None"
                if name == "unwrap_or":
                    if recv.variant == "Some":
                        return recv.fields[0]
                    return self._eval_expr(node.args[0])
                if name == "ok_or":
                    if recv.variant == "Some":
                        return EnumValue("Result", "Ok", (recv.fields[0],))
                    return EnumValue("Result", "Err", (self._eval_expr(node.args[0]),))
            else:
                if name == "is_ok":
                    return recv.variant == "Ok"
                if name == "is_err":
                    return recv.variant == "Err"
                if name == "unwrap_or":
                    if recv.variant == "Ok":
                        return recv.fields[0]
                    return self._eval_expr(node.args[0])
                if name == "ok":
                    if recv.variant == "Ok":
                        return EnumValue("Option", "Some", (recv.fields[0],))
                    return EnumValue("Option", "None")
                if name == "err":
                    if recv.variant == "Err":
                        return EnumValue("Option", "Some", (recv.fields[0],))
                    return EnumValue("Option", "None")
                if name == "map_err":
                    fnval = self._eval_expr(node.args[0])
                    if recv.variant == "Ok":
                        return recv
                    new_err = self._call_fnvalue(fnval, [recv.fields[0]], node.span, node)
                    return EnumValue("Result", "Err", (new_err,))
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
                if not math.isfinite(recv):
                    self.fault("E0709", "无穷大或 NaN 不能转成整数 Int", span,
                               "先确认小数是有限值（不是 inf、-inf 或 nan），再转成 Int。", node)
                return int(recv)  # 向 0 截断
            raise AssertionError(name)
        raise AssertionError(name)


def new_interpreter(out: Optional[TextIO] = None,
                    inp: Optional[TextIO] = None,
                    args: Optional[list[str]] = None,
                    err: Optional[TextIO] = None) -> _Interpreter:
    """创建一个可跨多次输入复用的求值器（REPL 会话用）。"""
    return _Interpreter(out if out is not None else sys.stdout,
                        inp if inp is not None else sys.stdin,
                        args=args,
                        err=err if err is not None else sys.stderr)


def evaluate_function(program: N.Program, fn_name: str, out: Optional[TextIO] = None,
                      inp: Optional[TextIO] = None,
                      args: Optional[list[str]] = None,
                      err: Optional[TextIO] = None) -> None:
    """在新的解释器状态中调用指定无参函数（供 ya test 隔离执行独立测试用例）。"""
    interp = _Interpreter(out if out is not None else sys.stdout,
                          inp if inp is not None else io.StringIO(""),
                          args=args,
                          err=err if err is not None else sys.stderr)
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
    target_mod = getattr(target.decl, "module", None)
    with _CallDepthGuard(getattr(target_mod, "display", ""), getattr(target_mod, "source", ""),
                         target.span):
        interp._call(target, [], Span(1, 1, 1))


def evaluate(program: N.Program, out: Optional[TextIO] = None,
             inp: Optional[TextIO] = None,
             args: Optional[list[str]] = None,
             err: Optional[TextIO] = None) -> Any:
    """执行类型检查后的程序（调用 main），返回 main 的返回值或 None。"""
    interp = _Interpreter(out if out is not None else sys.stdout,
                          inp if inp is not None else sys.stdin,
                          args=args,
                          err=err if err is not None else sys.stderr)
    interp.run_program(program)
    return None
