"""P2-2 文本拼接与 IO 补齐回归（docs/REVIEW.md 第 7 节）：

- 内建 `join_text`：文本列表一次性拼接（O(n)），`stdlib.text.join` / `stdlib.list.join_strings` 改为委托给它；
- 新增 `stdlib.path`：`join` / `dirname` / `basename` / `extname` / `is_absolute`（纯芽语言实现，两端天然一致）；
- IO 补齐：`print_err`（stderr）、`append_file`（追加写）、`env_get`（环境变量）、`exit`（退出码）；
- 退出码两端一致：取低 8 位（`exit(300)` → 44、`exit(-1)` → 255）；`ya test` 里调用 `exit` 记为失败。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))


def _env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env


def _interp(path: Path, cwd: Path, extra_env: dict[str, str] | None = None,
            ) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ya", "run", str(path)],
        cwd=cwd, env=_env(extra_env), capture_output=True, text=True,
        encoding="utf-8", timeout=180,
    )


def _build_and_node(case: unittest.TestCase, path: Path, tmp: Path, cwd: Path,
                    extra_env: dict[str, str] | None = None,
                    ) -> subprocess.CompletedProcess[str]:
    if shutil.which("node") is None:
        case.skipTest("没有找到 node，跳过 JS 后端差分测试")
    out = tmp / (path.stem + ".mjs")
    build = subprocess.run(
        [sys.executable, "-m", "ya", "build", str(path), "-o", str(out)],
        cwd=ROOT, env=_env(extra_env), capture_output=True, text=True,
        encoding="utf-8", timeout=180,
    )
    case.assertEqual(build.returncode, 0, f"ya build 失败：\n{build.stdout}\n{build.stderr}")
    return subprocess.run(
        ["node", str(out)], cwd=cwd, env=_env(extra_env), capture_output=True,
        text=True, encoding="utf-8", timeout=180,
    )


def run_both_same(case: unittest.TestCase, source: str,
                  extra_env: dict[str, str] | None = None,
                  ) -> subprocess.CompletedProcess[str]:
    """同一份源码分别走解释器与 JS 产物：退出码 / stdout / stderr 必须逐字一致，返回解释器结果。

    程序在临时目录里运行，相对路径的读写都落在那里。
    """
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        path = tmp / "main.ya"
        path.write_text(source, encoding="utf-8", newline="\n")
        py = _interp(path, tmp, extra_env)
        js = _build_and_node(case, path, tmp, tmp, extra_env)
        case.assertEqual(py.returncode, js.returncode,
                         f"退出码不同：解释器 {py.returncode} / JS {js.returncode}\n"
                         f"{py.stderr}\n---\n{js.stderr}")
        case.assertEqual(py.stdout, js.stdout, "stdout 两端不一致")
        case.assertEqual(py.stderr, js.stderr, "stderr 两端不一致")
        return py


def compile_error(source: str) -> str:
    """编译一段源码（预期失败），返回 cli 的 stderr 文本。"""
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        path = tmp / "main.ya"
        path.write_text(source, encoding="utf-8", newline="\n")
        res = _interp(path, tmp)
        if res.returncode == 0:
            raise AssertionError("预期编译失败，但程序成功运行了：\n" + res.stdout)
        return res.stderr


class JoinTextTest(unittest.TestCase):
    def test_values_and_stdlib_delegation(self) -> None:
        src = (
            "use stdlib.text\n"
            "use stdlib.list\n"
            "\n"
            "fn main() {\n"
            "    print(join_text([], \"-\"))\n"
            "    print(join_text([\"a\"], \"-\"))\n"
            "    print(join_text([\"a\", \"b\", \"c\"], \"-\"))\n"
            "    print(join_text([\"甲\", \"乙\"], \"、\"))\n"
            "    print(join_text([\"a\", \"b\"], \"\"))\n"
            "    print(text.join([\"x\", \"y\"], \"|\"))\n"
            "    print(list.join_strings([\"p\", \"q\"], \"+\"))\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "\na\na-b-c\n甲、乙\nab\nx|y\np+q\n")

    def test_builder_idiom_is_linear(self) -> None:
        # 用 List<String> 收集片段、最后一次性拼接：1000 段也不退化成 O(n²)。
        src = (
            "fn main() {\n"
            "    var parts: List<String> = []\n"
            "    for i in 0..1000 {\n"
            "        parts.push(\"片段{i}\")\n"
            "    }\n"
            "    print(join_text(parts, \"\").len())\n"
            "    print(join_text(parts, \",\").len())\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        # 「片段」2 个字符 + i 的十进制位数（0..999 共 10 + 180 + 2700 = 2890 位）= 4890；
        # 再加 999 个分隔符 = 5889。
        self.assertEqual(res.stdout, "4890\n5889\n")

    def test_builtin_as_value(self) -> None:
        src = (
            "fn main() {\n"
            "    let f = join_text\n"
            "    print(f([\"a\", \"b\"], \"-\"))\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "a-b\n")

    def test_type_and_arity_errors(self) -> None:
        # 列表字面量会按形参类型 List<String> 推断，元素类型不符报 E0301。
        err = compile_error("fn main() {\n    print(join_text([1, 2], \"-\"))\n}\n")
        self.assertIn("E0301", err)
        self.assertIn("String", err)
        cases = (
            "fn main() {\n    print(join_text(\"ab\", \"-\"))\n}\n",
            "fn main() {\n    print(join_text([\"a\"], 1))\n}\n",
            "fn main() {\n    print(join_text([\"a\"]))\n}\n",
        )
        for src in cases:
            with self.subTest(src=src):
                err = compile_error(src)
                self.assertIn("E0302", err)
                self.assertIn("join_text", err)

    def test_variadic_builtin_cannot_be_a_value(self) -> None:
        err = compile_error("fn main() {\n    let p = print_err\n    p(\"x\")\n}\n")
        self.assertIn("E0309", err)


class PathTest(unittest.TestCase):
    def test_values(self) -> None:
        src = (
            "use stdlib.path\n"
            "\n"
            "fn main() {\n"
            "    print(path.join([\"a\", \"b\", \"c.txt\"]))\n"
            "    print(path.join([\"a/\", \"b\", \"\", \"c\"]))\n"
            "    print(path.join([\"a\", \"/abs\", \"c\"]))\n"
            "    print(path.join([\"a\\\\b\", \"c\"]))\n"
            "    print(path.join([]))\n"
            "    print(path.dirname(\"a/b/c.txt\"))\n"
            "    print(path.dirname(\"a\"))\n"
            "    print(path.dirname(\"/a\"))\n"
            "    print(path.dirname(\"C:/a/b\"))\n"
            "    print(path.dirname(\"a/b/\"))\n"
            "    print(path.basename(\"a\\\\b\\\\c.txt\"))\n"
            "    print(path.basename(\"a/b/\"))\n"
            "    print(path.basename(\"/\"))\n"
            "    print(path.basename(\"c.txt\"))\n"
            "    print(path.extname(\"a/b/c.tar.gz\"))\n"
            "    print(path.extname(\".gitignore\"))\n"
            "    print(path.extname(\"noext\"))\n"
            "    print(path.is_absolute(\"/tmp\"))\n"
            "    print(path.is_absolute(\"C:/tmp\"))\n"
            "    print(path.is_absolute(\"tmp\"))\n"
            "    print(path.is_absolute(\"\"))\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout,
            "a/b/c.txt\n"
            "a/b/c\n"
            "/abs/c\n"
            "a/b/c\n"
            "\n"
            "a/b\n"
            ".\n"
            "/\n"
            "C:/a\n"
            "a/b\n"
            "c.txt\n"
            "b\n"
            "\n"
            "c.txt\n"
            ".gz\n"
            "\n"
            "\n"
            "true\n"
            "true\n"
            "false\n"
            "false\n",
        )


class StderrTest(unittest.TestCase):
    def test_print_err_goes_to_stderr(self) -> None:
        src = (
            "use stdlib.io\n"
            "\n"
            "fn main() {\n"
            "    print(\"out\")\n"
            "    print_err(\"err\", 1, true)\n"
            "    io.print_err_line(\"第二行\")\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "out\n")
        self.assertEqual(res.stderr, "err 1 true\n第二行\n")


class AppendFileTest(unittest.TestCase):
    def test_write_append_and_read_back(self) -> None:
        src = (
            "use stdlib.io\n"
            "\n"
            "fn main() {\n"
            "    match write_file(\"a.txt\", \"第一行\\n\") {\n"
            "        Ok(_) => print(\"w ok\")\n"
            "        Err(_) => print(\"w err\")\n"
            "    }\n"
            "    match append_file(\"a.txt\", \"第二行\\n\") {\n"
            "        Ok(_) => print(\"a ok\")\n"
            "        Err(_) => print(\"a err\")\n"
            "    }\n"
            "    match io.append_text(\"a.txt\", \"第三行\\n\") {\n"
            "        Ok(_) => print(\"a2 ok\")\n"
            "        Err(_) => print(\"a2 err\")\n"
            "    }\n"
            "    match read_file(\"a.txt\") {\n"
            "        Ok(t) => print(t)\n"
            "        Err(_) => print(\"r err\")\n"
            "    }\n"
            "    match append_file(\"不存在的目录/a.txt\", \"x\") {\n"
            "        Ok(_) => print(\"bad ok\")\n"
            "        Err(_) => print(\"bad err\")\n"
            "    }\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout,
            "w ok\na ok\na2 ok\n第一行\n第二行\n第三行\n\nbad err\n",
        )


class EnvTest(unittest.TestCase):
    def test_env_get_and_wrapper(self) -> None:
        src = (
            "use stdlib.io\n"
            "\n"
            "fn main() {\n"
            "    match env_get(\"YA_TEST_ENV\") {\n"
            "        Some(v) => print(\"有：{v}\")\n"
            "        None => print(\"无\")\n"
            "    }\n"
            "    match io.env(\"YA_TEST_ENV\") {\n"
            "        Some(v) => print(\"包装：{v}\")\n"
            "        None => print(\"无\")\n"
            "    }\n"
            "    match env_get(\"YA_TEST_ENV_MISSING\") {\n"
            "        Some(_) => print(\"有\")\n"
            "        None => print(\"无\")\n"
            "    }\n"
            "}\n"
        )
        res = run_both_same(self, src, extra_env={"YA_TEST_ENV": "芽"})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "有：芽\n包装：芽\n无\n")


class ExitTest(unittest.TestCase):
    def test_exit_stops_the_program(self) -> None:
        src = (
            "fn inner() {\n"
            "    print(\"inner\")\n"
            "    exit(7)\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print(\"before\")\n"
            "    inner()\n"
            "    print(\"unreachable\")\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 7)
        self.assertEqual(res.stdout, "before\ninner\n")
        self.assertEqual(res.stderr, "")

    def test_exit_code_takes_low_8_bits(self) -> None:
        for code, expected in ((0, 0), (3, 3), (255, 255), (300, 44), (-1, 255)):
            with self.subTest(code=code):
                res = run_both_same(self, f"fn main() {{\n    exit({code})\n}}\n")
                self.assertEqual(res.returncode, expected)

    def test_exit_in_ya_test_is_a_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            case_file = tmp / "exit_test.ya"
            case_file.write_text(
                "fn test_提前退出() {\n    print(\"准备退出\")\n    exit(2)\n}\n",
                encoding="utf-8", newline="\n",
            )
            res = subprocess.run(
                [sys.executable, "-m", "ya", "test", str(tmp)],
                cwd=ROOT, env=_env(), capture_output=True, text=True,
                encoding="utf-8", timeout=180,
            )
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("失败：", res.stderr)
        self.assertIn("exit(2)", res.stderr)
        self.assertIn("测试通过：0 / 1", res.stdout)


if __name__ == "__main__":
    unittest.main()
