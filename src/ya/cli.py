"""芽语言命令行入口。

命令一览（规划见 docs/PLAN.md 5.1）：

    ya run [文件]     编译并运行（省略文件时运行当前项目入口）（v0.1 / v0.5 项目模式）
    ya check [文件]   只做类型检查，不运行（v0.2 / v0.5 项目模式；--json 输出机器可读诊断）
    ya build [文件]   产出发布物：.mjs 与可直接在浏览器打开的 .html（v0.5）
    ya new 项目名     生成项目骨架：ya.toml、src/main.ya、tests/ya/main_test.ya（v0.5）
    ya fmt            统一代码风格（v0.3）
    ya test           运行 *_test.ya 断言测试（v0.3）
    ya repl           交互式执行（v0.4）

退出码：0 成功；1 编译、配置或运行出错；2 用法错误。
"""

from __future__ import annotations

import argparse
import difflib
import io
import os
import sys
from pathlib import Path

from . import __version__
from .diagnostics import CompileError, RuntimeFault, render
from .eval import ExitRequest, evaluate
from .modules import compile_entry
from .project import Project, ProjectError, create_project, find_project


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

    p_run = sub.add_parser("run", help="编译并运行指定文件或当前项目")
    p_run.add_argument("file", nargs="?", help="要运行的 .ya 文件（省略时运行当前项目入口）")
    p_run.add_argument("script_args", nargs=argparse.REMAINDER,
                       help="传给程序的参数（程序内用 command_args() 读取；可用 -- 分隔）")

    p_check = sub.add_parser("check", help="只做类型检查，不运行")
    p_check.add_argument("file", nargs="?", help="要检查的 .ya 文件（省略时检查当前项目入口）")
    p_check.add_argument("--json", action="store_true",
                         help="把诊断以 JSON 打到标准输出（机器可读，退出码不变）")

    p_build = sub.add_parser("build", help="产出 .mjs 与浏览器命令行式交互页 .html")
    p_build.add_argument("file", nargs="?", help="要构建的 .ya 文件（省略时构建当前项目入口）")
    p_build.add_argument("-o", "--out", default=None,
                         help="输出的 .mjs 路径（默认 dist/<名字>.mjs；同名 .html 自动生成）")

    p_new = sub.add_parser("new", help="生成项目骨架（v0.5）")
    p_new.add_argument("name", help="项目名（英文，例如 hello-ya）")

    p_fmt = sub.add_parser("fmt", help="统一代码风格（省略路径时默认当前目录）")
    p_fmt.add_argument("path", nargs="*", default=None, help="要格式化的 .ya 文件或目录（默认当前目录）")
    p_fmt.add_argument("--check", action="store_true", help="只检查是否已格式化，不写回")

    p_test = sub.add_parser("test", help="运行 *_test.ya 测试（支持 main 或独立 test_ 函数）")
    p_test.add_argument("path", nargs="?", default=None,
                        help="测试文件或目录（默认项目的 tests/ya，无项目时当前目录下 tests/ya）")
    p_repl = sub.add_parser("repl", help="交互式执行（v0.4）")
    p_repl.add_argument("--no-history", action="store_true",
                        help="不读写 REPL 历史文件（默认交互模式写在 ~/.ya/repl_history）")
    p_repl.add_argument("--history-file", default=None,
                        help="历史文件路径（也可用环境变量 YA_REPL_HISTORY；设为空串等价于 --no-history）")
    sub.add_parser("lsp", help="启动语言服务器（stdio LSP，提供诊断、悬停、补全与跳转）")

    p_fetch = sub.add_parser("fetch", help="解析并预拉取 ya.toml 中声明的项目依赖（并写入 ya.lock）")
    p_fetch.add_argument("--offline", action="store_true", help="只检查本地路径/本地芽圃与缓存，不联网下载")
    p_fetch.add_argument("--locked", action="store_true",
                         help="只按 ya.lock 安装：锁文件缺失或与 ya.toml 不一致时报错，且不改写锁文件")
    p_fetch.add_argument("--update", action="store_true",
                         help="忽略 ya.lock 里锁定的版本，重新解析到范围内最新版本并更新锁文件")

    p_pack = sub.add_parser("pack", help="把当前项目打包为 zip（可选写入静态芽圃目录并更新 index.json）")
    p_pack.add_argument("--index", default=None, help="静态芽圃目录：复制 zip 到此目录并更新其中的 index.json")
    p_pack.add_argument("-o", "--out", default=None, help="zip 输出目录（默认 dist/pkg/）")

    return parser


