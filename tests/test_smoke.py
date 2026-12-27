"""冒烟测试：验证项目骨架与 v0.1 基本可用。

运行方式（在仓库根目录）：
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def _run(*args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "ya", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=ROOT,
        input=stdin,
    )


class CliSmokeTest(unittest.TestCase):
    def test_chinese_output_survives_cp1252_stdout(self) -> None:
        # 复现英文区域 Windows 管道/Git Bash：即便启动时 stdout 被设为 cp1252，中文输出也不崩。
        env = dict(os.environ, PYTHONPATH=str(SRC), PYTHONIOENCODING="cp1252")
        result = subprocess.run(
            [sys.executable, "-m", "ya", "check", "examples/01_hello.ya"],
            cwd=ROOT, env=env, capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("检查通过", result.stdout)

    def test_version(self) -> None:
        result = _run("--version")
        self.assertEqual(result.returncode, 0)
        self.assertIn("ya 0.7.0", result.stdout)

    def test_help(self) -> None:
        result = _run("--help")
        self.assertEqual(result.returncode, 0)
        for name in ("run", "check", "build", "new", "fmt", "test", "repl"):
            self.assertIn(name, result.stdout)

    def test_run_hello(self) -> None:
        result = _run("run", "examples/01_hello.ya")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "你好，世界！\n")
        self.assertEqual(result.stderr, "")

    def test_run_wordbook(self) -> None:
        stdin = ("3\napple\n苹果\n1\n苹果\n5\n0\n")
        result = _run("run", "examples/11_wordbook.ya", stdin=stdin)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("已加入「apple」", result.stdout)
        self.assertIn("本轮答对 1 / 1 个", result.stdout)
        self.assertIn("全部复习次数：1", result.stdout)
        self.assertIn("再见，下次继续发芽！", result.stdout)

    def test_check_ok(self) -> None:
        result = _run("check", "examples/05_shapes.ya")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "检查通过：05_shapes.ya\n")

    def test_check_error(self) -> None:
        result = _run("check", "tests/golden/013_non_exhaustive_match.ya")
        self.assertEqual(result.returncode, 1)
        self.assertIn("错误[E0501]", result.stderr)

    def test_fmt_check(self) -> None:
        result = _run("fmt", "--check", "examples/01_hello.ya")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("格式已符合规范", result.stdout)

    def test_ya_test(self) -> None:
        result = _run("test")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("测试通过：1 / 1", result.stdout)

    def test_build_without_file_needs_project(self) -> None:
        result = _run("build")
        self.assertEqual(result.returncode, 1)
        self.assertIn("错误[E0003]", result.stderr)
        self.assertIn("ya new", result.stderr)

    def test_missing_file_is_friendly(self) -> None:
        result = _run("run", "examples/no_such_file.ya")
        self.assertEqual(result.returncode, 1)
        self.assertIn("找不到文件", result.stderr)


class LayoutSmokeTest(unittest.TestCase):
    def test_examples_exist(self) -> None:
        examples = sorted((ROOT / "examples").glob("*.ya"))
        self.assertGreaterEqual(len(examples), 10)

    def test_docs_exist(self) -> None:
        for name in ("PLAN.md", "SPEC.md", "ERRORS.md"):
            self.assertTrue((ROOT / "docs" / name).is_file(), name)

    def test_modules_importable(self) -> None:
        code = (
            "import ya, ya.cli, ya.diagnostics, ya.lex, ya.parse, "
            "ya.resolve, ya.check, ya.lower, ya.eval, ya.types, ya.modules, "
            "ya.js, ya.project"
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
        result = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, env=env
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
