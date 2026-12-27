"""P0 双后端一致性回归（docs/REVIEW.md 第 1 节）：

- 解释器调用深度上限与 JS 后端统一为 E0708 中文四段式报错（不再是 Python RecursionError）；
- stdlib.json 嵌套深度上限返回中文 Err（不再崩溃）；
- Float 转文本两端逐字一致（含 -0.0 / inf / 极端指数 / 随机双精度）；
- stdlib.regex 公共子集与中文错误两端一致；
- 随机生成表达式程序的双后端自动差分比对。
"""

from __future__ import annotations

import io
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from ya.eval import format_float  # noqa: E402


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


class CallDepthTest(unittest.TestCase):
    DOWN_TEMPLATE = (
        "fn down(n: Int) -> Int {\n"
        "    if n == 0 { 0 } else { down(n - 1) + 1 }\n"
        "}\n"
        "fn main() {\n"
        "    print(down(%d))\n"
        "}\n"
    )

    def test_within_limit_succeeds_in_both_backends(self) -> None:
        py = run_both_same(self, self.DOWN_TEMPLATE % 998)
        self.assertEqual(py.returncode, 0)
        self.assertEqual(py.stdout, "998\n")

    def test_over_limit_is_e0708_in_both_backends(self) -> None:
        for n in (999, 1500):
            with self.subTest(depth=n):
                py = run_both_same(self, self.DOWN_TEMPLATE % n)
                self.assertEqual(py.returncode, 1)
                self.assertIn("错误[E0708]", py.stderr)
                self.assertIn("超过 1000 层", py.stderr)
                self.assertIn("提示：", py.stderr)
                self.assertNotIn("RecursionError", py.stderr)
                self.assertNotIn("Traceback", py.stderr)

    def test_lambda_recursion_also_reports_e0708(self) -> None:
        src = (
            "fn main() {\n"
            "    fn loop(n: Int) -> Int { if n == 0 { 0 } else { loop(n - 1) + 1 } }\n"
            "    print(loop(1200))\n"
            "}\n"
        )
        py = run_both_same(self, src)
        self.assertEqual(py.returncode, 1)
        self.assertIn("错误[E0708]", py.stderr)


JSON_DEPTH_SOURCE = r'''use stdlib.json

fn nested_arr(n: Int) -> String {
    var s = ""
    var i = 0
    while i < n {
        s = s + "["
        i = i + 1
    }
    s = s + "1"
    i = 0
    while i < n {
        s = s + "]"
        i = i + 1
    }
    s
}

fn nested_obj(n: Int) -> String {
    var s = ""
    var i = 0
    while i < n {
        s = s + "\{\"a\":"
        i = i + 1
    }
    s = s + "1"
    i = 0
    while i < n {
        s = s + "\}"
        i = i + 1
    }
    s
}

fn show(label: String, r: Result<json.Json, String>) {
    match r {
        Ok(v) => {
            match json.stringify(v) {
                Ok(s) => print("{label} Ok len {s.len()}")
                Err(e) => print("{label} stringify Err {e}")
            }
        }
        Err(e) => print("{label} Err {e}")
    }
}

fn main() {
    show("arr-127", json.parse(nested_arr(127)))
    show("arr-128", json.parse(nested_arr(128)))
    show("arr-129", json.parse(nested_arr(129)))
    show("arr-2000", json.parse(nested_arr(2000)))
    show("obj-128", json.parse(nested_obj(128)))
    show("obj-129", json.parse(nested_obj(129)))
    var v128: json.Json = json.null()
    var i = 0
    while i < 128 {
        v128 = json.array([v128])
        i = i + 1
    }
    match json.stringify(v128) {
        Ok(s) => print("stringify-128 Ok len {s.len()}")
        Err(e) => print("stringify-128 Err {e}")
    }
    var v129: json.Json = json.null()
    var j = 0
    while j < 129 {
        v129 = json.array([v129])
        j = j + 1
    }
    match json.stringify(v129) {
        Ok(s) => print("stringify-129 Ok len {s.len()}")
        Err(e) => print("stringify-129 Err {e}")
    }
}
'''

TOO_DEEP = "JSON 嵌套层数太深（最多支持 128 层）"


class JsonDepthTest(unittest.TestCase):
    def test_json_nesting_limit_returns_err_in_both_backends(self) -> None:
        py = run_both_same(self, JSON_DEPTH_SOURCE)
        self.assertEqual(py.returncode, 0, py.stderr)
        lines = py.stdout.splitlines()
        self.assertEqual(lines, [
            "arr-127 Ok len 255",
            "arr-128 Ok len 257",
            f"arr-129 Err {TOO_DEEP}",
            f"arr-2000 Err {TOO_DEEP}",
            "obj-128 Ok len 769",
            f"obj-129 Err {TOO_DEEP}",
            "stringify-128 Ok len 260",
            f"stringify-129 Err {TOO_DEEP}",
        ])
        self.assertNotIn("RecursionError", py.stderr)


