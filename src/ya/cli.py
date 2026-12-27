"""芽语言命令行入口。

命令一览（规划见 docs/PLAN.md 5.1）：

    ya run <文件>     编译并运行（v0.1）
    ya check <文件>   只做类型检查，不运行（v0.2）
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
from .diagnostics import CompileError, RuntimeFault, render
from .eval import evaluate
from .modules import compile_entry

# 各子命令的计划版本，用于「尚未实现」提示
_PLANNED = {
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


def _print_error(err: CompileError | RuntimeFault, path: str, source: str) -> None:
    for diag in err.diagnostics:
        print(render(diag, diag.path or path, diag.source or source), file=sys.stderr)


def _load_entry(filename: str):
    """读取入口文件；文件不存在或编码不对时给出与 v0.1 一致的提示。"""
    path = Path(filename)
    if not path.is_file():
        print(f"错误[E0001]  找不到文件：{filename}", file=sys.stderr)
        print("  提示：确认文件路径写对了，并且文件确实存在。", file=sys.stderr)
        return None, None, None
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        print(f"错误[E0002]  文件 {filename} 不是 UTF-8 编码，读不出来", file=sys.stderr)
        print("  提示：芽语言源码统一使用 UTF-8 编码，请把文件另存为 UTF-8。", file=sys.stderr)
        return None, None, None
    try:
        module = compile_entry(path)
    except CompileError as err:
        _print_error(err, path.name, source)
        return None, None, None
    return path, source, module


def check_file(filename: str) -> int:
    path, source, module = _load_entry(filename)
    if module is None:
        return 1
    print(f"检查通过：{path.name}")
    return 0


def run_file(filename: str) -> int:
    path, source, module = _load_entry(filename)
    if module is None:
        return 1
    try:
        evaluate(module.program, out=sys.stdout, inp=sys.stdin)
    except (CompileError, RuntimeFault) as err:
        _print_error(err, path.name, source)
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
    if args.command == "check":
        if not args.file:
            print("错误[E0001]  check 需要指定一个 .ya 文件", file=sys.stderr)
            print("  提示：写成 ya check <文件名>，例如 ya check examples/01_hello.ya。", file=sys.stderr)
            return 2
        return check_file(args.file)

    planned = _PLANNED.get(args.command, "后续版本")
    print(f"ya {args.command}：尚未实现（计划于 {planned} 推出）。", file=sys.stderr)
    return 3


if __name__ == "__main__":
    sys.exit(main())
