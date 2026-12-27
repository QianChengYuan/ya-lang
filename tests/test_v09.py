"""新用户高频语言特性回归：字面量 match、break/continue、not 优先级、? 提前返回。"""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from ya.diagnostics import CompileError, RuntimeFault, render  # noqa: E402
from ya.eval import evaluate  # noqa: E402
from ya.js import build_artifact  # noqa: E402
from ya.modules import compile_entry  # noqa: E402


POSITIVE_SOURCE = '''use stdlib.text

fn sum_two(a: String, b: String) -> Result<Int, String> {
    let x = text.to_int(a)?
    let y = text.to_int(b)?
    Ok(x + y)
}

fn opt_step(flag: Bool, bad_second: Bool) -> Option<Int> {
    let rendered = Some(7)?.to_string()
    let first = Some(10)?
    let second = if flag { Some(first + 1) } else { None }?
    let third = if bad_second { None } else { Some(second) }?
    Some(third * 2)
}

fn literal_cases() -> String {
    let a = match "菜单" { "菜" => "一" "菜单" => "主" "_" => "下划线" _ => "其他" }
    let b = match -2 { -2 => "负二" _ => "其他" }
    let c = match 3.14 { 3.14 => "圆周" _ => "小数" }
    let d = match true { true => "真" false => "假" }
    let e = match false { false => "假" true => "真" }
    return "{a}/{b}/{c}/{d}/{e}"
}

fn loops() -> Int {
    var sum = 0
    for i in 1..=8 {
        if i == 2 { continue }
        if i == 7 { break }
        sum = sum + i
    }
    while sum < 40 {
        let signal = match sum { 19 => "add" 22 => "cont" _ => "stop" }
        match signal {
            "add" => { sum = sum + 3 }
            "cont" => { sum = sum + 1 continue }
            _ => { break }
        }
    }
    return sum
}

fn main() {
    print(sum_two("3", "4"))
    print(sum_two("bad", "4"))
    print(opt_step(true, false))
    print(opt_step(false, false))
    print(opt_step(true, true))
    print(literal_cases())
    print(loops())
    print(not 1 < 2)
    print(not 3 < 2)
}
'''


