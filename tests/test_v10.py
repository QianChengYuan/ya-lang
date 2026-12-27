"""三层能力回归：接口/泛型、函数值/闭包、通用集合、Option/Result 与核心标准库。"""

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

from ya.diagnostics import CompileError  # noqa: E402
from ya.eval import evaluate  # noqa: E402
from ya.js import build_artifact  # noqa: E402
from ya.modules import compile_entry  # noqa: E402


def run_both(case: unittest.TestCase, src: str, expected: str, args: tuple[str, ...] = ()) -> None:
    """解释器与 JS 后端必须输出完全一致。"""
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "main.ya"
        p.write_text(src, encoding="utf-8")
        module = compile_entry(p)
        out = io.StringIO()
        evaluate(module.program, out=out, inp=io.StringIO(), args=list(args))
        case.assertEqual(out.getvalue(), expected)

        if shutil.which("node") is None:
            case.skipTest("未安装 Node，跳过 JS 后端一致性对比")
        js, _ = build_artifact(module)
        mjs = Path(tmp) / "main.mjs"
        mjs.write_text(js, encoding="utf-8")
        got = subprocess.run(
            ["node", str(mjs), *args], capture_output=True, text=True, encoding="utf-8"
        )
        case.assertEqual(got.returncode, 0, got.stderr)
        case.assertEqual(got.stdout, expected)


TRAIT_AND_GENERIC_SOURCE = '''trait Show { fn show(self) -> String }

type Person = { name: String, age: Int }
impl Show for Person {
    fn show(self) -> String { "{self.name}:{self.age}" }
}
impl Person {
    fn greet(self, prefix: String) -> String { prefix + self.name }
}

type Box<T> = { value: T }
impl<T> Box<T> {
    fn get(self) -> T { self.value }
}

fn wrap<T>(v: T) -> Box<T> { Box(value: v) }
fn first<T>(xs: List<T>) -> Option<T> { xs.try_get(0) }
fn describe<T>(v: T) -> String where T: Show { v.show() }
fn show_all<T>(xs: List<T>) -> String where T: Show {
    var out = ""
    for x in xs {
        out = out + x.show() + ";"
    }
    out
}

fn main() {
    let p = Person(name: "小芽", age: 18)
    print(p.show())
    print(p.greet("hi "))
    print(describe(p))
    print(show_all([p, Person(name: "芽", age: 1)]))
    print(wrap(5).get())
    print(wrap("text").get())
    print(first([3, 4]).unwrap_or(0))
}
'''


FUNCTION_VALUE_SOURCE = '''type Shape = | Circle(radius: Float) | Rect(width: Float, height: Float)

fn add(a: Int, b: Int) -> Int { a + b }
fn apply_twice(g: fn(Int) -> Int, x: Int) -> Int { g(g(x)) }
fn make_adder(base: Int) -> fn(Int) -> Int {
    fn(x: Int) -> Int { x + base }
}
fn outer(x: Int) -> Int {
    fn helper(y: Int) -> Int { y * 2 }
    let h = helper
    h(x) + 1
}
fn sum_to(n: Int) -> Int {
    if n <= 0 { 0 } else { n + sum_to(n - 1) }
}

fn main() {
    let f = add
    print(f(2, 3))
    let dbl = fn(x: Int) -> Int { x * 2 }
    print(dbl(21))
    let g = make_adder(10)
    print(g(5))
    print(apply_twice(fn(x: Int) -> Int { x + 1 }, 5))
    print(outer(4))
    print(sum_to(5))
    let mk = Circle
    let sh = mk(2.0)
    match sh {
        Circle(r) => print("radius {r}")
        _ => print("not circle")
    }
}
'''


HASH_COLLECTION_SOURCE = '''fn main() {
    let m: HashMap<String, Int> = HashMap()
    print(m.is_empty())
    print(m.insert("a", 1))
    print(m.insert("a", 2))
    print(m.get("a"))
    print(m.get("z"))
    m.insert("b", 3)
    print(m.keys())
    print(m.values())
    print(m.len())
    print(m.remove("a"))
    print(m.remove("a"))
    m.clear()
    print(m.len())

    let s: HashSet<Int> = HashSet()
    s.insert(1)
    s.insert(1)
    s.insert(2)
    print(s.insert(1))
    print(s.contains(1))
    print(s.len())
    print(s.remove(2))
    print(s.is_empty())
    let empty: HashSet<String> = HashSet()
    print(empty.is_empty())
}
'''


OPTION_RESULT_SOURCE = '''fn side() -> Int {
    print("side-effect")
    99
}

fn main() {
    let none: Option<Int> = None
    print(none.is_none())
    print(none.is_some())
    print(none.unwrap_or(side()))
    print(Some(5).unwrap_or(side()))

    let okv: Result<Int, String> = Ok(5)
    print(okv.unwrap_or(side()))
    print(okv.map_err(fn(e: String) -> String { "[" + e + "]" }))
    print(okv.ok())
    print(okv.err())

    let errv: Result<Int, String> = Err("bad")
    print(errv.unwrap_or(side()))
    print(errv.map_err(fn(e: String) -> String { "[" + e + "]" }))
    print(errv.err())
    print(errv.ok())
    print(none.ok_or(side()))
    print(Some(9).ok_or(side()))
}
'''


