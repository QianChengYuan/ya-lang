"""P2-1 数值运算与字面量补齐回归（docs/REVIEW.md 第 7 节）：

- 位运算 & | ^ 与移位 << >>（只用于 Int、结果仍受 64 位范围检查、移位位数必须 0..63）；
- 幂运算 **（右结合、比一元负号更紧、Int 与 Float 各有自己的错误码 E0710 / E0711）；
- 科学计数法字面量 1e16 / 1.5e-3 / 2E+10，以及误写形式的 E0103 诊断；
- 位运算与幂的复合赋值 &= |= ^= <<= >>= **=（变量与列表元素）；
- 嵌套泛型 List<List<Int>>、HashMap<String, List<Int>>、id<List<Int>>([1]) 与 >> 词法拆分的兼容；
- 新运算符经格式化后保持幂等、可重新解析并能正常运行。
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


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _interp(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ya", "run", str(path)],
        cwd=ROOT, env=_env(), capture_output=True, text=True, encoding="utf-8", timeout=180,
    )


def _build_and_node(case: unittest.TestCase, path: Path, tmp: Path) -> subprocess.CompletedProcess[str]:
    if shutil.which("node") is None:
        case.skipTest("没有找到 node，跳过 JS 后端差分测试")
    out = tmp / (path.stem + ".mjs")
    build = subprocess.run(
        [sys.executable, "-m", "ya", "build", str(path), "-o", str(out)],
        cwd=ROOT, env=_env(), capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    case.assertEqual(build.returncode, 0, f"ya build 失败：\n{build.stdout}\n{build.stderr}")
    return subprocess.run(
        ["node", str(out)], cwd=ROOT, capture_output=True, text=True,
        encoding="utf-8", timeout=180,
    )


def run_both_same(case: unittest.TestCase, source: str) -> subprocess.CompletedProcess[str]:
    """同一份源码分别走解释器与 JS 产物，退出码 / stdout / stderr 必须逐字一致，返回解释器结果。"""
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        path = tmp / "main.ya"
        path.write_text(source, encoding="utf-8", newline="\n")
        py = _interp(path)
        js = _build_and_node(case, path, tmp)
        case.assertEqual(py.returncode, js.returncode,
                         f"退出码不同：解释器 {py.returncode} / JS {js.returncode}\n{py.stderr}\n---\n{js.stderr}")
        case.assertEqual(py.stdout, js.stdout, "stdout 两端不一致")
        case.assertEqual(py.stderr, js.stderr, "stderr 两端不一致")
        return py


def compile_error(source: str) -> str:
    """编译一段源码（预期失败），返回 cli 的 stderr 文本。"""
    with tempfile.TemporaryDirectory() as tmp_name:
        path = Path(tmp_name) / "main.ya"
        path.write_text(source, encoding="utf-8", newline="\n")
        res = _interp(path)
        if res.returncode == 0:
            raise AssertionError("预期编译失败，但程序成功运行了：\n" + res.stdout)
        return res.stderr


class BitwiseTest(unittest.TestCase):
    def test_values_precedence_and_negative_shift(self) -> None:
        src = (
            "fn main() {\n"
            "    let a = 12\n"
            "    let b = 10\n"
            "    print(a & b)\n"
            "    print(a | b)\n"
            "    print(a ^ b)\n"
            "    print(a << 2)\n"
            "    print(a >> 2)\n"
            "    print(-8 >> 1)\n"
            "    print((-1) >> 63)\n"
            "    print(1 << 62)\n"
            "    # 优先级：& 紧于 ^ 紧于 |，位运算整体紧于比较，not 低于比较\n"
            "    print(1 + 2 & 3)\n"
            "    print(6 | 3 ^ 1)\n"
            "    print(1 | 2 == 3)\n"
            "    print(1 & 2 == 0)\n"
            "    print(not 1 & 2 == 0)\n"
            "    print(2 * 3 | 1)\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout,
            "8\n14\n6\n48\n3\n-4\n-1\n4611686018427387904\n3\n6\ntrue\ntrue\nfalse\n7\n",
        )

    def test_shift_amount_out_of_range_and_overflow(self) -> None:
        cases = (
            ("fn main() {\n    print(1 << 64)\n}\n", "E0712", "左移的位数必须在 0 到 63 之间"),
            ("fn main() {\n    print(1 >> -1)\n}\n", "E0712", "右移的位数必须在 0 到 63 之间"),
            ("fn main() {\n    print(1 << 63)\n}\n", "E0702", "左移"),
        )
        for src, code, text in cases:
            with self.subTest(src=src):
                res = run_both_same(self, src)
                self.assertEqual(res.returncode, 1)
                self.assertIn(code, res.stderr)
                self.assertIn(text, res.stderr)

    def test_bit_ops_require_int(self) -> None:
        cases = (
            "fn main() {\n    print(1.5 & 2)\n}\n",
            "fn main() {\n    print(\"a\" | \"b\")\n}\n",
            "fn main() {\n    print(true & false)\n}\n",
            "fn main() {\n    print(1.5 << 2)\n}\n",
            "fn main() {\n    print(1 & 1.5)\n}\n",
            "fn main() {\n    print(1 ^ \"x\")\n}\n",
        )
        for src in cases:
            with self.subTest(src=src):
                err = compile_error(src)
                self.assertIn("E0301", err)
                self.assertIn("位运算", err)


class PowerTest(unittest.TestCase):
    def test_int_pow_values(self) -> None:
        src = (
            "fn main() {\n"
            "    print(2 ** 10)\n"
            "    print(3 ** 5)\n"
            "    print(0 ** 0)\n"
            "    print(1 ** 999999)\n"
            "    print((-2) ** 3)\n"
            "    print((-2) ** 62)\n"
            "    print(2 ** 3 ** 2)\n"
            "    print(-2 ** 2)\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout,
            "1024\n243\n1\n1\n-8\n4611686018427387904\n512\n-4\n",
        )

    def test_float_pow_values(self) -> None:
        src = (
            "fn main() {\n"
            "    print(2.0 ** 0.5)\n"
            "    print(2.0 ** -1.0)\n"
            "    print(1.0 ** 1e300)\n"
            "    print(0.0 ** 0.0)\n"
            "    print(-2.0 ** 3.0)\n"
            "    print((-2.0) ** 3.0)\n"
            "    print(1e300 ** 2.0)\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout,
            "1.4142135623730951\n0.5\n1.0\n1.0\n-8.0\n-8.0\ninf\n",
        )

    def test_runtime_errors(self) -> None:
        cases = (
            ("fn main() {\n    print(2 ** -1)\n}\n", "E0710", "指数不能是负数"),
            ("fn main() {\n    print((-2.0) ** 0.5)\n}\n", "E0711", "不是实数"),
            ("fn main() {\n    print(0.0 ** -1.0)\n}\n", "E0701", "0 的负数次幂"),
            ("fn main() {\n    print(2 ** 64)\n}\n", "E0702", "乘方"),
        )
        for src, code, text in cases:
            with self.subTest(src=src):
                res = run_both_same(self, src)
                self.assertEqual(res.returncode, 1)
                self.assertIn(code, res.stderr)
                self.assertIn(text, res.stderr)

    def test_pow_requires_same_numeric_type(self) -> None:
        err = compile_error("fn main() {\n    print(2 ** 1.5)\n}\n")
        self.assertIn("E0301", err)
        self.assertIn("**", err)
        err = compile_error("fn main() {\n    print(\"a\" ** 2)\n}\n")
        self.assertIn("E0301", err)


class ScientificLiteralTest(unittest.TestCase):
    def test_forms(self) -> None:
        src = (
            "fn main() {\n"
            "    print(1e3)\n"
            "    print(1E3)\n"
            "    print(1e+3)\n"
            "    print(1e-3)\n"
            "    print(1.25e2)\n"
            "    print(0e0)\n"
            "    print(1e16)\n"
            "    print(1.5e-3)\n"
            "    print(2E+3)\n"
            "    print(1_000e2)\n"
            "    let big = 6.02e23\n"
            "    print(big)\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout,
            "1000.0\n1000.0\n1000.0\n0.001\n125.0\n0.0\n1e+16\n0.0015\n2000.0\n100000.0\n6.02e+23\n",
        )

    def test_malformed_forms_are_lex_errors(self) -> None:
        for src in (
            "fn main() {\n    print(1e)\n}\n",
            "fn main() {\n    print(2e+)\n}\n",
            "fn main() {\n    print(1x)\n}\n",
            "fn main() {\n    print(1e400)\n}\n",
        ):
            with self.subTest(src=src):
                err = compile_error(src)
                self.assertIn("E0103", err)


class CompoundBitAndPowAssignTest(unittest.TestCase):
    def test_variable_and_list_element(self) -> None:
        src = (
            "fn main() {\n"
            "    var n = 12\n"
            "    n &= 10\n"
            "    print(n)\n"
            "    n |= 1\n"
            "    print(n)\n"
            "    n ^= 3\n"
            "    print(n)\n"
            "    n <<= 2\n"
            "    print(n)\n"
            "    n >>= 1\n"
            "    print(n)\n"
            "    n **= 2\n"
            "    print(n)\n"
            "    var p = 2.0\n"
            "    p **= 3.0\n"
            "    print(p)\n"
            "    var xs: List<Int> = [12, 10]\n"
            "    xs[0] &= 10\n"
            "    xs[1] <<= 3\n"
            "    print(xs)\n"
            "    var fs: List<Float> = [2.0]\n"
            "    fs[0] **= 2.0\n"
            "    print(fs)\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "8\n9\n10\n40\n20\n400\n8.0\n[8, 80]\n[4.0]\n")

    def test_wrong_types_are_compile_errors(self) -> None:
        cases = (
            "fn main() {\n    var f = 1.5\n    f &= 1\n}\n",
            "fn main() {\n    var s = \"a\"\n    s **= 2\n}\n",
            "fn main() {\n    var xs: List<Float> = [1.0]\n    xs[0] <<= 1\n}\n",
        )
        for src in cases:
            with self.subTest(src=src):
                err = compile_error(src)
                self.assertIn("E0301", err)


class NestedGenericCompatTest(unittest.TestCase):
    def test_nested_generics_with_shift_tokens(self) -> None:
        src = (
            "fn id<T>(x: T) -> T { x }\n"
            "\n"
            "fn main() {\n"
            "    let xs: List<List<Int>> = [[1, 2], [3, 4]]\n"
            "    print(xs)\n"
            "    let m: HashMap<String, List<Int>> = HashMap()\n"
            "    print(m.len())\n"
            "    print(id<List<Int>>([1, 2]))\n"
            "    let t: List<List<List<Int>>> = [[[1]]]\n"
            "    print(t[0][0][0])\n"
            "    let spaced: List< List<Int> > = [[9]]\n"
            "    print(spaced[0][0])\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "[[1, 2], [3, 4]]\n0\n[1, 2]\n1\n9\n")


class FormatterP2SyntaxTest(unittest.TestCase):
    def test_new_operators_format_idempotently_and_reparse(self) -> None:
        from ya.fmt import format_source
        src = (
            "fn id<T>(x: T) -> T { x }\n"
            "\n"
            "fn main() {\n"
            "    let xs: List<List<Int>> = [[1], [2]]\n"
            "    let m: HashMap<String, List<Int>> = HashMap()\n"
            "    let t: List<List<List<Int>>> = [[[1]]]\n"
            "    let a = 12 & 10 | 3 ^ 1\n"
            "    let b = 2 ** 3 ** 2\n"
            "    let c = 1 << 2 >> 1\n"
            "    let d = -2 ** 2\n"
            "    let f = 2.0 ** -1.0\n"
            "    let g = 1.5e-3 + 1e16\n"
            "    var n = 12\n"
            "    n &= 10\n"
            "    n |= 1\n"
            "    n ^= 3\n"
            "    n <<= 2\n"
            "    n >>= 1\n"
            "    n **= 2\n"
            "    var p = 2.0\n"
            "    p **= 2.0\n"
            "    print(id<List<Int>>([1]))\n"
            "    print(xs[0][0] & 1)\n"
            "    print(\"{a} {b} {c} {d} {f} {g} {n} {p} {t[0][0][0]} {m.len()}\")\n"
            "}\n"
        )
        once = format_source(src)
        twice = format_source(once)
        self.assertEqual(once, twice, "格式化必须幂等")
        self.assertIn("List<List<Int>>", once)
        self.assertIn("List<List<List<Int>>>", once)
        self.assertIn("id<List<Int>>([1])", once)
        self.assertIn("12 & 10 | 3 ^ 1", once)
        self.assertIn("1 << 2 >> 1", once)
        self.assertIn("2 ** 3 ** 2", once)
        self.assertIn("2.0 ** -1.0", once)
        self.assertIn("n **= 2", once)
        self.assertIn("n >>= 1", once)
        with tempfile.TemporaryDirectory() as tmp_name:
            path = Path(tmp_name) / "fmt_main.ya"
            path.write_text(once, encoding="utf-8", newline="\n")
            res = _interp(path)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout, "[1]\n1\n10 512 2 -4 0.5 1e+16 400 4.0 1 0\n")


if __name__ == "__main__":
    unittest.main()
