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
    def test_version(self) -> None:
        result = _run("--version")
        self.assertEqual(result.returncode, 0)
        self.assertIn("ya 0.1.0", result.stdout)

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

    def test_other_commands_are_stubbed(self) -> None:
        result = _run("check", "examples/01_hello.ya")
        self.assertEqual(result.returncode, 3)
        self.assertIn("尚未实现", result.stderr)
        self.assertIn("v0.2", result.stderr)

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
            "ya.resolve, ya.check, ya.lower, ya.eval"
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
        result = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, env=env
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
