"""芽语言命令行入口。

命令一览（规划见 docs/PLAN.md 5.1）：

    ya run [文件]     编译并运行（v0.1）
    ya check [文件]   只做类型检查（v0.2）
    ya build          产出发布物（v0.5）
    ya new 项目名     生成项目骨架（v0.5）
    ya fmt            统一代码风格（v0.3）
    ya test           运行项目测试（v0.3）
    ya repl           交互式执行（v0.4）

v0.0 阶段除 --version / --help 外，其余子命令均给出「尚未实现」提示。
"""

from __future__ import annotations

import argparse
import sys

from . import __version__

# 各子命令的计划版本，用于「尚未实现」提示
_PLANNED = {
    "run": "v0.1",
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

    p_run = sub.add_parser("run", help="编译并运行当前项目或指定文件（v0.1）")
    p_run.add_argument("file", nargs="?", help="要运行的 .ya 文件")

    p_check = sub.add_parser("check", help="只做类型检查，不运行（v0.2）")
    p_check.add_argument("file", nargs="?", help="要检查的 .ya 文件")

    sub.add_parser("build", help="产出发布物（v0.5）")

    p_new = sub.add_parser("new", help="生成项目骨架（v0.5）")
    p_new.add_argument("name", help="项目名")

    sub.add_parser("fmt", help="统一代码风格（v0.3）")
    sub.add_parser("test", help="运行项目测试（v0.3）")
    sub.add_parser("repl", help="交互式执行（v0.4）")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    if args.command is None:
        parser.print_help()
        return 0

    planned = _PLANNED.get(args.command, "后续版本")
    print(f"ya {args.command}：尚未实现（计划于 {planned} 推出）。", file=sys.stderr)
    return 3


if __name__ == "__main__":
    sys.exit(main())
