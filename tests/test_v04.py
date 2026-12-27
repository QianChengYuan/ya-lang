"""v0.4 补充测试：交互式 REPL 与文档网站生成器。"""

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
TOOLS = ROOT / "tools"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(TOOLS))

import build_site  # noqa: E402
from ya.repl import ReplSession, needs_more  # noqa: E402


def _repl(input_text: str) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    code = ReplSession(out=out, inp=io.StringIO(input_text), err=err).run()
    return code, out.getvalue(), err.getvalue()


def _cli(*args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
        input=stdin,
    )


class ReplTest(unittest.TestCase):
    def test_expressions_and_state(self) -> None:
        code, out, err = _repl(
            "let x = 2\n"
            "var total = 10\n"
            "total = total + x * 3\n"
            "total\n"
            "fn square(n: Int) -> Int { n * n }\n"
            "square(total)\n"
            "\"你好，{x}\"\n"
            "[1, 2, 3]\n"
            ":vars\n"
        )
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertEqual(
            out,
            "16\n256\n\"你好，2\"\n[1, 2, 3]\nlet x: Int = 2\nvar total: Int = 16\n",
        )

    def test_multiline_input_and_types(self) -> None:
        code, out, err = _repl(
            "fn add(a: Int, b: Int) -> Int {\n"
            "    a + b\n"
            "}\n"
            "add(\n"
            "    1,\n"
            "    2\n"
            ")\n"
            "type Point = { x: Int, y: Int }\n"
            "let p = Point(x: 3, y: 4)\n"
            "p.x + p.y\n"
            "1 +\n"
            "2\n"
        )
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertEqual(out, "3\n7\n3\n")

    def test_function_reads_and_updates_global_var(self) -> None:
        code, out, err = _repl(
            "var count = 0\n"
            "fn bump() { count = count + 1 }\n"
            "bump()\n"
            "bump()\n"
            "count\n"
            "for i in 1..=3 {\n"
            "    print(i * 2)\n"
            "}\n"
        )
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertEqual(out, "2\n2\n4\n6\n")

    def test_errors_do_not_end_session_and_roll_back(self) -> None:
        code, out, err = _repl(
            "let good = 1\n"
            "let bad: Int = \"文本\"\n"
            "bad\n"
            "good\n"
            "fn boom() -> Int { 1 / 0 }\n"
            "boom()\n"
            "fn ok() -> Int { 42 }\n"
            "ok()\n"
        )
        self.assertEqual(code, 0)
        self.assertEqual(out, "1\n42\n")
        self.assertIn("错误[E0301]", err)
        self.assertIn("错误[E0401]", err)
        self.assertIn("错误[E0701]", err)
        self.assertIn("<repl>", err)
        self.assertIn("提示：", err)

    def test_return_outside_function_reports_e0206(self) -> None:
        code, out, err = _repl("return 1\n")
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertIn("错误[E0206]", err)
        self.assertIn("return 只能写在函数里", err)
        self.assertIn("提示：", err)

    def test_use_stdlib_in_repl(self) -> None:
        code, out, err = _repl(
            "use stdlib.text\n"
            "match text.to_int(\"42\") {\n"
            "    Ok(n) => n + 1\n"
            "    Err(reason) => 0\n"
            "}\n"
        )
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertEqual(out, "43\n")

    def test_commands_help_vars_reset_and_quit(self) -> None:
        code, out, err = _repl(
            "let a = 5\n"
            ":help\n"
            ":vars\n"
            ":reset\n"
            ":vars\n"
            "a\n"
            ":quit\n"
            "2 + 2\n"
        )
        self.assertEqual(code, 0)
        self.assertIn("可用命令：", out)
        self.assertIn("let a: Int = 5", out)
        self.assertIn("（还没有变量）", out)
        self.assertIn("已重置会话。", out)
        self.assertNotIn("4\n", out)
        self.assertIn("错误[E0401]", err)

    def test_unknown_command_is_friendly(self) -> None:
        code, out, err = _repl(":foo\n")
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertIn("未知命令「:foo」", err)

    def test_needs_more(self) -> None:
        self.assertTrue(needs_more("fn f() -> Int {"))
        self.assertTrue(needs_more("1 +"))
        self.assertTrue(needs_more("let x ="))
        self.assertTrue(needs_more("add(1,"))
        self.assertFalse(needs_more("1 + 2"))
        self.assertFalse(needs_more("fn f() { 1 }"))
        self.assertFalse(needs_more("\"没闭合"))

    def test_cli_pipe(self) -> None:
        result = _cli("-m", "ya", "repl", stdin="1 + 2\n:quit\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "3\n")
        self.assertEqual(result.stderr, "")


class SiteTest(unittest.TestCase):
    def test_markdown_features(self) -> None:
        source = (
            "## 标题\n\n"
            "段落里有 **粗体**、[规范](SPEC.md) 和 `x < y`。\n\n"
            "强调可以跨代码片段：**入口叫 `main`**。\n\n"
            "| 名称 | 说明 |\n"
            "| ---- | :---: |\n"
            "| `a \\| b` | 转义竖线 |\n\n"
            "```ya\nlet x = 1\n```\n\n"
            "- 第一项\n"
            "  - 子项\n"
        )
        body, toc = build_site.render_markdown(source, {"SPEC.md": "spec.html"})
        self.assertIn("<h2 id=\"h-1\">标题</h2>", body)
        self.assertIn("<strong>粗体</strong>", body)
        self.assertIn("<strong>入口叫 <code>main</code></strong>", body)
        self.assertIn('href="spec.html"', body)
        self.assertIn("<code>x &lt; y</code>", body)
        self.assertIn("<code>a | b</code>", body)
        self.assertIn("text-align:center", body)
        self.assertIn('<code class="language-ya">let x = 1</code>', body)
        self.assertIn("<ul>", body)
        self.assertEqual(toc, [(2, "h-1", "标题")])

    def test_build_site_writes_pages_and_assets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            written = build_site.build_site(ROOT, out)
            names = {p.name for p in written}
            self.assertEqual(
                names,
                {"index.html", "playground.html", "getting-started.html", "spec.html",
                 "errors.html", "plan.html", "style.css"},
            )
            index = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn("芽语言", index)
            self.assertIn('href="getting-started.html"', index)
            self.assertIn("v0.9.0", index)

            errors = (out / "errors.html").read_text(encoding="utf-8")
            self.assertIn("E0206", errors)
            self.assertIn("<table>", errors)

            spec = (out / "spec.html").read_text(encoding="utf-8")
            self.assertIn("Q10", spec)
            self.assertIn("v0.4", spec)

            getting_started = (out / "getting-started.html").read_text(encoding="utf-8")
            self.assertIn('href="spec.html"', getting_started)
            self.assertIn("ya repl", getting_started)

            css = (out / "assets" / "style.css").read_text(encoding="utf-8")
            self.assertIn(".code-block", css)
            self.assertIn(".hero-showcase", css)
            self.assertIn("hero-showcase", index)
            for page in ("index", "playground", "getting-started", "spec", "errors", "plan"):
                html = (out / f"{page}.html").read_text(encoding="utf-8")
                self.assertIn('<link rel="stylesheet" href="assets/style.css">', html)
                self.assertIn('<footer class="site-footer">', html)

    def test_build_site_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "docs-site"
            result = _cli("tools/build_site.py", "--out", str(out))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("文档网站已生成", result.stdout)
            self.assertTrue((out / "index.html").is_file())
            self.assertTrue((out / "assets" / "style.css").is_file())


if __name__ == "__main__":
    unittest.main()
