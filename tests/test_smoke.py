"""冒烟测试：验证项目骨架与 v0.1 基本可用。

运行方式（在仓库根目录）：
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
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
        self.assertIn("ya 0.8.0", result.stdout)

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

    def test_multiple_independent_errors_and_specific_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "multi.ya"
            p.write_text(
                'fn main() {\n    let a = "x" + 1\n    let b = nope\n    let c = "y" - 2\n}\n',
                encoding="utf-8",
            )
            result = _run("check", str(p))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.count("错误[E0301]"), 2, result.stderr)
        self.assertEqual(result.stderr.count("错误[E0401]"), 1, result.stderr)
        self.assertNotIn("E0305", result.stderr)
        self.assertIn(".to_string()", result.stderr)
        self.assertIn("左边是 String", result.stderr)
        self.assertIn("右边是 Int", result.stderr)

    def test_break_outside_loop_and_inside_loop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside.ya"
            outside.write_text('fn main() {\n    break\n}\n', encoding="utf-8")
            bad = _run("check", str(outside))
            self.assertEqual(bad.returncode, 1)
            self.assertIn("E0207", bad.stderr)
            self.assertNotIn("先用 let 声明", bad.stderr)

            inside = Path(tmp) / "inside.ya"
            inside.write_text('fn main() {\n    var i = 0\n    while true {\n        i = i + 1\n        if i > 3 { break }\n        if i == 1 { continue }\n        print(i)\n    }\n}\n', encoding="utf-8")
            ok = _run("run", str(inside))
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertEqual(ok.stdout, "2\n3\n")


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

    def test_non_editable_wheel_includes_stdlib(self) -> None:
        """普通 pip install（非 -e）后，离开仓库目录也能导入随包分发的标准库。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            wheels = base / "wheels"
            site = base / "site"
            outside = base / "outside"
            for d in (wheels, site, outside):
                d.mkdir()
            cmd = [
                sys.executable, "-m", "pip", "wheel", str(ROOT),
                "--no-deps", "--no-build-isolation", "-w", str(wheels),
            ]
            build_dirs = [ROOT / "build"] + list((ROOT / "src").glob("*.egg-info"))
            existed = {d: d.exists() for d in build_dirs}
            try:
                built = subprocess.run(
                    cmd, cwd=base, capture_output=True, text=True, encoding="utf-8"
                )
            finally:
                for d in build_dirs:
                    if not existed[d] and d.is_dir():
                        shutil.rmtree(d, ignore_errors=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            whl = next(wheels.glob("*.whl"))
            with zipfile.ZipFile(whl) as zf:
                names = set(zf.namelist())
            self.assertIn("ya/stdlib/text.ya", names)
            self.assertIn("ya/stdlib/test.ya", names)

            installed = subprocess.run(
                [sys.executable, "-m", "pip", "install", str(whl),
                 "--no-deps", "--target", str(site)],
                cwd=base, capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(installed.returncode, 0, installed.stderr)
            prog = outside / "hello_std.ya"
            prog.write_text(
                'use stdlib.text\nfn main() {\n    print(text.len("小芽"))\n}\n',
                encoding="utf-8",
            )
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            env.update(PYTHONPATH=str(site), PYTHONIOENCODING="utf-8")
            ran = subprocess.run(
                [sys.executable, "-m", "ya", "run", str(prog)],
                cwd=outside, env=env, capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(ran.returncode, 0, ran.stderr)
            self.assertEqual(ran.stdout, "2\n")


if __name__ == "__main__":
    unittest.main()