def _print_error(err: CompileError | RuntimeFault, path: str, source: str) -> None:
    for diag in err.diagnostics:
        print(render(diag, diag.path or path, diag.source or source), file=sys.stderr)


def _print_project_error(err: ProjectError) -> None:
    print(err.render(), file=sys.stderr)


# ---- 诊断输出通道：默认打印四段式文本，--json 时收集成结构化数据 ----

class _TextReporter:
    """把命令行级错误与编译诊断按原有四段式文本打到标准错误。"""

    def cli_error(self, code: str, message: str, hint: str = "") -> None:
        print(f"错误[{code}]  {message}", file=sys.stderr)
        if hint:
            print(f"  提示：{hint}", file=sys.stderr)

    def compile_error(self, err: CompileError | RuntimeFault, path: str, source: str) -> None:
        _print_error(err, path, source)


class _JsonReporter:
    """收集诊断，供 `ya check --json` 输出（不向标准错误写任何内容）。"""

    def __init__(self) -> None:
        self.diagnostics: list[dict] = []

    def cli_error(self, code: str, message: str, hint: str = "") -> None:
        self.diagnostics.append({
            "code": code,
            "severity": "error",
            "message": message,
            "hint": hint,
            "path": "",
            "line": 0,
            "column": 0,
            "length": 0,
            "related": [],
        })

    def compile_error(self, err: CompileError | RuntimeFault, path: str, source: str) -> None:
        for diag in err.diagnostics:
            self.diagnostics.append(_diagnostic_to_json(diag, path))


def _diagnostic_to_json(diag, path: str) -> dict:
    """把一条 Diagnostic 转成机器可读的字典（位置用 1 起始的行/列/长度）。"""
    shown_path = diag.path or path
    return {
        "code": diag.code,
        "severity": "error",
        "message": diag.message,
        "hint": diag.hint,
        "path": shown_path,
        "line": diag.span.line,
        "column": diag.span.column,
        "length": diag.span.length,
        "related": [
            {
                "label": rel.label,
                "path": rel.path or shown_path,
                "line": rel.span.line,
                "column": rel.span.column,
                "length": rel.span.length,
            }
            for rel in diag.related
        ],
    }


def _load_entry(filename: str, project: Project | None = None,
                reporter: _TextReporter | _JsonReporter | None = None):
    """读取入口文件；文件不存在或编码不对时给出与 v0.1 一致的提示。"""
    reporter = reporter or _TextReporter()
    path = Path(filename)
    if not path.is_file():
        reporter.cli_error("E0001", f"找不到文件：{filename}", "确认文件路径写对了，并且文件确实存在。")
        return None, None, None
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        reporter.cli_error("E0002", f"文件 {filename} 不是 UTF-8 编码，读不出来",
                           "芽语言源码统一使用 UTF-8 编码，请把文件另存为 UTF-8。")
        return None, None, None
    try:
        module = compile_entry(path, project=project)
    except CompileError as err:
        reporter.compile_error(err, path.name, source)
        return None, None, None
    return path, source, module


def _resolve_entry(filename: str | None, command: str,
                   reporter: _TextReporter | _JsonReporter | None = None) -> tuple[str, Project | None] | None:
    """确定入口文件：显式文件优先，否则读取当前目录所在的 ya.toml 项目。"""
    reporter = reporter or _TextReporter()
    if filename is not None:
        path = Path(filename)
        if not path.is_file():
            reporter.cli_error("E0001", f"找不到文件：{filename}", "确认文件路径写对了，并且文件确实存在。")
            return None
        try:
            project = find_project(path.resolve().parent)
        except ProjectError as err:
            reporter.cli_error(err.code, err.message, err.hint)
            return None
        return filename, project
    try:
        project = find_project(Path.cwd())
    except ProjectError as err:
        reporter.cli_error(err.code, err.message, err.hint)
        return None
    if project is None:
        reporter.cli_error(
            "E0003",
            f"{command} 需要指定 .ya 文件，或者在一个有 ya.toml 的项目目录里运行",
            f"写成 ya {command} <文件>，或先用 ya new 项目名 生成项目骨架。",
        )
        return None
    if not project.entry.is_file():
        reporter.cli_error("E0001", f"找不到项目入口文件：{project.entry}",
                           f"检查 {project.toml_path.name} 里的 entry 字段，确认文件确实存在。")
        return None
    return str(project.entry), project