STDLIB_SOURCE = '''use stdlib.args
use stdlib.json
use stdlib.regex
use stdlib.time

fn main() {
    print("42".try_to_int().unwrap_or(0))
    print("  -42  ".try_to_int().unwrap_or(0))
    print("x".try_to_int().is_none())
    print("3.5".try_to_float().unwrap_or(0.0))
    print("abc".try_to_float().is_none())
    print("小芽".try_at(1))
    print("小芽".try_at(5))
    print(from_code_point(65).unwrap_or(""))
    print(from_code_point(-1).is_none())

    print(regex.matches("[0-9]+", "abc123").unwrap_or(false))
    print(regex.find_all("[0-9]+", "a12b345").unwrap_or([]))
    print(regex.replace("[0-9]+", "a12b", "X").unwrap_or("E"))
    print(regex.split(",", "a,b,c").unwrap_or([]))
    print(regex.matches("(?i)HELLO", "hello").unwrap_or(false))
    print(regex.matches("[", "x").is_err())
    print(time.now_ms() > 0)

    print(args.len())
    print(args.get(0))
    print(args.has_flag("--verbose"))
    print(args.value("--name"))
    print(args.value("missing"))

    let parsed = json.parse("\\{\\"name\\":\\"小芽\\",\\"n\\":3,\\"tags\\":[\\"a\\",true],\\"nested\\":\\{\\"ok\\":false\\}\\}")
    print(parsed.is_ok())
    let v = parsed.unwrap_or(json.null())
    print(json.as_string(json.get(v, "name").unwrap_or(json.null())).unwrap_or(""))
    print(json.as_int(json.get(v, "n").unwrap_or(json.null())).unwrap_or(0))
    print(json.stringify(v).unwrap_or("ERR"))
    print(json.stringify(json.object([json.entry("k", json.array([json.int(1), json.null()]))])).unwrap_or("ERR"))
    print(json.parse("\\{bad").is_err())
    print(json.stringify(json.float(1.5)).unwrap_or("ERR"))
}
'''


class ThreeLayerRegressionTest(unittest.TestCase):
    def test_traits_impl_and_user_generics(self) -> None:
        run_both(
            self,
            TRAIT_AND_GENERIC_SOURCE,
            "小芽:18\nhi 小芽\n小芽:18\n小芽:18;芽:1;\n5\ntext\n3\n",
        )

    def test_function_values_closures_and_constructor_values(self) -> None:
        run_both(
            self,
            FUNCTION_VALUE_SOURCE,
            "5\n42\n15\n7\n9\n15\nradius 2.0\n",
        )

    def test_hashmap_and_hashset_match_js(self) -> None:
        run_both(
            self,
            HASH_COLLECTION_SOURCE,
            "true\nNone\nSome(1)\nSome(2)\nNone\n[\"a\", \"b\"]\n[2, 3]\n2\n"
            "Some(2)\nNone\n0\nfalse\ntrue\n2\ntrue\nfalse\ntrue\n",
        )

    def test_option_and_result_methods_match_js(self) -> None:
        run_both(
            self,
            OPTION_RESULT_SOURCE,
            "true\nfalse\nside-effect\n99\n5\n5\nOk(5)\nSome(5)\nNone\n"
            "side-effect\n99\nErr(\"[bad]\")\nSome(\"bad\")\nNone\n"
            "side-effect\nErr(99)\nOk(9)\n",
        )

    def test_stdlib_json_regex_time_args_match_js(self) -> None:
        run_both(
            self,
            STDLIB_SOURCE,
            "42\n-42\ntrue\n3.5\ntrue\nSome(\"芽\")\nNone\nA\ntrue\n"
            "true\n[\"12\", \"345\"]\naXb\n[\"a\", \"b\", \"c\"]\ntrue\ntrue\ntrue\n"
            "4\nSome(\"--verbose\")\ntrue\nSome(\"ya\")\nNone\n"
            "true\n小芽\n3\n"
            '{"name":"小芽","n":3,"tags":["a",true],"nested":{"ok":false}}\n'
            '{"k":[1,null]}\n'
            "true\n1.5\n",
            args=("--verbose", "--name", "ya", "extra"),
        )

    def test_missing_trait_impl_is_rejected(self) -> None:
        src = (
            "trait Show { fn show(self) -> String }\n"
            "fn describe<T>(v: T) -> String where T: Show { v.show() }\n"
            "fn main() { print(describe(1)) }\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "missing_impl.ya"
            p.write_text(src, encoding="utf-8")
            with self.assertRaises(CompileError):
                compile_entry(p)

    def test_unhashable_map_key_is_rejected(self) -> None:
        src = "fn main() {\n    let m: HashMap<List<Int>, Int> = HashMap()\n}\n"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "badkey.ya"
            p.write_text(src, encoding="utf-8")
            with self.assertRaises(CompileError):
                compile_entry(p)

    def test_non_function_value_call_is_rejected(self) -> None:
        src = "fn main() {\n    let x = 1\n    x(2)\n}\n"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "notfn.ya"
            p.write_text(src, encoding="utf-8")
            with self.assertRaises(CompileError):
                compile_entry(p)


if __name__ == "__main__":
    unittest.main()
