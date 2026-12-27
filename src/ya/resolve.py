"""阶段 3：名称解析（resolver）。

输入：语法树
输出：同一棵语法树，但每个名字都指向它的声明（Node.sym 被填上 Sym）

规则（v0.1，见 docs/SPEC.md 第 9 节）：
- 作用域链：全局（函数与内建名字）→ 函数（参数 + 函数体顶层）→ 代码块；
- 内层代码块可以遮蔽外层的变量（允许），同一作用域里重复声明报 E0402；
- 变量不能和函数名、内建名字重名（E0402）；
- 未声明的名字报 E0401，并尽量猜一个最接近的名字写进提示；
- 给 let 变量或参数重新赋值报 E0403。
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any, Optional

from . import nodes as N
from .diagnostics import CompileError, Diagnostic, Related, Span

# 顶层函数通过名字调用的内建函数
BUILTINS: dict[str, dict[str, Any]] = {
    # name -> {arity: None 表示个数不限, ret: 返回类型}
    "print": {"arity": None, "ret": "Void"},
    "input": {"arity": 0, "ret": "String"},
}


@dataclass(eq=False)
class Sym:
    """一个名字的声明。用对象身份区分不同的声明（遮蔽时各是各的）。"""

    name: str
    kind: str                 # "fn" | "param" | "let" | "var" | "builtin"
    span: Span
    ty: str = "Void"          # 变量：变量类型；函数：返回类型
    mutable: bool = False
    params: list[str] = field(default_factory=list)   # 函数：各参数类型
    arity: Optional[int] = 0                          # 函数：参数个数；None 表示不限
    decl: Any = None


class _Resolver:
    def __init__(self) -> None:
        self.globals: dict[str, Sym] = {}
        self.scopes: list[dict[str, Sym]] = [self.globals]

    # ---- 基础 ----

    def fail(self, code: str, message: str, span: Span, hint: str = "",
             related: tuple[Related, ...] = ()) -> None:
        raise CompileError([Diagnostic(code, message, span, hint, related)])

    def visible_names(self) -> list[str]:
        names: list[str] = []
        for scope in self.scopes:
            names.extend(scope.keys())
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
        fns = [n for n, s in self.globals.items() if s.kind in ("fn", "builtin")]
        close = difflib.get_close_matches(name, fns, n=1, cutoff=0.5)
        if close:
            return f"是不是想写「{close[0]}」？检查一下拼写。"
        return f"先用 fn {name}(...) 定义它，或者检查拼写。"

    # ---- 入口 ----

    def resolve_program(self, program: N.Program) -> None:
        for name, info in BUILTINS.items():
            self.globals[name] = Sym(name, "builtin", Span(1, 1, 1), ty=info["ret"],
                                     arity=info["arity"])

        # 第一遍：登记全部函数
        for fn in program.items:
            sym = Sym(fn.name, "fn", fn.name_span, ty=fn.ret or "Void",
                      params=[p.type_name for p in fn.params], arity=len(fn.params), decl=fn)
            fn.sym = sym
            prev = self.globals.get(fn.name)
            if prev is not None:
                if prev.kind == "builtin":
                    self.fail("E0402", f"「{fn.name}」是内建的名字，不能拿来定义函数",
                              fn.name_span, "换一个函数名。")
                self.fail("E0402", f"已经有一个叫「{fn.name}」的函数了", fn.name_span,
                          "给其中一个换个名字。",
                          (Related(prev.span, f"之前在这里定义过「{fn.name}」"),))
            self.globals[fn.name] = sym

        # 第二遍：解析每个函数的函数体
        for fn in program.items:
            self._resolve_fn(fn)

    def _resolve_fn(self, fn: N.FnDecl) -> None:
        self.scopes = [self.globals, {}]
        for p in fn.params:
            sym = Sym(p.name, "param", p.name_span, ty=p.type_name, mutable=False)
            p.sym = sym
            self._declare_param_or_local(sym, "参数")
        for stmt in fn.body.items:
            self._resolve_stmt(stmt)
        self.scopes = [self.globals]

    def _declare_param_or_local(self, sym: Sym, what: str) -> None:
        scope = self.scopes[-1]
        prev = scope.get(sym.name)
        if prev is not None:
            self.fail("E0402", f"「{sym.name}」在同一作用域里已经声明过了", sym.span,
                      f"给这个{what}换个名字。",
                      (Related(prev.span, f"「{sym.name}」之前在这里声明过"),))
        # 局部名字不能和函数名、内建名字重名
        top = self.globals.get(sym.name)
        if top is not None and top.kind in ("fn", "builtin"):
            what_top = "内建函数" if top.kind == "builtin" else "函数"
            self.fail("E0402", f"「{sym.name}」已经是{what_top}的名字了，不能再用作变量名",
                      sym.span, f"换一个{what}名字，例如 {sym.name}_value。")
        scope[sym.name] = sym

    # ---- 语句 ----

    def _resolve_stmt(self, node: Any) -> None:
        if isinstance(node, N.VarDecl):
            if node.value is not None:
                self._resolve_expr(node.value)
            sym = Sym(node.name, "var" if node.mutable else "let", node.name_span,
                      ty=node.annotation or None, mutable=node.mutable, decl=node)
            node.sym = sym
            self._declare_param_or_local(sym, "变量")
            return
        if isinstance(node, N.Assign):
            self._resolve_assign(node)
            self._resolve_expr(node.value)
            return
        if isinstance(node, N.ReturnStmt):
            if node.value is not None:
                self._resolve_expr(node.value)
            return
        if isinstance(node, N.WhileStmt):
            self._resolve_expr(node.cond)
            self._resolve_block(node.body, new_scope=True)
            return
        if isinstance(node, N.ForRangeStmt):
            self._resolve_expr(node.iterable)
            self.scopes.append({})
            var = node.var
            sym = Sym(var.name, "let", var.name_span, ty="Int", mutable=False, decl=var)
            var.sym = sym
            self._declare_param_or_local(sym, "循环变量")
            for stmt in node.body.items:
                self._resolve_stmt(stmt)
            self.scopes.pop()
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
        for stmt in block.items:
            self._resolve_stmt(stmt)
        if new_scope:
            self.scopes.pop()

    def _resolve_assign(self, node: N.Assign) -> None:
        ref = node.target
        sym = self.lookup(ref.name)
        if sym is None:
            self.fail("E0401", f"名字「{ref.name}」还没有声明，不能给它赋值", ref.span, self._suggest(ref.name))
        if sym.kind in ("fn", "builtin"):
            self.fail("E0403", f"「{ref.name}」是函数，不是变量，不能赋值", ref.span,
                      "函数名不能被重新赋值；给它换个名字，或者写一个新的变量。")
        ref.sym = sym
        if not sym.mutable:
            if sym.kind == "param":
                self.fail("E0403", f"参数「{ref.name}」不能在函数里重新赋值", ref.span,
                          f"参数默认不可修改；需要一个能改的副本，就写 var copy = {ref.name}。",
                          (Related(sym.span, f"参数 {ref.name} 在这里声明"),))
            self.fail("E0403", f"「{ref.name}」是用 let 声明的，不能重新赋值", ref.span,
                      f"要修改它，把声明改成 var {ref.name} = ...；不需要修改就换个新名字。",
                      (Related(sym.span, f"「{ref.name}」在这里用 let 声明"),))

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
            if sym.kind in ("fn", "builtin"):
                self.fail("E0301", f"函数「{node.name}」不能当作值来使用", node.span,
                          f"把它调用起来：{node.name}(...)。v0.1 还不支持把函数当参数传递。")
            node.sym = sym
            return
        if isinstance(node, N.Unary):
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
        if isinstance(node, N.Call):
            sym = self.lookup(node.name)
            if sym is None:
                self.fail("E0401", f"找不到名叫「{node.name}」的函数", node.name_span,
                          self._suggest_fn(node.name))
            if sym.kind not in ("fn", "builtin"):
                self.fail("E0302", f"「{node.name}」是一个变量，不是函数，不能用圆括号调用", node.name_span,
                          "只有函数名后面才能跟圆括号；想写调用，请检查是不是写错了名字。")
            node.sym = sym
            for arg in node.args:
                self._resolve_expr(arg)
            return
        if isinstance(node, N.MethodCall):
            self._resolve_expr(node.receiver)
            for arg in node.args:
                self._resolve_expr(arg)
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


def resolve(program: N.Program) -> N.Program:
    """为语法树中的每个名字绑定声明（就地修改并返回 program）。"""
    _Resolver().resolve_program(program)
    return program