class FeatureRegressionTest(unittest.TestCase):
    def test_positive_outputs_match_between_eval_and_js(self) -> None:
        # 避免条件表达式与 ? 混写引入歧义，主体单独测试双后端。
        src = POSITIVE_SOURCE
        expected = (
            "Ok(7)\n"
            'Err("「bad」不是整数，出现了字符「b」")\n'
            "Some(22)\nNone\nNone\n"
            "主/负二/圆周/真/假\n"
            "23\nfalse\ntrue\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "main.ya"
            p.write_text(src, encoding="utf-8")
            module = compile_entry(p)
            out = io.StringIO()
            evaluate(module.program, out=out, inp=io.StringIO())
            self.assertEqual(out.getvalue(), expected)

            if shutil.which("node") is None:
                self.skipTest("未安装 Node，跳过 JS 后端一致性对比")
            js, _ = build_artifact(module)
            mjs = Path(tmp) / "main.mjs"
            mjs.write_text(js, encoding="utf-8")
            got = subprocess.run([ "node", str(mjs)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(got.returncode, 0, got.stderr)
            self.assertEqual(got.stdout, expected)

    def test_negative_cases(self) -> None:
        cases = [
            ("fn main() { break }", "E0207"),
            ("fn main() { continue }", "E0207"),
            ('fn f(s: String) -> Int { match s { "a" => 1 } }', "E0501"),
            ('fn f(b: Bool) -> Int { match b { true => 1 } }', "E0501"),
            ('fn f(s: String) -> Int { match s { "a" => 1 "a" => 2 _ => 3 } }', "E0502"),
            ('fn f(s: String) -> Int { match s { 1 => 1 _ => 3 } }', "E0312"),
            ("fn f(g: fn(Int) -> Int) -> Int { match g { _ => 1 } }", "E0503"),
            ('fn f() { let x = Ok(1)? }', "E0301"),
            ('fn f(x: Result<Int, String>) -> Result<Int, Int> { Ok(x?) }', "E0301"),
            ('fn f(x: Option<Int>) -> Result<Int, String> { Ok(x?) }', "E0301"),
            ("fn main() { print(not 1) }", "E0301"),
            ("fn main() { let break = 1 }", "E0204"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, (src, want) in enumerate(cases):
                with self.subTest(want=want, case=idx):
                    p = Path(tmp) / f"case_{idx}.ya"
                    p.write_text(src + "\n", encoding="utf-8")
                    with self.assertRaises(CompileError) as ctx:
                        compile_entry(p)
                    codes = {d.code for d in ctx.exception.diagnostics}
                    self.assertIn(want, codes, ctx.exception.diagnostics)

    def test_lsp_keyword_list_updated(self) -> None:
        from ya.lsp import KEYWORDS
        self.assertIn("break", KEYWORDS)
        self.assertIn("continue", KEYWORDS)


class CollectionUpdateTest(unittest.TestCase):
    def test_record_with_and_list_methods(self) -> None:
        src = '''type Person = { name: String, age: Int, city: String }

fn bump_age(p: Person) -> Person {
    return p with { age: p.age + 1 }
}

fn main() {
    let p1 = Person(name: "小芽", age: 3, city: "杭州")
    let p2 = bump_age(p1) with { city: "上海", name: "小芽同学" }
    print("{p1.name}/{p1.age}/{p1.city}")
    print("{p2.name}/{p2.age}/{p2.city}")
    let xs = [10, 20, 30]
    let removed = xs.remove_at(1)
    xs.set(0, 99)
    xs.push(30)
    print("{removed}/{xs}/{xs.contains(20)}/{xs.contains(99)}")
    print(xs.contains(30))
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "col.ya"
            p.write_text(src, encoding="utf-8")
            module = compile_entry(p)
            out = io.StringIO()
            evaluate(module.program, out=out, inp=io.StringIO())
            expected = "小芽/3/杭州\n小芽同学/4/上海\n20/[99, 30, 30]/false/true\ntrue\n"
            self.assertEqual(out.getvalue(), expected)
            js, _ = build_artifact(module)
            mjs = Path(tmp) / "col.mjs"
            mjs.write_text(js, encoding="utf-8")
            got = subprocess.run(["node", str(mjs)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(got.returncode, 0, got.stderr)
            self.assertEqual(got.stdout, expected)

            # StrIntMap 重命名后类型可显式标注且旧映射不变
            p2 = Path(tmp) / "maptype.ya"
            p2.write_text(
                "use stdlib.map\nfn main() {\n"
                "    let m0: map.StrIntMap = map.new()\n"
                "    let m1 = map.insert(m0, \"芽\", 7)\n"
                "    print(map.len(m0))\n    print(map.len(m1))\n}\n",
                encoding="utf-8",
            )
            m2 = compile_entry(p2)
            out2 = io.StringIO()
            evaluate(m2.program, out=out2, inp=io.StringIO())
            self.assertEqual(out2.getvalue(), "0\n1\n")

    def test_list_runtime_bounds_match_js(self) -> None:
        src = "fn main() {\n    let xs = [1]\n    xs.set(2, 9)\n}\n"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "oob.ya"
            p.write_text(src, encoding="utf-8")
            module = compile_entry(p)
            try:
                evaluate(module.program, out=io.StringIO(), inp=io.StringIO())
            except RuntimeFault as exc:
                py_err = "".join(render(d, d.path or p.name, d.source or src) + "\n"
                                 for d in exc.diagnostics)
            else:
                self.fail("预期越界错误")
            js, _ = build_artifact(module)
            mjs = Path(tmp) / "oob.mjs"
            mjs.write_text(js, encoding="utf-8")
            got = subprocess.run(["node", str(mjs)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(got.returncode, 1)
            self.assertEqual(got.stderr, py_err)
            self.assertIn("E0705", got.stderr)

    def test_record_update_negative_types(self) -> None:
        header = "type P = { name: String, age: Int }\n"
        cases = [
            (header + "fn f(p: P) -> P { p with { city: \"杭\" } }", "E0311"),
            (header + "fn f(p: P) -> P { p with { age: 1, age: 2 } }", "E0402"),
            (header + "fn f(p: P) -> P { p with { age: \"三\" } }", "E0301"),
            ("fn f(n: Int) -> Int { n with { age: 1 } }", "E0301"),
            ("fn f(xs: List<Int>) { xs.set(0, \"错\") }", "E0301"),
            ("fn f(xs: List<Int>) { xs.remove_at() }", "E0302"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for i, (src, code) in enumerate(cases):
                p = Path(tmp) / f"n{i}.ya"
                p.write_text(src, encoding="utf-8")
                with self.assertRaises(CompileError) as ctx:
                    compile_entry(p)
                self.assertIn(code, {d.code for d in ctx.exception.diagnostics})


if __name__ == "__main__":
    unittest.main()
