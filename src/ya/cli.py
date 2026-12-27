"""芽语言命令行入口。

命令一览（规划见 docs/PLAN.md 5.1）：

    ya run <文件>     编译并运行（v0.1 已可用）
    ya check <文件>   只做类型检查（v0.2）
    ya build          产出发布物（v0.5）
    ya new 项目名     生成项目骨架（v0.5）
    ya fmt            统一代码风格（v0.3）
    ya test           运行项目测试（v0.3）
    ya repl           交互式执行（v0.4）

退出码：0 成功；1 编译或运行出错；2 用法错误；3 该子命令尚未实现。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .check import check as type_check
from .diagnostics import CompileError, RuntimeFault, render
from .eval import evaluate
from .lex import tokenize
from .parse import parse
from .resolve import resolve

# 各子命令的计划版本，用于「尚未实现」提示
_PLANNED = {
    "check": "v0.2",
    "build": "v0.5",
    "new": "v0.5",
    "fmt": "v0.3",
    "test": "v0.3",
    "repl": "v0.4",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ya",
        description="芽语言（Ya）命令行工具",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"ya {__version__}",
    )

    sub = parser.add_subparsers(dest="command", metavar="命令")

    p_run = sub.add_parser("run", help="编译并运行指定文件（v0.1）")
    p_run.add_argument("file", help="要运行的 .ya 文件")

    p_check = sub.add_parser("check", help="只做类型检查，不运行（v0.2）")
    p_check.add_argument("file", nargs="?", help="要检查的 .ya 文件")

    sub.add_parser("build", help="产出发布物（v0.5）")

    p_new = sub.add_parser("new", help="生成项目骨架（v0.5）")
    p_new.add_argument("name", help="项目名")

    sub.add_parser("fmt", help="统一代码风格（v0.3）")
    sub.add_parser("test", help="运行项目测试（v0.3）")
    sub.add_parser("repl", help="交互式执行（v0.4）")

    return parser


def _compile(path: Path, source: str):
    """前端四步：词法 → 语法 → 名称解析 → 类型检查。返回语法树。"""
    tokens = tokenize(source)
    program = parse(tokens)
    resolve(program)
    type_check(program)
    return program


def _print_error(err: CompileError | RuntimeFault, path: str, source: str) -> None:
    for diag in err.diagnostics:
        print(render(diag, path, source), file=sys.stderr)


def run_file(filename: str) -> int:
    path = Path(filename)
    if not path.is_file():
        print(f"错误[E0001]  找不到文件：{filename}", file=sys.stderr)
        print("  提示：确认文件路径写对了，并且文件确实存在。", file=sys.stderr)
        return 1
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        print(f"错误[E0002]  文件 {filename} 不是 UTF-8 编码，读不出来", file=sys.stderr)
        print("  提示：芽语言源码统一使用 UTF-8 编码，请把文件另存为 UTF-8。", file=sys.stderr)
        return 1

    name = path.name
    try:
        program = _compile(path, source)
    except CompileError as err:
        _print_error(err, name, source)
        return 1
    except RuntimeFault as err:  # 理论上不会在这里发生
        _print_error(err, name, source)
        return 1

    try:
        evaluate(program, out=sys.stdout, inp=sys.stdin)
    except RuntimeFault as err:
        _print_error(err, name, source)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    if args.command is None:
        parser.print_help()
        return 0

    if args.command == "run":
        return run_file(args.file)

    planned = _PLANNED.get(args.command, "后续版本")
    print(f"ya {args.command}：尚未实现（计划于 {planned} 推出）。", file=sys.stderr)
    return 3


if __name__ == "__main__":
    sys.exit(main())
