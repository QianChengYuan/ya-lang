"""交互式解释器 ya repl（v0.4，P2 补上历史记录与 Tab 补全）。

设计要点（见 docs/SCOPE_v0.4.md）：
- 复用前端四步与求值器，按行增量编译：名称解析器、类型检查器与求值器都跨输入保留状态；
- 变量、函数、类型与 use 导入在多次输入之间持续有效，赋值会真正改变 var 的值；
- 输入先整体解析并检查，全部通过才执行；任何一步失败都会回滚，不留下半截声明；
- 支持多行输入（括号未闭合或行尾还是运算符时继续等待），错误只打印四段式诊断，不退出会话；
- 冒号命令：:help、:vars、:reset、:history、:quit；管道输入（非交互）时不打印提示符与欢迎语；
- 历史记录：每次提交（含多行输入与冒号命令）记入会话历史，交互模式下落盘到
  `~/.ya/repl_history`（可用环境变量 `YA_REPL_HISTORY` 改路径、设为空串则禁用；
  `ya repl --no-history` / `--history-file` 可覆盖），管道输入只在内存里记、不写文件；
- Tab 补全：关键字、内建函数、会话里的变量/函数/类型/枚举分支/导入别名，以及
  `接收者.` 之后的成员（内建方法表、内建类型 impl 登记的方法、用户类型方法与记录字段、
  导入模块的函数与类型）。
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, TextIO

from . import nodes as N
from .check import new_checker
from .diagnostics import CompileError, RuntimeFault, Span, render
from .eval import VOID, ExitRequest, new_interpreter
from .lex import KEYWORDS, tokenize
from .modules import Module, Session, builtin_impl_type, load_import, tag_nodes
from .parse import parse_repl
from .resolve import BUILTINS, new_resolver

_HELP_LINES = [
    "可用命令：",
    "  :help, :h     显示这份帮助",
    "  :vars, :v     查看当前绑定的变量",
    "  :history      查看本次会话的输入历史（最近 20 条）",
    "  :reset        清空本次会话的变量、函数、类型与导入",
    "  :quit, :q     退出 REPL",
    "直接输入表达式会算出结果；也支持 let/var、fn、type、use 与多行输入。",
    "交互模式下按 Tab 补全，↑/↓ 翻历史；历史默认存在 ~/.ya/repl_history。",
]

# 冒号命令（同时用于 :help 与 Tab 补全）
COMMANDS: tuple[str, ...] = (
    ":help", ":h", ":?", ":vars", ":v", ":history", ":reset", ":quit", ":q", ":exit",
)

# 历史文件最多保留的条数，以及 :history 默认显示的条数
HISTORY_LIMIT = 1000
HISTORY_SHOW = 20

_WORD_RE = re.compile(r"[^\W\d]\w*$")
_MEMBER_RE = re.compile(r"([^\W\d]\w*)\.(\w*)$")
_COMMAND_RE = re.compile(r":\S*$")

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


# ── 历史记录 ────────────────────────────────────────────────────────────────
# 历史文件是「每行一条 JSON 字符串」的文本：多行输入也能安全存一行，
# 手写的纯文本行也能读回来（解析失败就按原样当作一条）。


def default_history_path() -> Path | None:
    """历史文件路径：环境变量 `YA_REPL_HISTORY` 优先（空串表示禁用），否则 `~/.ya/repl_history`。"""
    raw = os.environ.get("YA_REPL_HISTORY")
    if raw is not None:
        raw = raw.strip()
        return Path(raw) if raw else None
    try:
        home = Path.home()
    except RuntimeError:  # 拿不到主目录（极少见）就当禁用历史文件
        return None
    return home / ".ya" / "repl_history"


def encode_history_entry(line: str) -> str:
    """把一条历史编码成文件里的一行。"""
    return json.dumps(line, ensure_ascii=False)


def decode_history_entry(raw: str) -> str | None:
    """把文件里的一行解码成一条历史；空行返回 None，非法 JSON 按纯文本原样返回。"""
    text = raw.strip()
    if not text:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        return raw.rstrip("\r\n")
    return value if isinstance(value, str) and value.strip() else None


def merge_history(entries: list[str], line: str, limit: int = HISTORY_LIMIT) -> list[str]:
    """把一条新输入并入历史：空白输入忽略，与上一条相同不重复记，超出 limit 只留最近的。"""
    text = line.strip("\r\n")
    if not text.strip():
        return list(entries)
    out = list(entries)
    if not out or out[-1] != text:
        out.append(text)
    if limit and len(out) > limit:
        out = out[-limit:]
    return out


def parse_history(text: str, limit: int = HISTORY_LIMIT) -> list[str]:
    """把历史文件内容解析成条目列表（跳过空行与连续重复，只留最近 limit 条）。"""
    out: list[str] = []
    for raw in text.splitlines():
        entry = decode_history_entry(raw)
        if entry is None:
            continue
        out = merge_history(out, entry, limit)
    return out


def load_history(path: Path, limit: int = HISTORY_LIMIT) -> list[str]:
    """读历史文件；文件不存在或读不了就当空历史。"""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    return parse_history(text, limit)


def save_history(path: Path, entries: list[str]) -> None:
    """把历史写到文件（必要时建目录，先写临时文件再原子替换）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(encode_history_entry(entry) + "\n" for entry in entries)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(body, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


# ── Tab 补全 ─────────────────────────────────────────────────────────────────


def _lookup_type_info(session: "ReplSession", ty: str) -> Any:
    """按类型字符串找用户类型：本地类型，或 `模块.类型` 这种限定名。"""
    qualified = ty.split("<", 1)[0].strip()
    if "." in qualified:
        alias, _, base = qualified.rpartition(".")
        mod = session.imports.get(alias)
        return mod.types.get(base) if mod is not None else None
    return session.types.get(qualified)


def _type_of_name(session: "ReplSession", name: str) -> str:
    """会话里一个变量名的类型（只认 let/var/param 绑定）。"""
    sym = session.resolver.globals.get(name)
    if sym is None or sym.kind not in ("let", "var", "param"):
        return ""
    return sym.ty or ""


def member_candidates(session: "ReplSession", receiver: str) -> set[str]:
    """`接收者.` 之后可以补的成员名。"""
    if receiver in session.imports:
        mod = session.imports[receiver]
        names = set(mod.functions) | set(mod.types)
        for ti in mod.types.values():
            names.update(v.name for v in ti.variants)
        return names
    ti = session.types.get(receiver)
    if ti is not None:  # 类型名后面补枚举分支与方法
        return {v.name for v in ti.variants} | set(ti.methods)
    ty = _type_of_name(session, receiver)
    if not ty:
        return set()
    from .lsp import _builtin_member_methods  # 复用 LSP 的内建方法表

    names = {name for name, _ in _builtin_member_methods(ty)}
    base = ty.split("<", 1)[0].strip().rpartition(".")[2]
    info = _lookup_type_info(session, ty)
    if info is not None:
        names.update(info.methods)
        names.update(field[0] for field in info.fields)
    impl_info = builtin_impl_type(getattr(session, "module", None), base)
    if impl_info is not None:
        names.update(impl_info.methods)
        for methods in impl_info.trait_impls.values():
            names.update(methods)
    return names


def word_candidates(session: "ReplSession") -> set[str]:
    """不带点的位置可以补的名字：关键字、内建函数、会话里的绑定、类型、枚举分支与导入别名。"""
    names: set[str] = set(KEYWORDS) | set(BUILTINS)
    names.update(session.resolver.globals)
    names.update(session.types)
    names.update(session.imports)
    for ti in session.types.values():
        names.update(v.name for v in ti.variants)
    return names


def complete_line(session: "ReplSession", text: str) -> tuple[str, list[str]]:
    """按光标前的文本给出补全：返回（要被替换的前缀, 候选名列表）。

    - 行首的 `:` 开头补冒号命令；
    - `名字.` 之后补成员（方法、记录字段、枚举分支、模块成员）；
    - 其余位置补关键字、内建函数与会话里的名字。
    """
    cmd = _COMMAND_RE.search(text)
    if cmd is not None and not text[:cmd.start()].strip():
        prefix = cmd.group(0)
        return prefix, sorted(c for c in COMMANDS if c.startswith(prefix))
    member = _MEMBER_RE.search(text)
    if member is not None:
        prefix = member.group(2)
        names = member_candidates(session, member.group(1))
        return prefix, sorted(n for n in names if n.startswith(prefix))
    word = _WORD_RE.search(text)
    prefix = word.group(0) if word is not None else ""
    names = word_candidates(session)
    return prefix, sorted(n for n in names if n.startswith(prefix))


class ReplSession:
    """一个可增量执行输入、保持状态的 REPL 会话。"""

    def __init__(self, out: TextIO | None = None, inp: TextIO | None = None,
                 err: TextIO | None = None, *, history: bool = True,
                 history_path: str | Path | None = None) -> None:
        self.out = out if out is not None else sys.stdout
        self.inp = inp if inp is not None else sys.stdin
        self.err = err if err is not None else sys.stderr
        self.pending_exit: int | None = None
        self.types: dict[str, Any] = {}
        self.functions: dict[str, Any] = {}
        self.imports: dict[str, Module] = {}
        # 历史：内存里始终记录；落盘只在交互模式且 history_file 不为 None 时进行。
        self.history: list[str] = []
        self.history_file: Path | None = None
        if history:
            if history_path is None:
                self.history_file = default_history_path()
            else:  # 显式给了路径；空串表示禁用
                self.history_file = Path(history_path) if str(history_path).strip() else None
        self._matches: list[str] = []
        self._readline: Any = None
        self._interactive = False
        self._init_state()

    def _init_state(self) -> None:
        self.session = Session(None)
        self.module = self._new_module("", [])
        self.resolver = new_resolver(self.module)
        self.checker = new_checker(self.module)
        self.interpreter = new_interpreter(self.out, self.inp, err=self.err)

    def reset(self) -> None:
        """清空当前会话的绑定、函数、类型与导入（历史记录保留）。"""
        self.types.clear()
        self.functions.clear()
        self.imports.clear()
        self._init_state()

    # ── 历史 ────────────────────────────────────────────────────────────────

    def _record(self, line: str) -> None:
        """把一次提交记进会话历史（空白与连续重复不记），并同步给 readline 的 ↑/↓。"""
        text = line.strip("\r\n")
        appended = bool(text.strip()) and (not self.history or self.history[-1] != text)
        self.history = merge_history(self.history, line)
        if appended and self._readline is not None:
            try:
                self._readline.add_history(text)
            except Exception:
                pass

    def _load_history(self) -> None:
        if self.history_file is None:
            return
        self.history = load_history(self.history_file)

    def _save_history(self) -> None:
        if self.history_file is None or not self.history or not self._interactive:
            return
        try:
            save_history(self.history_file, self.history)
        except OSError:
            pass  # 写不了历史不该影响会话

    # ── 补全 ────────────────────────────────────────────────────────────────

    def complete(self, text: str) -> tuple[str, list[str]]:
        """给定光标前的文本，返回（要替换的前缀, 候选列表）。"""
        return complete_line(self, text)

    def _readline_complete(self, text: str, state: int) -> str | None:
        """readline 补全回调：按整行缓冲区算候选，逐个返回。"""
        if state == 0:
            buffer = text
            if self._readline is not None:
                try:
                    buffer = self._readline.get_line_buffer()[: self._readline.get_endidx()]
                except Exception:
                    buffer = text
            _prefix, self._matches = complete_line(self, buffer)
        if state < len(self._matches):
            return self._matches[state]
        return None

    def _install_readline(self) -> None:
        """交互模式下接上 readline（Tab 补全 + ↑/↓ 历史）；没有 readline 就安静跳过。"""
        try:
            import readline  # type: ignore
        except Exception:
            self._readline = None
            return
        self._readline = readline
        try:
            readline.set_completer(self._readline_complete)
            # 分隔符里保留 ':'（冒号命令一起补），把 '.' 当分隔符（成员补全只替换点后面的部分）
            readline.set_completer_delims(" \t\n()[]{},;.\"'")
            readline.parse_and_bind("tab: complete")
            for entry in self.history:
                readline.add_history(entry)
        except Exception:
            pass

    def _read_line(self, prompt: str) -> str:
        """读一行；交互且可用 readline 时走 input()，否则提示符写 out 再 readline()。"""
        if (self._readline is not None and self.inp is sys.stdin
                and self.out is sys.stdout):
            try:
                return input(prompt) + "\n"
            except EOFError:
                return ""
        if prompt:
            self.out.write(prompt)
            self.out.flush()
        return self.inp.readline()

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
        if cmd in (":history", ":hi"):
            if not self.history:
                print("（还没有历史记录）", file=self.out)
            else:
                shown = self.history[-HISTORY_SHOW:]
                start = len(self.history) - len(shown) + 1
                for idx, entry in enumerate(shown, start=start):
                    print(f"{idx:>4}  {entry}", file=self.out)
            return True
        print(f"未知命令「{cmd}」。输入 :help 查看可用命令。", file=self.err)
        return True

    def run(self) -> int:
        """从 inp 逐行读取并执行；返回退出码（正常退出为 0）。"""
        interactive = bool(getattr(self.inp, "isatty", lambda: False)())
        self._interactive = interactive
        if interactive:
            print("芽语言 REPL（输入 :help 查看帮助，:quit 退出）", file=self.out)
            self._load_history()
            self._install_readline()
        buffer = ""
        try:
            while True:
                line = self._read_line("ya> " if interactive and not buffer else
                                       ("... " if interactive else ""))
                if line == "":
                    if buffer.strip():
                        self._record(buffer)
                        self.execute(buffer)
                    break
                line = line.rstrip("\r\n")
                if not buffer:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    if stripped.startswith(":"):
                        keep = self._command(stripped)
                        self._record(stripped)  # 命令执行完再记，:history 不会把自己算进去
                        if not keep:
                            break
                        continue
                buffer = (buffer + "\n" + line) if buffer else line
                if needs_more(buffer):
                    continue
                self._record(buffer)
                self.execute(buffer)
                buffer = ""
                if self.pending_exit is not None:
                    break
        finally:
            self._save_history()
        return 0 if self.pending_exit is None else (self.pending_exit & 0xFF)


def run_repl(out: TextIO | None = None, inp: TextIO | None = None,
             err: TextIO | None = None, *, history: bool = True,
             history_path: str | Path | None = None) -> int:
    return ReplSession(out, inp, err, history=history, history_path=history_path).run()
