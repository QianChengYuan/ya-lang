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
from typing import Any, Iterator

from .diagnostics import CompileError, RuntimeFault, render
from .eval import evaluate
from .fmt import format_source
from .modules import compile_entry

ENTRY_NAME = "main.ya"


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


def run_source(source: str, stdin: str = "",
               workdir: Path | str | None = None) -> dict[str, Any]:
    """编译并运行一段 .ya 源码；输入从 stdin 字符串逐行读取。"""
    return _execute(source, stdin=stdin, workdir=workdir, run=True)


def check_source(source: str, workdir: Path | str | None = None) -> dict[str, Any]:
    """只做编译期检查，不执行 main。"""
    return _execute(source, stdin="", workdir=workdir, run=False)


def format_code(source: str) -> dict[str, Any]:
    """格式化源码，返回规范化后的 LF 文本与是否发生改动。"""
    formatted = format_source(source)
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    return {"ok": True, "formatted": formatted, "changed": formatted != normalized}


def _execute(source: str, stdin: str, workdir: Path | str | None,
             run: bool) -> dict[str, Any]:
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
        out = io.StringIO()
        try:
            evaluate(module.program, out=out, inp=io.StringIO(stdin))
        except (CompileError, RuntimeFault) as err:
            return {
                "ok": False, "stage": "run", "code": 1,
                "stdout": out.getvalue(), "stderr": _render_error(err, source),
            }
        return {
            "ok": True, "stage": "run", "code": 0,
            "stdout": out.getvalue(), "stderr": "",
        }
