"""v0.2 补充测试：覆盖黄金用例之外的错误码与跨模块边界情况。"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from ya.check import check  # noqa: E402
from ya.diagnostics import CompileError, RuntimeFault  # noqa: E402
from ya.eval import evaluate  # noqa: E402
from ya.lex import tokenize  # noqa: E402
from ya.modules import compile_entry  # noqa: E402
from ya.parse import parse  # noqa: E402
from ya.resolve import resolve  # noqa: E402


def run_source(source: str) -> str:
    program = parse(tokenize(source))
    resolve(program)
    check(program)
    out = io.StringIO()
    evaluate(program, out=out, inp=io.StringIO(""))
    return out.getvalue()


def error_code(source: str) -> str:
    try:
        run_source(source)
    except (CompileError, RuntimeFault) as err:
        return err.diagnostics[0].code
    raise AssertionError("预期会报错，但程序成功运行了")


class V02ErrorTest(unittest.TestCase):
    def test_error_codes(self) -> None:
        cases = {
            "E0312": "type Color = | Red | Green\nfn main() {\n    let c: Color = Red\n"
                     "    match c {\n        Blue => print(\"x\")\n        _ => print(\"y\")\n    }\n}",
            "E0503": "fn main() {\n    let x = fn(n: Int) -> Int { n + 1 }\n    match x {\n        _ => print(\"x\")\n    }\n}",
            "E0502": "type Color = | Red | Green\nfn main() {\n    let c: Color = Red\n"
                     "    match c {\n        _ => print(\"兜底\")\n        Red => print(\"红\")\n    }\n}",
            "E0302": "type Shape = | Circle(radius: Float)\nfn main() {\n"
                     "    let c: Shape = Circle(2.0)\n    match c {\n        Circle(a, b) => print(a)\n    }\n}",
            "E0307": "fn main() {\n    let r = 1..3\n    print(r)\n}",
            "E0309": "fn main() {\n    let xs = []\n    print(xs)\n}",
            "E0310": "fn main() {\n    let xs = [1, 2, \"三\"]\n    print(xs)\n}",
            "E0311": "type P = { name: String }\nfn main() {\n"
                     "    let p = P(name: \"小芽\", age: 3)\n    print(p)\n}",
            "E0705": "fn main() {\n    let xs = [1, 2]\n    print(xs.get(-1))\n}",
        }
        for expected, source in cases.items():
            with self.subTest(code=expected):
                self.assertEqual(error_code(source), expected)

    def test_partial_generics_need_annotation(self) -> None:
        for expr in ("None", "Ok(3)", "Err(\"错\")"):
            with self.subTest(expr=expr):
                self.assertEqual(error_code(f"fn main() {{\n    let x = {expr}\n    print(x)\n}}"),
                                 "E0309")

    def test_nested_generics_and_empty_list(self) -> None:
        src = ("fn main() {\n"
               "    let xs: List<Option<Int>> = [Some(1), None]\n"
               "    print(xs)\n"
               "    match xs.get(1) {\n"
               "        Some(v) => print(v)\n"
               "        None => print(\"空\")\n"
               "    }\n"
               "    let ys: List<Int> = []\n"
               "    ys.push(7)\n"
               "    print(\"{ys.len()} / {ys.get(0)}\")\n"
               "}")
        self.assertEqual(run_source(src), "[Some(1), None]\n空\n1 / 7\n")

    def test_record_field_order_and_match_only_enums(self) -> None:
        src = ("type P = { name: String, age: Int }\n"
               "fn main() {\n"
               "    let p = P(age: 3, name: \"小芽\")\n"
               "    print(\"{p.name}:{p.age}\")\n"
               "}\n")
        self.assertEqual(run_source(src), "小芽:3\n")
        self.assertIn("match 目前只支持枚举、Option、Result、Int、Float、String、Bool",
                      _error_message("fn main() {\n    let f = fn(n: Int) -> Int { n + 1 }\n"
                                     "    match f {\n        _ => print(\"任意\")\n    }\n}\n"))


def _error_message(source: str) -> str:
    try:
        run_source(source)
    except (CompileError, RuntimeFault) as err:
        return err.diagnostics[0].message
    raise AssertionError("预期会报错")


class V02ModuleTest(unittest.TestCase):
    def _write(self, base: Path, rel: str, content: str) -> Path:
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_circular_import(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            base = Path(tmp)
            self._write(base, "main.ya", "use a\nfn main() { print(a.hello()) }\n")
            self._write(base, "a.ya", "use b\npub fn hello() -> String { b.hello() }\n")
            self._write(base, "b.ya", "use a\npub fn hello() -> String { a.hello() }\n")
            with self.assertRaises(CompileError) as ctx:
                compile_entry(base / "main.ya")
            self.assertEqual(ctx.exception.diagnostics[0].code, "E0603")

    def test_missing_export_and_alias_conflict(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            base = Path(tmp)
            self._write(base, "main.ya", "use x.a\nuse y.a\nfn main() { print(a.f()) }\n")
            self._write(base, "x/a.ya", "pub fn f() -> Int { 1 }\n")
            self._write(base, "y/a.ya", "pub fn f() -> Int { 2 }\n")
            with self.assertRaises(CompileError) as ctx:
                compile_entry(base / "main.ya")
            self.assertEqual(ctx.exception.diagnostics[0].code, "E0605")

            self._write(base, "main.ya", "use x.a\nfn main() { print(a.missing()) }\n")
            with self.assertRaises(CompileError) as ctx:
                compile_entry(base / "main.ya")
            self.assertEqual(ctx.exception.diagnostics[0].code, "E0604")

    def test_cli_check_reports_imported_module_error(self) -> None:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC)
        env["PYTHONIOENCODING"] = "utf-8"
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            base = Path(tmp)
            self._write(base, "main.ya", "use lib\nfn main() { print(lib.f()) }\n")
            self._write(base, "lib.ya", "pub fn f() -> Int { \"错\" }\n")
            result = subprocess.run(
                [sys.executable, "-m", "ya", "check", "main.ya"],
                cwd=base, env=env, capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("错误[E0301]", result.stderr)
            self.assertIn("lib.ya", result.stderr)


if __name__ == "__main__":
    unittest.main()
