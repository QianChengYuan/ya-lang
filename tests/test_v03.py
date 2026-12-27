"""v0.3 补充测试：格式化器、ya test、语法高亮清单与标准库。"""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from ya.fmt import format_source  # noqa: E402
from ya.lex import tokenize  # noqa: E402
from ya.parse import parse  # noqa: E402


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "ya", *args],
        cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
    )


def _ast_repr(node):
    if isinstance(node, (list, tuple)):
        return [_ast_repr(x) for x in node]
    if dataclasses.is_dataclass(node) and not isinstance(node, type):
        return (type(node).__name__, tuple(
            (f.name, _ast_repr(getattr(node, f.name)))
            for f in dataclasses.fields(node)
            if not f.name.endswith("span") and f.name not in ("module", "ty", "sym", "type_info")
        ))
    return node


class FormatterTest(unittest.TestCase):
    def test_idempotent_and_semantics_preserved(self) -> None:
        files = (sorted((ROOT / "examples").glob("*.ya"))
                 + sorted((ROOT / "stdlib").glob("*.ya"))
                 + sorted((ROOT / "tests/ya").glob("*.ya"))
                 + sorted((ROOT / "tests/golden").glob("*.ya")))
        self.assertGreaterEqual(len(files), 30)
        for path in files:
            with self.subTest(file=path.name):
                src = path.read_text(encoding="utf-8")
                once = format_source(src)
                twice = format_source(once)
                self.assertEqual(once, twice, "fmt 必须幂等")
                self.assertEqual(_ast_repr(parse(tokenize(src))),
                                 _ast_repr(parse(tokenize(once))),
                                 "fmt 不能改变语法树语义")

    def test_fmt_check_cli(self) -> None:
        result = _run("fmt", "--check", "examples", "stdlib", "tests/ya")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(b"\r\n", (ROOT / "examples/11_wordbook.ya").read_bytes())
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            p = Path(tmp) / "messy.ya"
            p.write_text('fn main(){\n  print(  "hi" )\n}\n', encoding="utf-8")
            check = _run("fmt", "--check", str(p))
            self.assertEqual(check.returncode, 1)
            applied = _run("fmt", str(p))
            self.assertEqual(applied.returncode, 0)
            self.assertEqual(p.read_text(encoding="utf-8"),
                             'fn main() {\n    print("hi")\n}\n')


class V03CliTest(unittest.TestCase):
    def test_ya_test_command(self) -> None:
        result = _run("test")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("测试通过：1 / 1", result.stdout)

    def test_stdlib_all_check(self) -> None:
        for name in ("text", "math", "list", "map", "io", "test"):
            with self.subTest(module=name):
                result = _run("check", f"stdlib/{name}.ya")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_vscode_grammar_and_manifest(self) -> None:
        grammar = json.loads((ROOT / "syntaxes/ya.tmLanguage.json").read_text(encoding="utf-8"))
        self.assertEqual(grammar["scopeName"], "source.ya")
        self.assertIn("patterns", grammar)
        manifest = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["contributes"]["grammars"][0]["path"],
                         "./syntaxes/ya.tmLanguage.json")


if __name__ == "__main__":
    unittest.main()