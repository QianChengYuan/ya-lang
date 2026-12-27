"""在线演练场运行接口（v0.6）。

在浏览器 Pyodide（WASM Python）或本地 CPython 中调用同一套编译器与求值器：
接收源码字符串与预填标准输入，返回可直接 JSON 序列化的结果字典。
报错文本复用 diagnostics.render，与本地 `ya run` / `ya check` 逐字一致。
"""

from __future__ import annotations

import io
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from .diagnostics import CompileError, RuntimeFault, render
from .eval import ExitRequest, evaluate
from .fmt import format_source
from .modules import compile_entry

ENTRY_NAME = "main.ya"
# 浏览器弹窗取消时的跨语言哨兵（NUL 字符正常键盘输入无法产生），避免 JS null 经桥接后的类型歧义。
CANCEL_TOKEN = "\x00__ya_cancel__"


@contextmanager
def _entry_workspace(source: str, workdir: Path | str | None) -> Iterator[tuple[Path, Path]]:
    """把源码写入工作目录的 main.ya，并临时切换 cwd 以便模块查找。"""
    previous_cwd = Path.cwd()
    tmp_ctx = tempfile.TemporaryDirectory() if workdir is None else None
    try:
        root = Path(workdir) if workdir is not None else Path(tmp_ctx.name)  # type: ignore[union-attr]
        root.mkdir(parents=True, exist_ok=True)
        entry_path = root / ENTRY_NAME
        entry_path.write_text(source, encoding="utf-8", newline="\n")
        os.chdir(root)
        yield root, entry_path
    finally:
        os.chdir(previous_cwd)
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


def _render_error(err: CompileError | RuntimeFault, source: str) -> str:
    return "".join(
        render(d, d.path or ENTRY_NAME, d.source or source) + "\n"
        for d in err.diagnostics
    )


class _RecordingOut(io.StringIO):
    """记录尚未消费的 print 行文本，供交互输入弹窗当作提示文案。"""

    def __init__(self) -> None:
        super().__init__()
        self.recent: list[str] = []

    def write(self, s: str) -> int:
        for line in s.splitlines():
            if line:
                self.recent.append(line)
        return super().write(s)

    def take_prompt(self) -> str:
        text = "\n".join(self.recent[-4:]) if self.recent else ""
        self.recent.clear()
        return text

    def echo(self, text: str) -> None:
        super().write(text)


class _InteractiveStdin:
    """优先按行读取预填 stdin；读完后调用 ask_input(prompt) 现场获取输入。

    ask_input 返回 None 表示用户取消，readline 返回 "" 触发 E0704；
    用户输入空文本则返回 "\\n"（与终端按回车一致，不会误判为 EOF）。
    """

    def __init__(self, stdin: str, out: _RecordingOut,
                 ask_input: Callable[[str], str | None] | None,
                 echo_input: bool = False) -> None:
        self._lines = stdin.splitlines()
        self._out = out
        self._ask = ask_input
        self._echo = echo_input

    def readline(self) -> str:
        if self._lines:
            line = self._lines.pop(0)
            if self._echo:
                self._out.echo(line + "\n")
            return line + "\n"
        if self._ask is not None:
            value = self._ask(self._out.take_prompt() or "请输入：")
            if value is None or (isinstance(value, str) and value == CANCEL_TOKEN):
                self._out.recent.clear()
                return ""
            text = str(value)
            self._out.echo(text + "\n")
            return text + "\n"
        return ""


def run_source(source: str, stdin: str = "",
               workdir: Path | str | None = None,
               ask_input: Callable[[str], str | None] | None = None,
               echo_input: bool = False) -> dict[str, Any]:
    """编译并运行一段 .ya 源码。

    优先消费 stdin 预填行；传入 ask_input(prompt) 回调时，预填耗尽或留空后
    通过回调现场询问用户（浏览器端对应 window.prompt）。
    echo_input=True 时把预填行也回显到输出中（演练场模拟终端交互记录用）。
    """
    return _execute(source, stdin=stdin, workdir=workdir, run=True,
                    ask_input=ask_input, echo_input=echo_input)


def check_source(source: str, workdir: Path | str | None = None) -> dict[str, Any]:
    """只做编译期检查，不执行 main。"""
    return _execute(source, stdin="", workdir=workdir, run=False)


def format_code(source: str) -> dict[str, Any]:
    """格式化源码，返回规范化后的 LF 文本与是否发生改动。"""
    formatted = format_source(source)
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    return {"ok": True, "formatted": formatted, "changed": formatted != normalized}


def _execute(source: str, stdin: str, workdir: Path | str | None,
             run: bool, ask_input: Callable[[str], str | None] | None = None,
             echo_input: bool = False) -> dict[str, Any]:
    with _entry_workspace(source, workdir) as (root, entry_path):
        try:
            module = compile_entry(entry_path)
        except CompileError as err:
            return {
                "ok": False, "stage": "compile", "code": 1,
                "stdout": "", "stderr": _render_error(err, source),
            }
        if not run:
            return {
                "ok": True, "stage": "check", "code": 0,
                "stdout": f"检查通过：{ENTRY_NAME}\n", "stderr": "",
            }
        out = _RecordingOut()
        try:
            evaluate(module.program, out=out, err=out,
                     inp=_InteractiveStdin(stdin, out, ask_input, echo_input))
        except ExitRequest as req:
            return {
                "ok": True, "stage": "run", "code": req.code & 0xFF,
                "stdout": out.getvalue(), "stderr": "",
            }
        except (CompileError, RuntimeFault) as err:
            return {
                "ok": False, "stage": "run", "code": 1,
                "stdout": out.getvalue(), "stderr": _render_error(err, source),
            }
        return {
            "ok": True, "stage": "run", "code": 0,
            "stdout": out.getvalue(), "stderr": "",
        }