def check_file(filename: str | None = None, as_json: bool = False) -> int:
    if as_json:
        return _check_file_json(filename)
    resolved = _resolve_entry(filename, "check")
    if resolved is None:
        return 1
    filename, project = resolved
    path, source, module = _load_entry(filename, project=project)
    if module is None:
        return 1
    print(f"检查通过：{path.name}")
    return 0


def _check_file_json(filename: str | None = None) -> int:
    """`ya check --json`：把诊断以单个 JSON 对象打到标准输出，退出码与文本模式一致。"""
    import json

    reporter = _JsonReporter()
    entry = ""
    ok = False
    resolved = _resolve_entry(filename, "check", reporter)
    if resolved is not None:
        entry, project = resolved
        _path, _source, module = _load_entry(entry, project=project, reporter=reporter)
        ok = module is not None
    payload = {
        "version": __version__,
        "ok": ok,
        "file": entry,
        "error_count": len(reporter.diagnostics),
        "diagnostics": reporter.diagnostics,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def run_file(filename: str | None = None,
             script_args: list[str] | None = None) -> int:
    resolved = _resolve_entry(filename, "run")
    if resolved is None:
        return 1
    filename, project = resolved
    path, source, module = _load_entry(filename, project=project)
    if module is None:
        return 1
    extra = list(script_args or [])
    if extra and extra[0] == "--":
        extra = extra[1:]
    try:
        evaluate(module.program, out=sys.stdout, inp=sys.stdin, args=extra)
    except ExitRequest as req:
        # exit(code)：正常退出，退出码取低 8 位（与 Node 端 process.exitCode 一致）。
        return req.code & 0xFF
    except (CompileError, RuntimeFault) as err:
        _print_error(err, path.name, source)
        return 1
    return 0


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return str(path)


def build_file(filename: str | None = None, out: str | None = None) -> int:
    from .js import build_artifact

    explicit = filename is not None
    resolved = _resolve_entry(filename, "build")
    if resolved is None:
        return 1
    filename, project = resolved
    path, source, module = _load_entry(filename, project=project)
    if module is None:
        return 1
    try:
        title = project.display if project is not None and not explicit else None
        js, html = build_artifact(module, title)
    except CompileError as err:
        _print_error(err, path.name, source)
        return 1

    if out is not None:
        out_mjs = Path(out)
        if not out_mjs.is_absolute():
            out_mjs = Path.cwd() / out_mjs
    elif project is not None and not explicit:
        out_mjs = project.root / "dist" / f"{project.name}.mjs"
    else:
        out_mjs = Path.cwd() / "dist" / f"{path.stem}.mjs"
    out_html = out_mjs.with_suffix(".html")

    try:
        out_mjs.parent.mkdir(parents=True, exist_ok=True)
        out_mjs.write_text(js, encoding="utf-8", newline="\n")
        out_html.write_text(html, encoding="utf-8", newline="\n")
    except OSError as exc:
        print(f"错误[E0003]  写不出构建产物：{exc}", file=sys.stderr)
        print("  提示：确认输出目录有写入权限，或换一个 -o 输出路径。", file=sys.stderr)
        return 1

    print(f"构建完成：{_display_path(out_mjs)}")
    print(f"浏览器交互页：{_display_path(out_html)}")
    print("提示：双击 HTML 可作为命令行式交互页直接打开（弹窗输入，非按钮表单界面）；也可以用 node 运行 .mjs 文件。")
    return 0


def new_project(name: str) -> int:
    target = Path.cwd() / name
    try:
        files = create_project(target, name)
    except ProjectError as err:
        _print_project_error(err)
        return 1
    print(f"已创建项目：{name}/")
    for f in files:
        print(f"  {f.relative_to(Path.cwd()).as_posix()}")
    print(f"下一步：cd {name}，运行 ya run 或 ya build。")
    return 0


def fetch_project(offline: bool = False, locked: bool = False, update: bool = False) -> int:
    from .lock import LOCK_NAME
    from .project import find_project, verify_locked_dependencies, write_lock

    if locked and update:
        _print_project_error(ProjectError(
            "E0003", "--locked 与 --update 不能同时使用",
            "--locked 只按 ya.lock 安装，--update 重新解析并更新 ya.lock；二选一。",
        ))
        return 1
    try:
        project = find_project(Path.cwd(), offline=offline, locked=locked, update=update)
    except ProjectError as err:
        _print_project_error(err)
        return 1
    if project is None:
        _print_project_error(ProjectError(
            "E0003", "当前目录向上没有找到 ya.toml，无法解析项目依赖",
            "在项目根目录运行 ya fetch，或用 ya new 项目名 创建项目。",
        ))
        return 1
    source_names = {"path": "本地路径", "nursery": "本地芽圃目录", "cache": "本地缓存", "remote": "静态芽圃"}
    if not project.dependencies:
        print("当前项目没有声明 [dependencies] 依赖。")
        return 0
    try:
        verify_locked_dependencies(project)
    except ProjectError as err:
        _print_project_error(err)
        return 1
    for name, dep in sorted(project.dependencies.items()):
        src_label = source_names.get(dep.source, dep.source)
        note = "，按 ya.lock 锁定" if dep.locked else ""
        print(f"已就绪：{name} {dep.version}（{src_label}{note}）")
    print(f"依赖解析完成：{len(project.dependencies)} 个")
    if locked:
        print(f"已按 {LOCK_NAME} 锁定版本安装，未改写锁文件。")
    else:
        _, changed = write_lock(project)
        print(f"已写入 {LOCK_NAME}（{len(project.dependencies)} 个依赖）" if changed else f"{LOCK_NAME} 无变化")
    return 0


def pack_project_cli(index_dir: str | None = None, out_dir: str | None = None) -> int:
    from .registry import RegistryError, pack_project, write_to_index

    try:
        zip_path, digest = pack_project(Path.cwd(), Path(out_dir) if out_dir else None)
        print(f"打包完成：{_display_path(zip_path)}")
        print(f"SHA256：{digest}")
        if index_dir:
            idx_path = write_to_index(zip_path, Path(index_dir), digest)
            print(f"已写入芽圃索引：{idx_path}")
    except RegistryError as exc:
        _print_project_error(ProjectError("E0004", exc.message, exc.hint))
        return 1
    return 0


def fmt_path(paths: list[str] | None, check_only: bool = False) -> int:
    from .fmt import format_source

    paths = list(paths) if paths else ["."]
    files: list[Path] = []
    for name in paths:
        path = Path(name)
        if not path.exists():
            print(f"错误[E0001]  找不到文件或目录：{name}", file=sys.stderr)
            print("  提示：确认路径写对了。", file=sys.stderr)
            return 1
        found = sorted(path.rglob("*.ya")) if path.is_dir() else [path]
        if not found:
            print(f"错误[E0001]  在 {name} 下没有找到 .ya 文件", file=sys.stderr)
            return 1
        files.extend(found)
    changed = 0
    for f in files:
        try:
            source = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            print(f"错误[E0002]  文件 {f} 不是 UTF-8 编码，读不出来", file=sys.stderr)
            print("  提示：芽语言源码统一使用 UTF-8 编码，请把文件另存为 UTF-8。", file=sys.stderr)
            return 1
        formatted = format_source(source)
        if formatted != source:
            changed += 1
            if not check_only:
                f.write_text(formatted, encoding="utf-8", newline="\n")
                print(f"已格式化：{f}")
            else:
                print(f"需要格式化：{f}", file=sys.stderr)
                diff = list(difflib.unified_diff(
                    source.splitlines(), formatted.splitlines(),
                    fromfile=f"{_display_path(f)}（当前）", tofile=f"{_display_path(f)}（格式化后）",
                    lineterm="",
                ))
                shown = diff if len(diff) <= 120 else diff[:120] + [f"…（差异过长，省略其余 {len(diff) - 120} 行）"]
                for line in shown:
                    print(line, file=sys.stderr)
    if check_only:
        if changed:
            print(f"有 {changed} 个文件需要格式化；运行 ya fmt 统一风格。", file=sys.stderr)
            return 1
        print(f"格式已符合规范：{len(files)} 个文件")
    else:
        print(f"格式化完成：{len(files)} 个文件，改动 {changed} 个")
    return 0


def test_path(dirname: str | None = None) -> int:
    from . import nodes as N
    from .eval import evaluate_function

    original_cwd = Path.cwd()
    try:
        project = find_project(original_cwd)
    except ProjectError as err:
        _print_project_error(err)
        return 1

    if dirname is None:
        base = project.root if project is not None else original_cwd
        path = (base / "tests" / "ya").resolve()
        shown_dir = str(Path("tests") / "ya")
        run_cwd = base
    else:
        path = Path(dirname)
        path = path.resolve() if path.is_absolute() else (original_cwd / path).resolve()
        shown_dir = dirname
        run_cwd = project.root if (project is not None and project.root in path.parents) else original_cwd

    cases = sorted(path.rglob("*_test.ya")) if path.is_dir() else ([path] if path.is_file() else [])
    if not cases:
        print(f"错误[E0001]  在 {shown_dir} 下没有找到 *_test.ya 测试文件", file=sys.stderr)
        print("  提示：测试文件要以 _test.ya 结尾，例如 tests/ya/stdlib_test.ya。", file=sys.stderr)
        return 1

    previous_cwd = Path.cwd()
    passed = 0
    total = 0
    failed_names: list[str] = []
    try:
        os.chdir(run_cwd)
        for case in cases:
            try:
                rel: Path | str = case.resolve().relative_to(original_cwd)
            except ValueError:
                rel = case
            try:
                module = compile_entry(case, project=project)
            except (CompileError, RuntimeFault) as err:
                total += 1
                failed_names.append(str(rel))
                print(f"失败：{rel}", file=sys.stderr)
                for d in err.diagnostics:
                    print(render(d, d.path or case.name, d.source or ""), file=sys.stderr)
                continue

            items = module.program.items
            main_decl = next((it for it in items if isinstance(it, N.FnDecl) and it.name == "main"), None)
            test_decls = [it for it in items if isinstance(it, N.FnDecl) and it.name.startswith("test_")]
            # 兼容模式：有 main 的文件整文件运行一次；无 main 时按 test_ 函数逐个隔离运行。
            if main_decl is not None or not test_decls:
                units: list[tuple[str, str, N.FnDecl | None]] = [(str(rel), "main", main_decl)]
            else:
                units = [(f"{rel}::{fn.name}", fn.name, fn) for fn in test_decls]

            for label, target_name, fn_decl in units:
                total += 1
                if fn_decl is not None and fn_decl.name != "main" and (fn_decl.params or fn_decl.ret is not None):
                    failed_names.append(label)
                    print(f"失败：{label}", file=sys.stderr)
                    print("  提示：测试函数必须写成无参数、省略返回类型的 fn test_名字() { ... } 形式。", file=sys.stderr)
                    continue
                buf = io.StringIO()
                try:
                    evaluate_function(module.program, target_name, out=buf,
                                      inp=io.StringIO(""), err=buf)
                except ExitRequest as req:
                    failed_names.append(label)
                    print(f"失败：{label}", file=sys.stderr)
                    if buf.getvalue():
                        print(buf.getvalue().rstrip(), file=sys.stderr)
                    print(f"  提示：用例调用了 exit({req.code}) 提前结束；测试里不要用 exit。",
                          file=sys.stderr)
                except (CompileError, RuntimeFault) as err:
                    failed_names.append(label)
                    print(f"失败：{label}", file=sys.stderr)
                    if buf.getvalue():
                        print(buf.getvalue().rstrip(), file=sys.stderr)
                    for d in err.diagnostics:
                        print(render(d, d.path or case.name, d.source or module.source), file=sys.stderr)
                else:
                    passed += 1
                    print(f"通过：{label}")
    finally:
        os.chdir(previous_cwd)

    print(f"测试通过：{passed} / {total}")
    if failed_names:
        print("未通过：" + "、".join(failed_names), file=sys.stderr)
    return 0 if passed == total else 1


def main(argv: list[str] | None = None) -> int:
    # 统一标准流为 UTF-8，避免英文区域 Windows（cp1252）在 Git Bash/管道下输出中文报错时崩溃。
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    if args.command is None:
        parser.print_help()
        return 0

    if args.command == "run":
        return run_file(args.file, args.script_args)
    if args.command == "fmt":
        return fmt_path(args.path, check_only=args.check)
    if args.command == "test":
        return test_path(args.path)
    if args.command == "check":
        return check_file(args.file, as_json=args.json)
    if args.command == "build":
        return build_file(args.file, args.out)
    if args.command == "new":
        return new_project(args.name)
    if args.command == "repl":
        from .repl import run_repl
        return run_repl(history=not args.no_history, history_path=args.history_file)
    if args.command == "lsp":
        from .lsp import serve_stdio
        return serve_stdio()
    if args.command == "fetch":
        return fetch_project(offline=args.offline, locked=args.locked, update=args.update)
    if args.command == "pack":
        return pack_project_cli(index_dir=args.index, out_dir=args.out)

    print(f"ya {args.command}：未知命令。", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
