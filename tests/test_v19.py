"""P2-7 回归测试：REPL 历史记录与 Tab 补全（docs/REVIEW.md 第 7 节）。

覆盖：
- 历史文件的编码/解码与合并规则（多行输入、连续去重、条数上限、手写纯文本行、原子写）；
- 会话历史：管道输入只在内存里记、交互模式落盘并在下次会话读回、`:history` 输出、
  多行输入算一条、`:reset` 不清历史、`--no-history` 不写文件；
- Tab 补全：冒号命令、关键字/内建函数/会话绑定、成员补全（内建方法表、内建类型
  `impl` 登记的方法、用户类型方法与记录字段、枚举分支、导入模块的函数与类型）、
  未知接收者不给候选，以及 readline 回调逐个返回候选。
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from ya.repl import (  # noqa: E402
    ReplSession,
    complete_line,
    decode_history_entry,
    default_history_path,
    encode_history_entry,
    load_history,
    merge_history,
    parse_history,
    save_history,
)


class _TtyInput:
    """假装是终端的输入：isatty() 为真，按行吐出内容，读完返回空串。"""

    def __init__(self, lines: list[str]) -> None:
        self._lines = list(lines)

    def isatty(self) -> bool:
        return True

    def readline(self) -> str:
        return self._lines.pop(0) if self._lines else ""


def _session(*sources: str) -> ReplSession:
    """建一个会话并依次执行若干输入；预置输入若报错直接让测试失败。"""
    out, err = io.StringIO(), io.StringIO()
    session = ReplSession(out=out, inp=io.StringIO(""), err=err)
    for src in sources:
        session.execute(src)
    if err.getvalue():
        raise AssertionError("REPL 预置输入出错：\n" + err.getvalue())
    return session


class HistoryFileTest(unittest.TestCase):
    def test_encode_decode_round_trip(self) -> None:
        line = "fn f() -> Int {\n    1\n}"
        self.assertEqual(decode_history_entry(encode_history_entry(line)), line)
        self.assertEqual(decode_history_entry("  "), None)
        self.assertEqual(decode_history_entry("1 + 2"), "1 + 2")  # 手写纯文本行

    def test_parse_skips_blank_and_consecutive_duplicates(self) -> None:
        text = '"1 + 2"\n\n"1 + 2"\n"let a = 1"\n"1 + 2"\n'
        self.assertEqual(parse_history(text), ["1 + 2", "let a = 1", "1 + 2"])

    def test_parse_keeps_multiline_entry_as_one(self) -> None:
        entry = encode_history_entry("fn f() -> Int {\n    1\n}")
        self.assertEqual(parse_history(entry + "\n"), ["fn f() -> Int {\n    1\n}"])

    def test_parse_respects_limit(self) -> None:
        text = "".join(encode_history_entry(f"line {i}") + "\n" for i in range(10))
        self.assertEqual(parse_history(text, limit=3), ["line 7", "line 8", "line 9"])

    def test_merge_ignores_blank_and_repeat(self) -> None:
        entries = ["a"]
        self.assertEqual(merge_history(entries, "   "), ["a"])
        self.assertEqual(merge_history(entries, "a"), ["a"])
        self.assertEqual(merge_history(entries, "b"), ["a", "b"])
        self.assertEqual(merge_history(["a", "b", "c"], "d", limit=2), ["c", "d"])

    def test_save_and_load_round_trip_creates_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "repl_history"
            save_history(path, ["1 + 2", "fn f() {\n    1\n}"])
            self.assertTrue(path.is_file())
            self.assertEqual(load_history(path), ["1 + 2", "fn f() {\n    1\n}"])
            self.assertEqual(list(path.parent.iterdir()), [path])  # 临时文件已替换掉

    def test_load_missing_or_broken_file_is_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(load_history(Path(tmp) / "nope"), [])
            broken = Path(tmp) / "broken"
            broken.write_bytes(b"\xff\xfe\x00")
            self.assertEqual(load_history(broken), [])

    def test_default_history_path_follows_env(self) -> None:
        with mock.patch.dict(os.environ, {"YA_REPL_HISTORY": "D:/tmp/hist"}):
            self.assertEqual(default_history_path(), Path("D:/tmp/hist"))
        with mock.patch.dict(os.environ, {"YA_REPL_HISTORY": "  "}):
            self.assertIsNone(default_history_path())
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(Path, "home", return_value=Path("D:/home")):
            self.assertEqual(default_history_path(), Path("D:/home/.ya/repl_history"))
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(Path, "home", side_effect=RuntimeError("no home")):
            self.assertIsNone(default_history_path())  # 拿不到主目录就不落盘


class ReplHistoryTest(unittest.TestCase):
    def test_pipe_input_records_in_memory_without_writing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "repl_history"
            out, err = io.StringIO(), io.StringIO()
            session = ReplSession(out=out, inp=io.StringIO("1 + 2\n:quit\n"), err=err,
                                  history_path=path)
            self.assertEqual(session.run(), 0)
            self.assertEqual(session.history, ["1 + 2", ":quit"])
            self.assertFalse(path.exists())  # 管道输入不落盘
            self.assertEqual(out.getvalue(), "3\n")  # 也不打印欢迎语与提示符
            self.assertEqual(err.getvalue(), "")

    def test_interactive_writes_history_and_next_session_reads_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ya" / "repl_history"
            first = ReplSession(out=io.StringIO(), inp=_TtyInput(["let a = 1\n", ":quit\n"]),
                                err=io.StringIO(), history_path=path)
            self.assertEqual(first.run(), 0)
            self.assertTrue(path.is_file())
            self.assertEqual(first.history, ["let a = 1", ":quit"])

            second = ReplSession(out=io.StringIO(), inp=_TtyInput(["2 + 2\n"]),
                                 err=io.StringIO(), history_path=path)
            second.run()
            self.assertEqual(second.history, ["let a = 1", ":quit", "2 + 2"])
            self.assertEqual(load_history(path), second.history)

    def test_history_command_lists_entries_and_reports_empty(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        session = ReplSession(out=out, inp=io.StringIO(":history\nlet a = 1\n:history\n"),
                              err=err)
        session.run()
        text = out.getvalue()
        self.assertIn("（还没有历史记录）", text)  # 第一次 :history 不把自己算进去
        self.assertIn("   1  :history", text)
        self.assertIn("   2  let a = 1", text)

    def test_multiline_input_is_one_entry(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        session = ReplSession(out=out, inp=io.StringIO("fn f() -> Int {\n    1\n}\nf()\n"),
                              err=err)
        session.run()
        self.assertEqual(session.history, ["fn f() -> Int {\n    1\n}", "f()"])
        self.assertEqual(out.getvalue(), "1\n")

    def test_reset_keeps_history(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        session = ReplSession(out=out, inp=io.StringIO("let a = 1\n:reset\n:history\n"),
                              err=err)
        session.run()
        self.assertEqual(session.history, ["let a = 1", ":reset", ":history"])
        self.assertIn("   2  :reset", out.getvalue())

    def test_history_disabled_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "repl_history"
            session = ReplSession(out=io.StringIO(), inp=_TtyInput(["1 + 1\n"]),
                                  err=io.StringIO(), history=False, history_path=path)
            session.run()
            self.assertIsNone(session.history_file)
            self.assertFalse(path.exists())
            self.assertEqual(session.history, ["1 + 1"])  # 内存里仍然记

    def test_empty_history_path_disables_file(self) -> None:
        session = ReplSession(out=io.StringIO(), inp=io.StringIO(""), err=io.StringIO(),
                              history_path="  ")
        self.assertIsNone(session.history_file)

    def test_cli_pipe_still_silent_with_flags(self) -> None:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC)
        env["PYTHONIOENCODING"] = "utf-8"
        result = subprocess.run(
            [sys.executable, "-m", "ya", "repl", "--no-history"],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
            input="1 + 2\n:quit\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "3\n")
        self.assertEqual(result.stderr, "")


class CompletionTest(unittest.TestCase):
    def test_word_completion_covers_keywords_builtins_and_session_names(self) -> None:
        session = _session(
            "let total = 1",
            "fn square(n: Int) -> Int { n * n }",
            "type Point = { x: Int, y: Int }",
        )
        prefix, names = session.complete("")
        self.assertEqual(prefix, "")
        self.assertLessEqual({"let", "fn", "if", "HashMap", "total", "square", "Point"},
                             set(names))

    def test_word_completion_filters_by_prefix(self) -> None:
        session = _session("let total = 1", "fn square(n: Int) -> Int { n * n }")
        self.assertEqual(session.complete("sq"), ("sq", ["square"]))
        self.assertEqual(session.complete("pri"), ("pri", ["print", "print_err"]))
        self.assertIn("total", session.complete("to")[1])
        self.assertEqual(session.complete("zzz"), ("zzz", []))

    def test_command_completion(self) -> None:
        session = _session()
        self.assertEqual(session.complete(":h"), (":h", [":h", ":help", ":history"]))
        self.assertEqual(session.complete(":v"), (":v", [":v", ":vars"]))
        self.assertEqual(session.complete(":q"), (":q", [":q", ":quit"]))
        self.assertEqual(session.complete("let x = :h")[1], [])  # 不在行首不补命令

    def test_member_completion_for_builtin_methods(self) -> None:
        session = _session("let xs = [1, 2, 3]")
        prefix, names = session.complete("xs.")
        self.assertEqual(prefix, "")
        self.assertLessEqual({"len", "push", "sort", "sort_by", "try_get"}, set(names))
        self.assertEqual(session.complete("xs.pu"), ("pu", ["push"]))

    def test_member_completion_includes_builtin_impl_methods(self) -> None:
        session = _session(
            "impl Int {\n"
            "    fn triple(self) -> Int {\n"
            "        return self * 3\n"
            "    }\n"
            "}\n",
            "let n = 3",
        )
        _prefix, names = session.complete("n.")
        self.assertIn("triple", names)
        self.assertIn("to_float", names)  # 内建方法表仍在
        self.assertEqual(session.complete("n.tri"), ("tri", ["triple"]))

    def test_member_completion_for_record_fields_and_methods(self) -> None:
        session = _session(
            "type Point = { x: Int, y: Int }",
            "impl Point {\n"
            "    fn sum(self) -> Int {\n"
            "        return self.x + self.y\n"
            "    }\n"
            "}\n",
            "let p = Point(x: 1, y: 2)",
        )
        _prefix, names = session.complete("p.")
        self.assertLessEqual({"x", "y", "sum"}, set(names))

    def test_member_completion_for_enum_variants(self) -> None:
        session = _session(
            "type Shape =\n"
            "    | Circle(radius: Float)\n"
            "    | Rect(width: Float, height: Float)\n",
        )
        _prefix, names = session.complete("Shape.")
        self.assertLessEqual({"Circle", "Rect"}, set(names))
        self.assertIn("Circle", session.complete("")[1])  # 枚举分支也能当名字补

    def test_member_completion_for_imported_module(self) -> None:
        session = _session("use stdlib.text")
        _prefix, names = session.complete("text.")
        self.assertLessEqual({"to_int", "split", "join"}, set(names))
        self.assertEqual(session.complete("text.to_i"), ("to_i", ["to_int"]))

    def test_unknown_receiver_gives_no_candidates(self) -> None:
        session = _session()
        self.assertEqual(session.complete("nope."), ("", []))
        self.assertEqual(complete_line(session, "1 + "), ("", sorted(session.complete("")[1])))

    def test_readline_callback_returns_candidates_one_by_one(self) -> None:
        session = _session("fn square(n: Int) -> Int { n * n }")
        session._readline = None  # 不依赖真实 readline
        self.assertEqual(session._readline_complete("sq", 0), "square")
        self.assertIsNone(session._readline_complete("sq", 1))


if __name__ == "__main__":
    unittest.main()
