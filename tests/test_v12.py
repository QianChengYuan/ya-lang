"""P1 语言表达力回归（docs/REVIEW.md 第 7 节）：

- 下标 xs[i] 与复合赋值 += -= *= /= %=（含越界错误双端一致）；
- for 遍历 String / HashMap / HashSet；
- stdlib.list 高阶集合算法与 xs.sort()/xs.sort_by(cmp)；
- lambda 参数期望类型推断与单条 E0309 诊断（无级联误报）；
- 嵌套模式、分支守卫 if、记录解构 let（语法、语义、穷尽性检查与错误诊断）；
- 显式泛型实参 id<Int>(3) 等写法与误用诊断；
- stdlib.test 的泛型断言与 Float 近似比较；
- 200 行级验收小程序 examples/13_word_freq.ya 双端一致运行；
- 新语法经格式化后保持幂等与可重新解析。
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


def _run_file_both_same(case: unittest.TestCase, path: Path) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as tmp_name:
        py = _interp(path)
        js = _build_and_node(case, path, Path(tmp_name))
        case.assertEqual(py.returncode, js.returncode,
                         f"退出码不同：解释器 {py.returncode} / JS {js.returncode}\n{py.stderr}\n---\n{js.stderr}")
        case.assertEqual(py.stdout, js.stdout, "stdout 两端不一致")
        case.assertEqual(py.stderr, js.stderr, "stderr 两端不一致")
        return py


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


class SubscriptAndCompoundAssignTest(unittest.TestCase):
    def test_read_write_and_compound_ops(self) -> None:
        src = (
            "fn main() {\n"
            "    var xs: List<Int> = [10, 20, 30]\n"
            "    xs[1] = xs[0] + xs[2]\n"
            "    print(xs[1])\n"
            "    xs[0] += 5\n"
            "    xs[1] -= 4\n"
            "    xs[2] *= 2\n"
            "    print(xs)\n"
            "    let matrix: List<List<Int>> = [[1, 2], [3, 4]]\n"
            "    matrix[1][0] += matrix[0][1]\n"
            "    print(\"{matrix[1][0]}/{matrix[0][1]}\")\n"
            "    var word = \"abc\"\n"
            "    word += \"de\"\n"
            "    print(\"{word[1]}-{word[4]}\")\n"
            "    var f = 1.5\n"
            "    f *= 2.0\n"
            "    f -= 0.5\n"
            "    print(f)\n"
            "    var n = 17\n"
            "    n %= 5\n"
            "    print(n)\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, "40\n[15, 36, 60]\n5/2\nb-e\n2.5\n2\n")

    def test_index_out_of_range_and_negative_runtime_error_both_backends(self) -> None:
        cases = (
            "fn main() {\n    let xs = [1, 2]\n    print(xs[2])\n}\n",
            "fn main() {\n    let xs = [1, 2]\n    var i = -1\n    print(xs[i])\n}\n",
            "fn main() {\n    let s = \"小芽\"\n    print(s[5])\n}\n",
        )
        for src in cases:
            with self.subTest(src=src):
                res = run_both_same(self, src)
                self.assertEqual(res.returncode, 1)
                self.assertIn("错误[E07", res.stderr)
                self.assertIn("越界", res.stderr)

    def test_subscript_compile_errors(self) -> None:
        err = compile_error("fn main() {\n    let s = \"abc\"\n    s[0] = \"x\"\n}\n")
        self.assertIn("E0301", err)
        self.assertIn("String", err)
        err = compile_error("fn main() {\n    let xs = [1, 2]\n    print(xs[\"a\"])\n}\n")
        self.assertIn("E0301", err)
        self.assertIn("Int", err)
        err = compile_error("fn main() {\n    let n = 3\n    n += 1\n}\n")
        self.assertIn("E0403", err)
        err = compile_error("fn main() {\n    let xs = [1, 2]\n    xs[0] += \"a\"\n}\n")
        self.assertIn("E0301", err)


class ForIterableTest(unittest.TestCase):
    def test_string_hashmap_hashset_iteration_both_backends(self) -> None:
        src = (
            "fn main() {\n"
            "    var chars = \"\"\n"
            "    for ch in \"小芽a\" {\n"
            "        chars += \"[\" + ch + \"]\"\n"
            "    }\n"
            "    print(chars)\n"
            "    var m: HashMap<String, Int> = HashMap()\n"
            "    m.insert(\"乙\", 2)\n"
            "    m.insert(\"甲\", 1)\n"
            "    m.insert(\"丙\", 3)\n"
            "    m.insert(\"甲\", 9)\n"
            "    var ks = \"\"\n"
            "    var sum = 0\n"
            "    for k in m {\n"
            "        if ks.len() > 0 {\n"
            "            ks += \",\"\n"
            "        }\n"
            "        ks += k\n"
            "        sum += m.get(k).unwrap_or(0)\n"
            "    }\n"
            "    print(\"{ks}={sum}\")\n"
            "    var s: HashSet<Int> = HashSet()\n"
            "    s.insert(3)\n"
            "    s.insert(1)\n"
            "    s.insert(3)\n"
            "    s.insert(2)\n"
            "    var order = \"\"\n"
            "    for x in s {\n"
            "        order += x.to_string()\n"
            "    }\n"
            "    print(order)\n"
            "    print(s.remove(3))\n"
            "    print(s.remove(3))\n"
            "    print(s.contains(3))\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, "[小][芽][a]\n乙,甲,丙=14\n312\ntrue\nfalse\nfalse\n")

    def test_for_unsupported_iterable_compile_error(self) -> None:
        err = compile_error("fn main() {\n    for x in 42 {\n        print(x)\n    }\n}\n")
        self.assertIn("E0301", err)
        err = compile_error("fn main() {\n    let r = 1..3\n    for x in r {\n        print(x)\n    }\n}\n")
        self.assertIn("E03", err)


class HigherOrderAndSortTest(unittest.TestCase):
    def test_list_stdlib_higher_order_and_builtin_sort(self) -> None:
        src = (
            "use stdlib.list\n"
            "use stdlib.text\n"
            "fn main() {\n"
            "    let xs = [5, 1, 4, 2, 3]\n"
            "    let doubled = list.map(xs, fn(x) { x * 2 })\n"
            "    let any_big = list.any(xs, fn(x) { x > 4 })\n"
            "    let all_pos = list.all(xs, fn(x) { x > 0 })\n"
            "    let all_big = list.all(xs, fn(x) { x > 2 })\n"
            "    print(doubled)\n"
            "    print(list.filter(xs, fn(x) { x % 2 == 1 }))\n"
            "    print(list.reduce(xs, 0, fn(acc, x) { acc + x }))\n"
            "    print(\"{any_big}/{all_pos}/{all_big}\")\n"
            "    print(list.find(xs, fn(x) { x % 2 == 0 }).unwrap_or(-1))\n"
            "    print(list.find(xs, fn(x) { x > 99 }).unwrap_or(-1))\n"
            "    print(list.find_index(xs, fn(x) { x == 4 }).unwrap_or(-1))\n"
            "    print(list.count(xs, fn(x) { x >= 3 }))\n"
            "    print(list.reverse(xs))\n"
            "    print(xs)\n"
            "    print(xs.sort())\n"
            "    print(xs)\n"
            "    print(xs.sort_by(fn(a, b) { b - a }))\n"
            "    let names = [\"pear\", \"apple\", \"fig\"]\n"
            "    print(names.sort())\n"
            "    let floats = [2.5, 0.5, 1.5]\n"
            "    print(floats.sort())\n"
            "    let words = [\"bb\", \"a\", \"ccc\", \"dd\"]\n"
            "    let sorted = list.sort_by(words, fn(a, b) { a.len() - b.len() })\n"
            "    print(sorted)\n"
            "    var seen = \"\"\n"
            "    list.for_each([\"x\", \"y\"], fn(s) { seen += s })\n"
            "    print(seen)\n"
            "    let factor = 10\n"
            "    print(list.map([1, 2], fn(x) { x * factor }))\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0)
        expected = (
            "[10, 2, 8, 4, 6]\n"
            "[5, 1, 3]\n"
            "15\n"
            "true/true/false\n"
            "4\n"
            "-1\n"
            "2\n"
            "3\n"
            "[3, 2, 4, 1, 5]\n"
            "[5, 1, 4, 2, 3]\n"
            "[1, 2, 3, 4, 5]\n"
            "[5, 1, 4, 2, 3]\n"
            "[5, 4, 3, 2, 1]\n"
            '["apple", "fig", "pear"]\n'
            "[0.5, 1.5, 2.5]\n"
            '["a", "bb", "dd", "ccc"]\n'
            "xy\n"
            "[10, 20]\n"
        )
        self.assertEqual(res.stdout, expected)

    def test_sort_errors(self) -> None:
        err = compile_error("fn main() {\n    let xs: List<Bool> = [true, false]\n    print(xs.sort())\n}\n")
        self.assertIn("E0301", err)
        err = compile_error("fn main() {\n    let xs = [2, 1]\n    print(xs.sort(fn(a, b) { a - b }))\n}\n")
        self.assertIn("E0302", err)
        err = compile_error("fn main() {\n    let xs = [\"b\", \"a\"]\n    print(xs.sort_by(fn(a, b) { a + b }))\n}\n")
        self.assertIn("E0301", err)
        err = compile_error("fn main() {\n    for ch in true {\n        print(ch)\n    }\n}\n")
        self.assertIn("E0301", err)


class LambdaDiagnosticsTest(unittest.TestCase):
    def test_unannotated_lambda_reports_single_e0309_without_cascade(self) -> None:
        for src in (
            "fn main() {\n    let f = fn(x) { x * 2 }\n    print(f(3))\n}\n",
            "fn apply(f: fn(Int) -> Int, x: Int) -> Int { f(x) }\n"
            "fn main() {\n    let g = fn(a, b) { a + b }\n    print(g(1, 2))\n}\n",
        ):
            with self.subTest(src=src):
                err = compile_error(src)
                self.assertEqual(err.count("错误[E0309]"), 1, err)
                self.assertNotIn("E0302", err)
                self.assertIn("无法推断 lambda 参数", err)
                self.assertIn("提示：", err)
                if "fn(a, b)" in src:
                    self.assertIn("「a」", err)
                    self.assertIn("「b」", err)

    def test_annotation_or_expected_type_resolves_lambda(self) -> None:
        src = (
            "fn apply_twice(f: fn(Int) -> Int, x: Int) -> Int {\n"
            "    f(f(x))\n"
            "}\n"
            "fn main() {\n"
            "    let f: fn(Int) -> Int = fn(x) { x + 1 }\n"
            "    print(f(1))\n"
            "    print(apply_twice(fn(y) { y * 3 }, 2))\n"
            "    print([3, 1, 2].sort_by(fn(a, b) { a - b }))\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, "2\n18\n[1, 2, 3]\n")


PATTERN_SOURCE = '''type Shape =
    | Circle(radius: Float)
    | Rect(width: Float, height: Float)

type Point = { x: Int, y: Int }

fn classify(v: Option<Option<Int>>) -> String {
    match v {
        Some(Some(0)) => "zero"
        Some(Some(n)) if n < 0 => "neg"
        Some(Some(n)) => "pos " + n.to_string()
        Some(None) => "none inside"
        None => "none"
    }
}

fn area_name(s: Shape) -> String {
    match s {
        Circle(r) if r >= 5.0 => "大圆"
        Circle(_) => "圆"
        Rect(w, h) if w == h => "正方形"
        Rect(_, _) => "矩形"
    }
}

fn describe_list(xs: List<Int>) -> String {
    match xs {
        [] => "空"
        [a] if a > 0 => "正一个"
        [a] => "一个:" + a.to_string()
        [a, b] => "两个:" + (a + b).to_string()
        _ => "多个:"
    }
}

fn grade(p: Point) -> String {
    match p {
        Point { x: 0, y: 0 } => "原点"
        Point { x: 0, y } => "y 轴 " + y.to_string()
        Point { x, y: 0 } => "x 轴 " + x.to_string()
        Point { x, y } if x == y => "对角 " + x.to_string()
        Point { x, y } => "普通 " + (x + y).to_string()
    }
}

fn main() {
    print(classify(Some(Some(0))))
    print(classify(Some(Some(-4))))
    print(classify(Some(Some(7))))
    print(classify(Some(None)))
    print(classify(None))
    print(area_name(Circle(5.0)))
    print(area_name(Circle(1.0)))
    print(area_name(Rect(2.0, 2.0)))
    print(area_name(Rect(2.0, 3.0)))
    print(describe_list([]))
    print(describe_list([3]))
    print(describe_list([-2]))
    print(describe_list([1, 2]))
    print(describe_list([1, 2, 3]))
    print(grade(Point(x: 0, y: 0)))
    print(grade(Point(x: 0, y: 4)))
    print(grade(Point(x: 4, y: 0)))
    print(grade(Point(x: 3, y: 3)))
    print(grade(Point(x: 1, y: 2)))
    let p = Point(x: 10, y: 20)
    let Point { x, y } = p
    print("解构 {x}/{y}")
    let Point { x: px, y: _ } = p
    print("别名 {px}")
}
'''

PATTERN_OUTPUT = (
    "zero\nneg\npos 7\nnone inside\nnone\n"
    "大圆\n圆\n正方形\n矩形\n"
    "空\n正一个\n一个:-2\n两个:3\n多个:\n"
    "原点\ny 轴 4\nx 轴 4\n对角 3\n普通 3\n"
    "解构 10/20\n别名 10\n"
)


class PatternGuardDestructureTest(unittest.TestCase):
    def test_nested_patterns_guards_and_let_destructure_both_backends(self) -> None:
        res = run_both_same(self, PATTERN_SOURCE)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, PATTERN_OUTPUT)

    def test_pattern_compile_diagnostics(self) -> None:
        cases = [
            ("type Color =\n    | Red\n    | Green\n"
             "fn f(c: Color) -> Int {\n    match c {\n        Red => 1\n    }\n}\n",
             ["E0501", "还少了", "Green"]),
            ("fn f(o: Option<Option<Int>>) -> Int {\n    match o {\n"
             "        Some(Some(n)) => n\n        None => 0\n    }\n}\n",
             ["E0501", "嵌套模式"]),
            ("fn f(o: Option<Int>) -> Int {\n    match o {\n        Some(Some(n)) => 1\n"
             "        Some(None) => 2\n        None => 3\n    }\n}\n",
             ["E0312"]),
            ("fn f(o: Option<Int>) -> Int {\n    match o {\n        Some(x) => 1\n"
             "        Some(2) => 2\n        None => 3\n    }\n}\n",
             ["E0502", "重复"]),
            ("fn f(o: Option<Int>) -> Int {\n    match o {\n        _ => 1\n        None => 2\n    }\n}\n",
             ["E0502", "必须放在最后"]),
            ("fn f(o: Option<Int>) -> Int {\n    match o {\n        v => 1\n        None => 2\n    }\n}\n",
             ["E0502", "必须放在最后"]),
            ("fn f(o: Option<Int>) -> Int {\n    match o {\n        Some(n) if n => 1\n        _ => 2\n    }\n}\n",
             ["E0301", "if 后面必须是 Bool"]),
            ("fn f(n: Int) -> Int {\n    match n {\n        1.5 => 1\n        _ => 2\n    }\n}\n",
             ["E0312"]),
            ("fn f(xs: List<Int>) -> Int {\n    match xs {\n        [a] => a\n    }\n}\n",
             ["E0501", "列表模式"]),
            ("fn f(n: Int) -> Bool {\n    match n {\n        1 => true\n    }\n}\n",
             ["E0501"]),
            ("type P = { x: Int, y: Int }\nfn f(p: P) -> Int {\n    match p {\n"
             "        P { x: a, y: 0 } => a\n    }\n}\n",
             ["E0501", "记录分支"]),
            ("type P = { x: Int }\nfn f(p: P) -> Int {\n    match p {\n"
             "        P { z } => 1\n    }\n}\n",
             ["E0311", "z"]),
            ("type P = { x: Int }\ntype Q = { x: Int }\nfn f(p: P) -> Int {\n    match p {\n"
             "        Q { x } => x\n    }\n}\n",
             ["E0312", "Q"]),
            ("type P = { x: Int }\nfn f(p: P) -> Int {\n    match p {\n"
             "        P { x: a, x: b } => a\n    }\n}\n",
             ["E0402", "重复"]),
            ("fn f(xs: List<Int>) -> Int {\n    match xs {\n        [a, b, c] => 1\n    }\n}\n",
             ["E0501"]),
            ("fn main() {\n    let Some(v) = Some(3)\n    print(v)\n}\n",
             ["E0201", "枚举构造器"]),
            ("fn main() {\n    let [a, b] = [1, 2]\n    print(a)\n}\n",
             ["E0201", "列表"]),
            ("type P = { x: Int, y: Int }\nfn main() {\n    let p = P(x: 1, y: 2)\n"
             "    let P { x: a, y: 0 } = p\n    print(a)\n}\n",
             ["E0312", "必须一定能匹配"]),
        ]
        for src, needles in cases:
            with self.subTest(needles=needles):
                err = compile_error(src)
                for needle in needles:
                    self.assertIn(needle, err)

    def test_record_destructure_and_guard_duplicate_ok(self) -> None:
        src = (
            "type Box = { name: String, value: Int }\n"
            "fn show(b: Box) -> String {\n"
            "    match b {\n"
            "        Box { value: v } if v > 10 => \"大 \" + b.name\n"
            "        Box { name, value } => name + \":\" + value.to_string()\n"
            "    }\n"
            "}\n"
            "fn main() {\n"
            "    let b = Box(name: \"芽\", value: 3)\n"
            "    let Box { name, value } = b\n"
            "    print(\"{name}->{value}\")\n"
            "    print(show(b))\n"
            "    print(show(Box(name: \"大\", value: 20)))\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, "芽->3\n芽:3\n大 大\n")


class ExplicitGenericArgsTest(unittest.TestCase):
    def test_explicit_type_args_both_backends(self) -> None:
        src = (
            "use stdlib.list\n"
            "fn id<T>(x: T) -> T { x }\n"
            "fn empty_list<T>() -> List<T> { [] }\n"
            "fn main() {\n"
            "    print(id<Int>(3))\n"
            "    print(id<String>(\"芽\"))\n"
            "    let xs = id<List<Int>>([1, 2])\n"
            "    print(xs)\n"
            "    let o: Option<String> = id<Option<String>>(Some(\"好\"))\n"
            "    print(o)\n"
            "    print(empty_list<Int>())\n"
            "    print(list.map<Int, Int>([1, 2, 3], fn(x) { x + 10 }))\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, '3\n芽\n[1, 2]\nSome("好")\n[]\n[11, 12, 13]\n')

    def test_explicit_type_args_diagnostics(self) -> None:
        cases = [
            ("fn foo(x: Int) -> Int { x }\nfn main() {\n    print(foo<Int>(1))\n}\n",
             ["E0302", "不是泛型函数"]),
            ("fn id<T>(x: T) -> T { x }\nfn main() {\n    print(id<Int, Int>(1))\n}\n",
             ["E0309"]),
            ("fn id<T>(x: T) -> T { x }\nfn main() {\n    print(id<Int>(\"芽\"))\n}\n",
             ["E0302"]),
            ("fn id<T>(x: T) -> T { x }\nfn main() {\n    print(id<Nope>(1))\n}\n",
             ["E0304"]),
            ("fn main() {\n    print(\"x\".len<Int>())\n}\n",
             ["E0302"]),
        ]
        for src, needles in cases:
            with self.subTest(needles=needles):
                err = compile_error(src)
                for needle in needles:
                    self.assertIn(needle, err)


class StdlibTestAssertionsTest(unittest.TestCase):
    def test_generic_and_float_assertions_pass(self) -> None:
        src = (
            "use stdlib.test\n"
            "use stdlib.list\n"
            "use stdlib.text\n"
            "fn main() {\n"
            "    test.assert_true(true, \"真\")\n"
            "    test.assert_false(false, \"假\")\n"
            "    test.assert_eq_int(2 + 3, 5, \"整数加法\")\n"
            "    test.assert_eq_string(\"芽\" + \"语言\", \"芽语言\", \"拼接\")\n"
            "    test.assert_eq_bool(true, 1 < 2, \"大小\")\n"
            "    test.assert_eq_float(0.1 + 0.2, 0.1 + 0.2, \"精确相等\")\n"
            "    test.assert_almost_eq(0.1 + 0.2, 0.3, \"小数近似\")\n"
            "    test.assert_within(1.0000005, 1.0, 0.000001, \"误差范围\")\n"
            "    let v = test.assert_some(Some(42), \"取值\")\n"
            "    print(v)\n"
            "    let w = test.assert_ok(text.to_int(\"6\"), \"解析\")\n"
            "    print(w)\n"
            "    test.assert_all([2, 4, 6], fn(x) { x % 2 == 0 }, \"偶数\")\n"
            "    print(\"全部通过\")\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, "42\n6\n全部通过\n")

    def test_failed_assertions_message_same_both_backends(self) -> None:
        cases = (
            ("use stdlib.test\nfn main() {\n    test.assert_almost_eq(1.0, 1.1, \"误差\")\n}\n",
             "误差", "期望 1.1"),
            ("use stdlib.test\nfn main() {\n    test.assert_all([2, 3, 4], fn(x) { x % 2 == 0 }, \"偶数\")\n}\n",
             "偶数", "第 1 个元素"),
            ("use stdlib.test\nfn main() {\n    let o: Option<Int> = None\n    print(test.assert_some(o, \"取值\"))\n}\n",
             "取值", "None"),
            ("use stdlib.test\nfn main() {\n    let x: Result<Int, String> = Err(\"坏了\")\n"
             "    print(test.assert_ok(x, \"结果\"))\n}\n",
             "结果", "Err"),
            ("use stdlib.test\nfn main() {\n    test.assert_within(0.5, 1.0, 0.1, \"范围\")\n}\n",
             "范围", "误差不超过 0.1"),
        )
        for src, first, second in cases:
            with self.subTest(first=first, second=second):
                res = run_both_same(self, src)
                self.assertEqual(res.returncode, 1)
                self.assertIn("错误[E0706]", res.stderr)
                for needle in (first, second):
                    self.assertIn(needle, res.stderr)


class AcceptanceExampleTest(unittest.TestCase):
    def test_word_freq_example_is_real_program_and_matches_both_backends(self) -> None:
        example = ROOT / "examples/13_word_freq.ya"
        lines = example.read_text(encoding="utf-8").splitlines()
        self.assertGreaterEqual(len(lines), 200)
        res = _run_file_both_same(self, example)
        self.assertEqual(res.returncode, 0)
        self.assertIn("词频统计报告", res.stdout)
        self.assertIn("第一名：的（出现 6 次）", res.stdout)
        self.assertIn("自检通过", res.stdout)


class FormatterP1SyntaxTest(unittest.TestCase):
    def test_new_syntax_formats_idempotently_and_reparses(self) -> None:
        from ya.fmt import format_source
        src = (
            "use stdlib.list\n"
            "type Pair = { a: Int, b: String }\n"
            "fn id<T>(x: T) -> T { x }\n"
            "fn main() {\n"
            "    var m: HashMap<String, Int> = HashMap()\n"
            "    var s: HashSet<Int> = HashSet()\n"
            "    var xs: List<Int> = [1, 2, 3]\n"
            "    xs[1] += xs[0] * 2\n"
            "    xs[2] %= 4\n"
            "    let p = Pair(a: id<Int>(3), b: \"芽\")\n"
            "    let Pair { a, b } = p\n"
            "    match Some(Some(a)) {\n"
            "        Some(Some(n)) if n > 2 => print(\"{b}:{n}\")\n"
            "        Some(Some(n)) => print(n)\n"
            "        Some(None) => print(\"内空\")\n"
            "        None => print(\"空\")\n"
            "    }\n"
            "    let ys = list.map<Int, Int>(xs, fn(x) { x + 1 })\n"
            "    print(ys.sort_by(fn(a, b) { b - a }))\n"
            "    for ch in \"小芽\" {\n"
            "        print(ch)\n"
            "    }\n"
            "    for k in m {\n"
            "        print(k)\n"
            "    }\n"
            "}\n"
        )
        once = format_source(src)
        twice = format_source(once)
        self.assertEqual(once, twice, "格式化必须幂等")
        self.assertIn("HashMap<String, Int>", once)
        self.assertIn("id<Int>(3)", once)
        self.assertIn("xs[1] += xs[0] * 2", once)
        self.assertIn("list.map<Int, Int>(", once)
        self.assertIn("let Pair { a, b } = p", once)
        # 格式化后仍可正常编译运行（用解释器执行一次）
        with tempfile.TemporaryDirectory() as tmp_name:
            path = Path(tmp_name) / "fmt_main.ya"
            path.write_text(once, encoding="utf-8", newline="\n")
            res = _interp(path)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout, "芽:3\n[5, 4, 2]\n小\n芽\n")


if __name__ == "__main__":
    unittest.main()