class FloatFormatTest(unittest.TestCase):
    def test_format_float_matches_python_repr_rule(self) -> None:
        cases = [
            (1.0, "1.0"), (0.0, "0.0"), (-0.0, "-0.0"), (0.0001, "0.0001"),
            (0.00001, "1e-05"), (1e15, "1000000000000000.0"), (1e16, "1e+16"), (1e17, "1e+17"),
            (0.1 + 0.2, "0.30000000000000004"), (1234567890123456.0, "1234567890123456.0"),
            (9999999999999998.0, "9999999999999998.0"), (5e-324, "5e-324"),
            (2.2250738585072014e-308, "2.2250738585072014e-308"),
            (1.7976931348623157e308, "1.7976931348623157e+308"),
            (float("inf"), "inf"), (float("-inf"), "-inf"), (float("nan"), "nan"),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(format_float(value), expected)
        rng = random.Random(20261227)
        checked = 0
        while checked < 2000:
            v = struct.unpack(">d", rng.getrandbits(64).to_bytes(8, "big"))[0]
            if not math.isfinite(v):
                continue
            self.assertEqual(format_float(v), repr(v))
            checked += 1

    def test_float_text_matches_both_backends(self) -> None:
        source = (
            "use stdlib.json\n"
            "fn main() {\n"
            "    print(1.0)\n"
            "    print(10000000000000000.0)\n"
            "    print(0.00000015)\n"
            "    print(0.0001)\n"
            "    print(0.00001)\n"
            "    print(0.1 + 0.2)\n"
            "    print(1.0 / 3.0)\n"
            "    print(1234567890123456.0)\n"
            "    print(9999999999999998.0)\n"
            "    print(0.0 * -1.0)\n"
            '    print("1e999".to_float())\n'
            '    print("-1e999".to_float())\n'
            '    print("5e-324".to_float())\n'
            '    print("2.2250738585072014e-308".to_float())\n'
            '    print("1.7976931348623157e308".to_float())\n'
            "    print((10000000000000000.0).to_string())\n"
            '    print("1_000".try_to_float())\n'
            "    print([1.0, 10000000000000000.0, 0.00000015])\n"
            "    match json.stringify(json.float(10000000000000000.0)) {\n"
            '        Ok(s) => print("json {s}")\n'
            '        Err(e) => print("json Err {e}")\n'
            "    }\n"
            '    match json.stringify(json.float("1e999".to_float())) {\n'
            '        Ok(s) => print("json-inf {s}")\n'
            '        Err(e) => print("json-inf Err {e}")\n'
            "    }\n"
            "}\n"
        )
        py = run_both_same(self, source)
        self.assertEqual(py.returncode, 0, py.stderr)
        self.assertEqual(py.stdout.splitlines(), [
            "1.0", "1e+16", "1.5e-07", "0.0001", "1e-05",
            "0.30000000000000004", "0.3333333333333333",
            "1234567890123456.0", "9999999999999998.0", "-0.0",
            "inf", "-inf", "5e-324", "2.2250738585072014e-308", "1.7976931348623157e+308",
            "1e+16", "None",
            "[1.0, 1e+16, 1.5e-07]",
            "json 1e+16",
            "json-inf Err JSON 不支持无穷大或 NaN",
        ])

    def test_non_finite_to_int_is_e0709_in_both_backends(self) -> None:
        py = run_both_same(self, 'fn main() {\n    print("1e999".to_float().to_int())\n}\n')
        self.assertEqual(py.returncode, 1)
        self.assertIn("错误[E0709]", py.stderr)
        self.assertNotIn("Traceback", py.stderr)

    def test_random_doubles_match_both_backends(self) -> None:
        rng = random.Random(20261227)
        vals: list[float] = [
            0.0, -0.0, 1.0, -1.0, 0.5, 1e-4, 1e-5, 1e15, 1e16, 1e17,
            123.456, float(2 ** 53), 1 / 3, 0.1, 0.2, 0.3, 5e-324,
        ]
        while len(vals) < 200:
            v = struct.unpack(">d", rng.getrandbits(64).to_bytes(8, "big"))[0]
            if math.isfinite(v):
                vals.append(v)
        lines = ["fn main() {"]
        for v in vals:
            lines.append('    print("%s".to_float())' % repr(v))
        lines.append("}")
        py = run_both_same(self, "\n".join(lines) + "\n")
        self.assertEqual(py.returncode, 0, py.stderr)
        self.assertEqual(py.stdout.splitlines(), [format_float(v) for v in vals])


REGEX_SOURCE = r'''use stdlib.regex

fn show(label: String, r: Result<Bool, String>) {
    match r {
        Ok(v) => print("{label}: Ok {v}")
        Err(e) => print("{label}: Err {e}")
    }
}

fn main() {
    show("py-named", regex.matches("(?P<x>a)", "a"))
    show("js-named", regex.matches("(?<x>a)", "a"))
    show("named-backref-py", regex.matches("(?P<w>ab)-(?P=w)", "ab-ab"))
    show("named-backref-js", regex.matches("(?<w>ab)-\\k<w>", "ab-ab"))
    show("dollar-newline", regex.matches("a$", "a\n"))
    show("caret", regex.matches("^ab", "ab"))
    show("flag-i", regex.matches("(?i)abc", "ABC"))
    show("flag-im", regex.matches("(?im)^ab$", "x\nAB"))
    show("word-ascii", regex.matches("^\\w+$", "你好abc"))
    show("word-ascii2", regex.matches("^\\w+$", "abc_1"))
    show("digit", regex.matches("^\\d+$", "123"))
    show("unicode-range", regex.matches("^[一-龥]+$", "你好"))
    show("lazy", regex.matches("a+?", "aaa"))
    show("lookahead", regex.matches("a(?=b)", "ab"))
    show("neg-lookahead", regex.matches("a(?!b)", "ac"))
    show("group", regex.matches("(ab)+", "abab"))
    show("escaped-dollar", regex.matches("a\\$", "a$"))
    show("bad-flag-group", regex.matches("(?i:abc)", "ABC"))
    show("bad-lookbehind", regex.matches("(?<=a)b", "ab"))
    show("bad-possessive", regex.matches("a++", "aaa"))
    show("bad-possessive2", regex.matches("a\{2,\}+", "aaa"))
    show("bad-prop", regex.matches("\\p\{L\}+", "abc"))
    show("bad-A", regex.matches("\\Aabc", "abc"))
    show("bad-atomic", regex.matches("(?>a)", "a"))
    show("bad-comment", regex.matches("(?#x)a", "a"))
    show("bad-syntax", regex.matches("(", "a"))
    show("bad-class", regex.matches("[a", "a"))
    show("bad-flag-x", regex.matches("(?x)a", "a"))
    show("bad-flag-late", regex.matches("a(?i)b", "ab"))
    show("bad-backref", regex.matches("(?P=missing)", "x"))
    match regex.find_all("(?<x>\\d+)", "a12b345") {
        Ok(xs) => print("find_all {xs}")
        Err(e) => print("find_all Err {e}")
    }
    match regex.replace("(?P<n>\\d+)", "a12b345", "[$1]") {
        Ok(s) => print("replace {s}")
        Err(e) => print("replace Err {e}")
    }
    match regex.split("\\s+", "a  b\tc") {
        Ok(xs) => print("split {xs}")
        Err(e) => print("split Err {e}")
    }
}
'''

REGEX_INVALID_MSG = "正则表达式无效：写法有误，请检查括号、方括号与转义是否配对"


class RegexSubsetTest(unittest.TestCase):
    def test_regex_common_subset_and_chinese_errors_match_both_backends(self) -> None:
        py = run_both_same(self, REGEX_SOURCE)
        self.assertEqual(py.returncode, 0, py.stderr)
        lines = py.stdout.splitlines()
        expected = [
            "py-named: Ok true",
            "js-named: Ok true",
            "named-backref-py: Ok true",
            "named-backref-js: Ok true",
            "dollar-newline: Ok false",
            "caret: Ok true",
            "flag-i: Ok true",
            "flag-im: Ok true",
            "word-ascii: Ok false",
            "word-ascii2: Ok true",
            "digit: Ok true",
            "unicode-range: Ok true",
            "lazy: Ok true",
            "lookahead: Ok true",
            "neg-lookahead: Ok true",
            "group: Ok true",
            "escaped-dollar: Ok true",
            "bad-flag-group: Err 不支持内联标志分组 (?i:...)：请把 (?i) 写在整条正则的最前面",
            "bad-lookbehind: Err 暂不支持后行断言 (?<=...) / (?<!...)",
            "bad-possessive: Err 不支持占有量词（如 a++、a?+、a{2,}+）：请改用普通量词",
            "bad-possessive2: Err 不支持占有量词（如 a++、a?+、a{2,}+）：请改用普通量词",
            "bad-prop: Err 不支持的正则写法：\\p{...} / \\P{...}（Unicode 属性），请改用字符范围",
            "bad-A: Err 不支持的正则写法：\\A / \\Z 锚点，请改用 ^ 和 $",
            "bad-atomic: Err 不支持的正则写法：原子分组 (?>...)",
            "bad-comment: Err 不支持的正则写法：注释分组 (?#...)",
            f"bad-syntax: Err {REGEX_INVALID_MSG}",
            f"bad-class: Err {REGEX_INVALID_MSG}",
            "bad-flag-x: Err 不支持的标志「x」：只支持 i、m、s（忽略大小写、多行、点号匹配换行）",
            "bad-flag-late: Err 不支持内联标志分组：请把 (?i) 等标志写在整条正则的最前面",
            f"bad-backref: Err {REGEX_INVALID_MSG}",
            'find_all ["12", "345"]',
            "replace a[$1]b[$1]",
            'split ["a", "b", "c"]',
        ]
        self.assertEqual(lines, expected)
        from ya import regex_compat

        known = {
            getattr(regex_compat, name)
            for name in dir(regex_compat)
            if name.startswith("MSG_") or name == "REGEX_INVALID"
        }
        for line in lines:
            if ": Err " in line:
                msg = line.split(": Err ", 1)[1]
                if msg.startswith("不支持的标志「"):
                    continue
                self.assertIn(msg, known, f"Err 文案应来自统一的中文错误常量：{msg}")


def _rand_int_expr(rng: random.Random, depth: int) -> str:
    if depth <= 0 or rng.random() < 0.3:
        return str(rng.randint(-20, 20))
    op = rng.choice(["+", "-", "*", "/", "%", "if"])
    left = _rand_int_expr(rng, depth - 1)
    if op == "if":
        right = _rand_int_expr(rng, depth - 1)
        a = _rand_int_expr(rng, depth - 1)
        b = _rand_int_expr(rng, depth - 1)
        cmp = rng.choice([">", "<", ">=", "<=", "==", "!="])
        return f"(if {left} {cmp} {right} {{ {a} }} else {{ {b} }})"
    if op in ("/", "%"):
        # 除数恒为正且非 0，避免运行时除零；同时保证不触发 64 位溢出（深度有限）
        rhs = _rand_int_expr(rng, depth - 1)
        return f"(({left}) {op} (({rhs}) * ({rhs}) + 1))"
    right = _rand_int_expr(rng, depth - 1)
    return f"(({left}) {op} ({right}))"


def _rand_float_expr(rng: random.Random, depth: int) -> str:
    if depth <= 0 or rng.random() < 0.35:
        return rng.choice(["0.5", "1.25", "3.0", "0.1", "2.5", "7.0", "0.001", "12.5", "100.0"])
    op = rng.choice(["+", "-", "*", "/", "if"])
    left = _rand_float_expr(rng, depth - 1)
    if op == "if":
        right = _rand_float_expr(rng, depth - 1)
        a = _rand_float_expr(rng, depth - 1)
        b = _rand_float_expr(rng, depth - 1)
        cmp = rng.choice([">", "<", ">=", "<=", "==", "!="])
        return f"(if {left} {cmp} {right} {{ {a} }} else {{ {b} }})"
    if op == "/":
        rhs = _rand_float_expr(rng, depth - 1)
        return f"(({left}) / (({rhs}) * ({rhs}) + 1.0))"
    right = _rand_float_expr(rng, depth - 1)
    return f"(({left}) {op} ({right}))"


class RandomExpressionDifferentialTest(unittest.TestCase):
    def test_randomized_int_float_string_programs_match_both_backends(self) -> None:
        rng = random.Random(20261227)
        for round_no in range(3):
            lines = ["fn main() {"]
            for _ in range(60):
                lines.append(f"    print({_rand_int_expr(rng, 3)})")
            for _ in range(60):
                lines.append(f"    print({_rand_float_expr(rng, 3)})")
            for k in range(15):
                a = rng.choice(["芽", "ab", "", "你好", "x1"])
                b = rng.choice(["叶", "cd", " ", "世界"])
                lines.append(f'    let s{k} = "{a}" + "{b}"')
                lines.append(f'    print(s{k} + ":" + s{k}.len().to_string())')
            lines.append("}")
            with self.subTest(round=round_no):
                py = run_both_same(self, "\n".join(lines) + "\n")
                self.assertEqual(py.returncode, 0, py.stderr)
                self.assertTrue(py.stdout.strip())


if __name__ == "__main__":
    unittest.main()