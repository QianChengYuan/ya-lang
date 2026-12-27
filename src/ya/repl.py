"""交互式解释器 ya repl（v0.4）。

设计要点（见 docs/SCOPE_v0.4.md）：
- 复用前端四步与求值器，按行增量编译：名称解析器、类型检查器与求值器都跨输入保留状态；
- 变量、函数、类型与 use 导入在多次输入之间持续有效，赋值会真正改变 var 的值；
- 输入先整体解析并检查，全部通过才执行；任何一步失败都会回滚，不留下半截声明；
- 支持多行输入（括号未闭合或行尾还是运算符时继续等待），错误只打印四段式诊断，不退出会话；
- 冒号命令：:help、:vars、:reset、:quit；管道输入（非交互）时不打印提示符与欢迎语。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, TextIO

from . import nodes as N
from .check import new_checker
from .diagnostics import CompileError, RuntimeFault, Span, render
from .eval import VOID, ExitRequest, new_interpreter
from .lex import tokenize
from .modules import Module, Session, load_import, tag_nodes
from .parse import parse_repl
from .resolve import new_resolver

_HELP_LINES = [
    "可用命令：",
    "  :help, :h   显示这份帮助",
    "  :vars, :v   查看当前绑定的变量",
    "  :reset      清空本次会话的变量、函数、类型与导入",
    "  :quit, :q   退出 REPL",
    "直接输入表达式会算出结果；也支持 let/var、fn、type、use 与多行输入。",
]

_TRAILING_TOKENS = {
    "=", "=>", "->", "+", "-", "*", "/", "%", ",", "..", "..=",
    "<", "<=", ">", ">=", "==", "!=", ".", "|",
}
_TRAILING_KEYWORDS = {
    "and", "or", "not", "in", "if", "else", "while", "for", "match",
    "return", "let", "var", "fn", "type", "use", "pub",
}


def needs_more(source: str) -> bool:
    """判断输入是否还没写完，需要继续读下一行。"""
    try:
        tokens = tokenize(source)
    except CompileError:
        return False
    depth = 0
    significant = []
    for tok in tokens:
        if tok.kind == "EOF":
            break
        significant.append(tok)
        if tok.kind in ("(", "[", "{"):
            depth += 1
        elif tok.kind in (")", "]", "}"):
            depth -= 1
    if depth > 0:
        return True
    if not significant:
        return False
    last = significant[-1]
    if last.kind in _TRAILING_TOKENS:
        return True
    return last.kind == "KEYWORD" and last.text in _TRAILING_KEYWORDS


class ReplSession:
    """一个可增量执行输入、保持状态的 REPL 会话。"""

    def __init__(self, out: TextIO | None = None, inp: TextIO | None = None,
                 err: TextIO | None = None) -> None:
        self.out = out if out is not None else sys.stdout
        self.inp = inp if inp is not None else sys.stdin
        self.err = err if err is not None else sys.stderr
        self.pending_exit: int | None = None
        self.types: dict[str, Any] = {}
        self.functions: dict[str, Any] = {}
        self.imports: dict[str, Module] = {}
        self._init_state()

    def _init_state(self) -> None:
        self.session = Session(None)
        module = self._new_module("", [])
        self.resolver = new_resolver(module)
        self.checker = new_checker(module)
        self.interpreter = new_interpreter(self.out, self.inp, err=self.err)

    def reset(self) -> None:
        """清空当前会话的绑定、函数、类型与导入。"""
        self.types.clear()
        self.functions.clear()
        self.imports.clear()
        self._init_state()

    def _new_module(self, source: str, items: list[Any]) -> Module:
        program = N.Program(Span(1, 1, 1), items)
        module = Module(
            name="<repl>", display="<repl>", path=Path("<repl>"),
            source=source, program=program,
            types=self.types, functions=self.functions, imports=self.imports,
            session=self.session,
        )
        tag_nodes(program, module)
        return module

    def _snapshot_builtin_impls(self) -> dict[str, tuple[dict[str, Any], dict[str, dict[str, Any]], list[str]]]:
        """给内建类型 impl 注册表拍快照（回滚时整体还原）。"""
        registry = getattr(self.session, "builtin_impls", {})
        return {
            base: (dict(ti.methods),
                   {trait: dict(methods) for trait, methods in ti.trait_impls.items()},
                   list(ti.traits))
            for base, ti in registry.items()
        }

    def _restore_builtin_impls(
        self, snap: dict[str, tuple[dict[str, Any], dict[str, dict[str, Any]], list[str]]],
    ) -> None:
        registry = getattr(self.session, "builtin_impls", None)
        if registry is None:
            return
        for base in list(registry):
            if base not in snap:
                del registry[base]
        for base, (methods, trait_impls, traits) in snap.items():
            ti = registry.get(base)
            if ti is None:
                continue
            ti.methods.clear()
            ti.methods.update(methods)
            ti.trait_impls.clear()
            ti.trait_impls.update({trait: dict(m) for trait, m in trait_impls.items()})
            ti.traits.clear()
            ti.traits.extend(traits)

    def _snapshot(self) -> dict[str, dict[Any, Any]]:
        return {
            "resolver_globals": dict(self.resolver.globals),
            "types": dict(self.types),
            "functions": dict(self.functions),
            "imports": dict(self.imports),
            "interp_globals": dict(self.interpreter.globals),
            "interp_env": [dict(frame) for frame in self.interpreter.env.frames],
            "interp_functions": dict(self.interpreter.functions),
            "interp_methods": dict(self.interpreter.methods),
            "builtin_impls": self._snapshot_builtin_impls(),
        }

    def _restore(self, snap: dict[str, dict[Any, Any]]) -> None:
        self.types.clear()
        self.types.update(snap["types"])
        self.functions.clear()
        self.functions.update(snap["functions"])
        self.imports.clear()
        self.imports.update(snap["imports"])
        self.resolver.globals.clear()
        self.resolver.globals.update(snap["resolver_globals"])
        self.resolver.scopes = [self.resolver.globals]
        self.checker.ret = "Void"
        self.checker.fn_name = ""
        self.checker.fn_decl = None
        self.checker.in_function = False
        self.interpreter.globals.clear()
        self.interpreter.globals.update(snap["interp_globals"])
        frames = self.interpreter.env.frames
        frames[0].clear()
        frames[0].update(snap["interp_env"][0] if snap["interp_env"] else {})
        del frames[1:]
        self.interpreter.functions.clear()
        self.interpreter.functions.update(snap["interp_functions"])
        self.interpreter.methods.clear()
        self.interpreter.methods.update(snap.get("interp_methods", {}))
        self._restore_builtin_impls(snap.get("builtin_impls", {}))

    def _show(self, err: CompileError | RuntimeFault, module: Module | None,
              source: str) -> None:
        for diag in err.diagnostics:
            path = diag.path or (module.display if module is not None else "<repl>")
            src = diag.source or (module.source if module is not None else source)
            print(render(diag, path, src), file=self.err)

    def execute(self, source: str) -> None:
        """解析、检查并执行一段输入；出错时回滚并打印诊断。"""
        try:
            program = parse_repl(tokenize(source))
        except CompileError as err:
            self._show(err, None, source)
            return
        items = program.items
        if not items:
            return

        module = self._new_module(source, items)
        snap = self._snapshot()
        self.resolver.module = module
        self.checker.module = module
        checked: list[Any] = []
        try:
            for item in items:
                if isinstance(item, N.UseDecl):
                    load_import(self.session, module, item)
                    checked.append(item)
                    continue
                self.resolver.resolve_item(item)
                self.checker.check_item(item)
                checked.append(item)
        except CompileError as err:
            self._restore(snap)
            self._show(err, module, source)
            return

        try:
            for item in checked:
                if isinstance(item, N.UseDecl):
                    continue
                value = self.interpreter.run_item(item)
                if isinstance(item, N.ExprStmt) and value is not VOID:
                    self.out.write(self.interpreter.format_value(value) + "\n")
        except ExitRequest as req:
            # exit(code)：结束整个会话，退出码由 run() 交给 CLI。
            self.pending_exit = req.code
        except (RuntimeFault, CompileError) as err:
            self._restore(snap)
            self._show(err, module, source)

    def _command(self, line: str) -> bool:
        """处理冒号命令；返回 False 表示退出 REPL。"""
        cmd = line.split()[0]
        if cmd in (":quit", ":q", ":exit"):
            return False
        if cmd in (":help", ":h", ":?"):
            for text in _HELP_LINES:
                print(text, file=self.out)
            return True
        if cmd in (":vars", ":v"):
            rows: list[str] = []
            for name, sym in self.resolver.globals.items():
                if sym.kind not in ("let", "var"):
                    continue
                if sym in self.interpreter.env:
                    value = self.interpreter.env[sym]
                else:
                    value = self.interpreter.globals.get(sym)
                shown = "无返回值" if value is VOID else self.interpreter.format_value(value)
                rows.append(f"{sym.kind} {name}: {sym.ty} = {shown}")
            if rows:
                for row in rows:
                    print(row, file=self.out)
            else:
                print("（还没有变量）", file=self.out)
            return True
        if cmd == ":reset":
            self.reset()
            print("已重置会话。", file=self.out)
            return True
        print(f"未知命令「{cmd}」。输入 :help 查看可用命令。", file=self.err)
        return True

    def run(self) -> int:
        """从 inp 逐行读取并执行；返回退出码（正常退出为 0）。"""
        interactive = bool(getattr(self.inp, "isatty", lambda: False)())
        if interactive:
            print("芽语言 REPL（输入 :help 查看帮助，:quit 退出）", file=self.out)
        buffer = ""
        while True:
            if interactive:
                self.out.write("ya> " if not buffer else "... ")
                self.out.flush()
            line = self.inp.readline()
            if line == "":
                if buffer.strip():
                    self.execute(buffer)
                break
            line = line.rstrip("\r\n")
            if not buffer:
                stripped = line.strip()
                if not stripped:
                    continue
                if stripped.startswith(":"):
                    if not self._command(stripped):
                        break
                    continue
            buffer = (buffer + "\n" + line) if buffer else line
            if needs_more(buffer):
                continue
            self.execute(buffer)
            buffer = ""
            if self.pending_exit is not None:
                break
        return 0 if self.pending_exit is None else (self.pending_exit & 0xFF)


def run_repl(out: TextIO | None = None, inp: TextIO | None = None,
             err: TextIO | None = None) -> int:
    return ReplSession(out, inp, err).run()
