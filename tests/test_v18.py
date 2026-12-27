"""P2-6 回归测试：内建类型 impl（docs/REVIEW.md 第 7 节）。

覆盖：
- 标量与泛型内建类型的固有 `impl`（Int / Float / Bool / String / List / Option /
  Result / HashMap / HashSet），以及 `Map` / `Set` 别名；
- `impl Trait for 内建类型` 与泛型约束下的动态分发（两端按运行时类型名分派）；
- 跨模块可见（同一编译单元共享注册表）与跨编译单元隔离（不泄漏）；
- 诊断：覆盖内建方法（E0402）、同名方法（E0402）、按具体类型实参特化（E0301）、
  `Void` / `Never`（E0303）、未知类型（E0304）、接口方法缺失（E0303）、
  接口约束不满足（E0301）、参数类型不符（E0302）；
- REPL 增量登记与失败回滚；语言服务器的成员补全。
"""

from __future__ import annotations

import io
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

from ya.diagnostics import CompileError  # noqa: E402
from ya.eval import evaluate  # noqa: E402
from ya.lsp import YLanguageServer  # noqa: E402
from ya.modules import Session  # noqa: E402
from ya.repl import ReplSession  # noqa: E402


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
    """同一份源码分别走解释器与 JS 产物：退出码 / stdout / stderr 必须逐字一致。"""
    return run_both_same_files(case, {"main.ya": source}, extra_env=extra_env)


def run_both_same_files(case: unittest.TestCase, files: dict[str, str],
                        extra_env: dict[str, str] | None = None,
                        ) -> subprocess.CompletedProcess[str]:
    """多文件版本（跨模块用例）：files 里必须包含 main.ya。"""
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        for name, text in files.items():
            (tmp / name).write_text(text, encoding="utf-8", newline="\n")
        path = tmp / "main.ya"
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
    return compile_error_files({"main.ya": source})


def compile_error_files(files: dict[str, str]) -> str:
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        for name, text in files.items():
            (tmp / name).write_text(text, encoding="utf-8", newline="\n")
        res = _interp(tmp / "main.ya", tmp)
        if res.returncode == 0:
            raise AssertionError("预期编译失败，但程序成功运行了：\n" + res.stdout)
        return res.stderr


class ScalarImplTest(unittest.TestCase):
    def test_inherent_methods_on_scalars(self) -> None:
        src = (
            "impl Int {\n"
            "    fn double(self) -> Int {\n"
            "        return self * 2\n"
            "    }\n"
            "    fn is_even(self) -> Bool {\n"
            "        return self % 2 == 0\n"
            "    }\n"
            "}\n"
            "\n"
            "impl Float {\n"
            "    fn half(self) -> Float {\n"
            "        return self / 2.0\n"
            "    }\n"
            "}\n"
            "\n"
            "impl Bool {\n"
            "    fn yes_no(self) -> String {\n"
            "        if self {\n"
            "            return \"yes\"\n"
            "        }\n"
            "        return \"no\"\n"
            "    }\n"
            "}\n"
            "\n"
            "impl String {\n"
            "    fn shout(self) -> String {\n"
            "        return self + \"!\"\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print(21.double())\n"
            "    print(4.is_even())\n"
            "    print(5.is_even())\n"
            "    print(3.0.half())\n"
            "    print(true.yes_no())\n"
            "    print(false.yes_no())\n"
            "    print(\"芽\".shout())\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "42\ntrue\nfalse\n1.5\nyes\nno\n芽!\n")

    def test_builtin_methods_still_work(self) -> None:
        src = (
            "impl Int {\n"
            "    fn triple(self) -> Int {\n"
            "        return self * 3\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print(2.triple())\n"
            "    print(2.to_string())\n"
            "    print(2.to_float() == 2.0)\n"
            "    print(\"ab\".len())\n"
            "    print([1, 2].len())\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "6\n2\ntrue\n2\n2\n")

    def test_impl_method_can_call_builtin_and_sibling_methods(self) -> None:
        src = (
            "impl Int {\n"
            "    fn double(self) -> Int {\n"
            "        return self * 2\n"
            "    }\n"
            "    fn quadruple(self) -> Int {\n"
            "        return self.double().double()\n"
            "    }\n"
            "    fn label(self) -> String {\n"
            "        return \"n=\" + self.to_string()\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print(3.quadruple())\n"
            "    print(3.label())\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "12\nn=3\n")


class GenericImplTest(unittest.TestCase):
    def test_generic_impls_on_collections(self) -> None:
        src = (
            "impl<T> List<T> {\n"
            "    fn second(self) -> Option<T> {\n"
            "        return self.try_get(1)\n"
            "    }\n"
            "    fn first_or(self, fallback: T) -> T {\n"
            "        return self.try_get(0).unwrap_or(fallback)\n"
            "    }\n"
            "}\n"
            "\n"
            "impl<T> Option<T> {\n"
            "    fn or_default(self, fallback: T) -> T {\n"
            "        return self.unwrap_or(fallback)\n"
            "    }\n"
            "}\n"
            "\n"
            "impl<T, E> Result<T, E> {\n"
            "    fn ok_or_default(self, fallback: T) -> T {\n"
            "        return self.unwrap_or(fallback)\n"
            "    }\n"
            "}\n"
            "\n"
            "impl<K, V> HashMap<K, V> {\n"
            "    fn first_key(self) -> Option<K> {\n"
            "        return self.keys().try_get(0)\n"
            "    }\n"
            "}\n"
            "\n"
            "impl<T> HashSet<T> {\n"
            "    fn size_text(self) -> String {\n"
            "        return \"set({self.len()})\"\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print([1, 2, 3].second())\n"
            "    print([1, 2, 3].first_or(0))\n"
            "    print([\"a\"].first_or(\"空\"))\n"
            "    let none: Option<Int> = None\n"
            "    print(none.or_default(9))\n"
            "    let ok: Result<Int, String> = Ok(5)\n"
            "    let err: Result<Int, String> = Err(\"坏\")\n"
            "    print(ok.ok_or_default(0))\n"
            "    print(err.ok_or_default(0))\n"
            "    var m: HashMap<String, Int> = HashMap()\n"
            "    m.insert(\"x\", 1)\n"
            "    print(m.first_key())\n"
            "    var s: HashSet<Int> = HashSet()\n"
            "    s.insert(7)\n"
            "    print(s.size_text())\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout,
            "Some(2)\n1\na\n9\n5\n0\nSome(\"x\")\nset(1)\n",
        )

    def test_type_params_are_substituted_at_call_site(self) -> None:
        src = (
            "impl<T> List<T> {\n"
            "    fn first_or(self, fallback: T) -> T {\n"
            "        return self.try_get(0).unwrap_or(fallback)\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print([1, 2].first_or(0))\n"
            "    print([\"a\", \"b\"].first_or(\"z\"))\n"
            "    let n: Int = [1, 2].first_or(0)\n"
            "    let s: String = [\"a\"].first_or(\"z\")\n"
            "    print(n)\n"
            "    print(s)\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "1\na\n1\na\n")

    def test_map_and_set_aliases_are_accepted(self) -> None:
        src = (
            "impl<K, V> Map<K, V> {\n"
            "    fn size_text(self) -> String {\n"
            "        return \"map({self.len()})\"\n"
            "    }\n"
            "}\n"
            "\n"
            "impl<T> Set<T> {\n"
            "    fn size_text(self) -> String {\n"
            "        return \"set({self.len()})\"\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    var m: HashMap<String, Int> = HashMap()\n"
            "    m.insert(\"a\", 1)\n"
            "    var s: HashSet<Int> = HashSet()\n"
            "    s.insert(1)\n"
            "    print(m.size_text())\n"
            "    print(s.size_text())\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "map(1)\nset(1)\n")


class TraitForBuiltinTest(unittest.TestCase):
    TRAIT = (
        "trait Show {\n"
        "    fn show(self) -> String\n"
        "}\n"
        "\n"
        "impl Show for Int {\n"
        "    fn show(self) -> String {\n"
        "        return \"Int({self})\"\n"
        "    }\n"
        "}\n"
        "\n"
        "impl Show for String {\n"
        "    fn show(self) -> String {\n"
        "        return \"Str({self})\"\n"
        "    }\n"
        "}\n"
        "\n"
        "impl Show for Bool {\n"
        "    fn show(self) -> String {\n"
        "        if self {\n"
        "            return \"Bool(真)\"\n"
        "        }\n"
        "        return \"Bool(假)\"\n"
        "    }\n"
        "}\n"
        "\n"
        "impl<T> Show for List<T> {\n"
        "    fn show(self) -> String {\n"
        "        return \"List({self.len()})\"\n"
        "    }\n"
        "}\n"
        "\n"
        "impl<T> Show for Option<T> {\n"
        "    fn show(self) -> String {\n"
        "        if self.is_some() {\n"
        "            return \"Option(有)\"\n"
        "        }\n"
        "        return \"Option(无)\"\n"
        "    }\n"
        "}\n"
        "\n"
        "impl<T, E> Show for Result<T, E> {\n"
        "    fn show(self) -> String {\n"
        "        if self.is_ok() {\n"
        "            return \"Result(成功)\"\n"
        "        }\n"
        "        return \"Result(失败)\"\n"
        "    }\n"
        "}\n"
        "\n"
        "impl<K, V> Show for HashMap<K, V> {\n"
        "    fn show(self) -> String {\n"
        "        return \"Map({self.len()})\"\n"
        "    }\n"
        "}\n"
        "\n"
        "impl<T> Show for HashSet<T> {\n"
        "    fn show(self) -> String {\n"
        "        return \"Set({self.len()})\"\n"
        "    }\n"
        "}\n"
        "\n"
        "fn describe<T>(v: T) -> String where T: Show {\n"
        "    return v.show()\n"
        "}\n"
    )

    def test_trait_impl_and_generic_dispatch(self) -> None:
        src = self.TRAIT + (
            "\n"
            "fn main() {\n"
            "    print(describe(7))\n"
            "    print(describe(\"芽\"))\n"
            "    print(describe(true))\n"
            "    print(describe([1, 2, 3]))\n"
            "    let none: Option<Int> = None\n"
            "    print(describe(none))\n"
            "    let ok: Result<Int, String> = Ok(1)\n"
            "    print(describe(ok))\n"
            "    var m: HashMap<String, Int> = HashMap()\n"
            "    m.insert(\"a\", 1)\n"
            "    print(describe(m))\n"
            "    var s: HashSet<Int> = HashSet()\n"
            "    s.insert(2)\n"
            "    print(describe(s))\n"
            "    print(7.show())\n"
            "}\n"
        )
        res = run_both_same(self, src)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout,
            "Int(7)\nStr(芽)\nBool(真)\nList(3)\nOption(无)\nResult(成功)\n"
            "Map(1)\nSet(1)\nInt(7)\n",
        )

    def test_constraint_not_satisfied(self) -> None:
        src = (
            "trait Show {\n"
            "    fn show(self) -> String\n"
            "}\n"
            "\n"
            "impl Show for Int {\n"
            "    fn show(self) -> String {\n"
            "        return \"i\"\n"
            "    }\n"
            "}\n"
            "\n"
            "fn describe<T>(v: T) -> String where T: Show {\n"
            "    return v.show()\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print(describe(1.5))\n"
            "}\n"
        )
        err = compile_error(src)
        self.assertIn("E0301", err)
        self.assertIn("没有实现接口 Show", err)

    def test_trait_impl_missing_method(self) -> None:
        src = (
            "trait Show {\n"
            "    fn show(self) -> String\n"
            "    fn tag(self) -> String\n"
            "}\n"
            "\n"
            "impl Show for Int {\n"
            "    fn show(self) -> String {\n"
            "        return \"i\"\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print(1.show())\n"
            "}\n"
        )
        err = compile_error(src)
        self.assertIn("E0303", err)
        self.assertIn("tag", err)


class DiagnosticTest(unittest.TestCase):
    def test_cannot_override_builtin_method(self) -> None:
        cases = (
            ("impl Int {\n    fn to_string(self) -> String {\n        return \"x\"\n    }\n}\n"
             "fn main() {\n    print(1.to_string())\n}\n", "Int"),
            ("impl<T> List<T> {\n    fn push(self, v: T) {\n    }\n}\n"
             "fn main() {\n    print([1].len())\n}\n", "List"),
            ("impl<T, E> Result<T, E> {\n    fn map_err(self, f: fn(E) -> String) -> Result<T, String> {\n"
             "        return self\n    }\n}\n"
             "fn main() {\n    print(1)\n}\n", "Result"),
        )
        for src, type_name in cases:
            with self.subTest(type_name=type_name):
                err = compile_error(src)
                self.assertIn("E0402", err)
                self.assertIn("不能覆盖", err)
                self.assertIn(type_name, err)

    def test_duplicate_method_across_impl_blocks(self) -> None:
        src = (
            "impl Int {\n"
            "    fn dup(self) -> Int {\n"
            "        return self\n"
            "    }\n"
            "}\n"
            "\n"
            "impl Int {\n"
            "    fn dup(self) -> Int {\n"
            "        return self\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print(1.dup())\n"
            "}\n"
        )
        err = compile_error(src)
        self.assertIn("E0402", err)
        self.assertIn("已经有方法", err)

    def test_specialized_generic_impl_is_rejected(self) -> None:
        cases = (
            "impl List<Int> {\n    fn second(self) -> Option<Int> {\n        return self.try_get(1)\n    }\n}\n"
            "fn main() {\n    print([1].len())\n}\n",
            "impl<T> HashMap<T, T> {\n    fn size_text(self) -> String {\n        return \"x\"\n    }\n}\n"
            "fn main() {\n    print(1)\n}\n",
            "impl<T> Int {\n    fn dup(self) -> Int {\n        return self\n    }\n}\n"
            "fn main() {\n    print(1)\n}\n",
        )
        for src in cases:
            with self.subTest(src=src[:24]):
                err = compile_error(src)
                self.assertIn("E0301", err)
                self.assertIn("impl", err)

    def test_void_never_and_unknown_targets(self) -> None:
        for name, code in (("Void", "E0303"), ("Never", "E0303")):
            with self.subTest(name=name):
                err = compile_error(
                    f"impl {name} {{\n    fn x(self) -> Int {{\n        return 1\n    }}\n}}\n"
                    "fn main() {\n    print(1)\n}\n"
                )
                self.assertIn(code, err)
                self.assertIn("不能写 impl", err)
        err = compile_error(
            "impl Nope {\n    fn x(self) -> Int {\n        return 1\n    }\n}\n"
            "fn main() {\n    print(1)\n}\n"
        )
        self.assertIn("E0304", err)

    def test_argument_type_mismatch(self) -> None:
        src = (
            "impl<T> List<T> {\n"
            "    fn first_or(self, fallback: T) -> T {\n"
            "        return self.try_get(0).unwrap_or(fallback)\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print([1, 2].first_or(\"x\"))\n"
            "}\n"
        )
        err = compile_error(src)
        self.assertIn("E0302", err)
        self.assertIn("first_or", err)

    def test_unknown_method_still_reports_e0308(self) -> None:
        src = (
            "impl Int {\n"
            "    fn double(self) -> Int {\n"
            "        return self * 2\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print(1.nope())\n"
            "}\n"
        )
        err = compile_error(src)
        self.assertIn("E0308", err)
        self.assertIn("nope", err)


class CrossModuleTest(unittest.TestCase):
    HELPER = (
        "pub trait Show {\n"
        "    fn show(self) -> String\n"
        "}\n"
        "\n"
        "impl Show for Int {\n"
        "    fn show(self) -> String {\n"
        "        return \"Int({self})\"\n"
        "    }\n"
        "}\n"
        "\n"
        "impl Int {\n"
        "    fn triple(self) -> Int {\n"
        "        return self * 3\n"
        "    }\n"
        "}\n"
        "\n"
        "impl<T> List<T> {\n"
        "    fn second(self) -> Option<T> {\n"
        "        return self.try_get(1)\n"
        "    }\n"
        "}\n"
    )

    def test_impl_is_visible_across_modules(self) -> None:
        main = (
            "use helper\n"
            "\n"
            "fn main() {\n"
            "    print(3.triple())\n"
            "    print([1, 2, 3].second())\n"
            "    print(4.show())\n"
            "}\n"
        )
        res = run_both_same_files(self, {"helper.ya": self.HELPER, "main.ya": main})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "9\nSome(2)\nInt(4)\n")

    def test_duplicate_method_across_modules_is_rejected(self) -> None:
        main = (
            "use helper\n"
            "\n"
            "impl Int {\n"
            "    fn triple(self) -> Int {\n"
            "        return self * 5\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print(3.triple())\n"
            "}\n"
        )
        err = compile_error_files({"helper.ya": self.HELPER, "main.ya": main})
        self.assertIn("E0402", err)
        self.assertIn("triple", err)


class SessionIsolationTest(unittest.TestCase):
    """内建类型 impl 的注册表按编译单元隔离：两次独立编译互不泄漏。"""

    def _run(self, tmp: Path, name: str, source: str) -> str:
        path = tmp / name
        path.write_text(source, encoding="utf-8", newline="\n")
        module = Session(path).compile()
        buf = io.StringIO()
        evaluate(module.program, out=buf, inp=io.StringIO(""))
        return buf.getvalue()

    def test_impls_do_not_leak_between_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            first = (
                "impl Int {\n"
                "    fn plus_one(self) -> Int {\n"
                "        return self + 1\n"
                "    }\n"
                "}\n"
                "\n"
                "fn main() {\n"
                "    print(1.plus_one())\n"
                "}\n"
            )
            self.assertEqual(self._run(tmp, "first.ya", first), "2\n")

            # 第二次编译没有定义 plus_one：不能看到上一次的 impl。
            second = "fn main() {\n    print(1.plus_one())\n}\n"
            path = tmp / "second.ya"
            path.write_text(second, encoding="utf-8", newline="\n")
            with self.assertRaises(CompileError) as ctx:
                Session(path).compile()
            self.assertIn("E0308", ctx.exception.diagnostics[0].code)

            # 重新定义同名方法不算重复定义。
            third = first.replace("self + 1", "self + 100")
            self.assertEqual(self._run(tmp, "third.ya", third), "101\n")


class ReplTest(unittest.TestCase):
    def test_impl_persists_and_failed_input_rolls_back(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        repl = ReplSession(out=out, inp=io.StringIO(""), err=err)
        repl.execute(
            "impl Int {\n"
            "    fn double(self) -> Int {\n"
            "        return self * 2\n"
            "    }\n"
            "}\n"
        )
        repl.execute("3.double()")
        self.assertIn("6", out.getvalue())

        # 同一条输入里先登记 impl、后面再出错：整条输入回滚，方法不能残留。
        repl.execute(
            "impl Int {\n"
            "    fn rolled(self) -> Int {\n"
            "        return self\n"
            "    }\n"
            "}\n"
            "let bad: Int = \"x\"\n"
        )
        self.assertIn("E030", err.getvalue())
        err.truncate(0)
        err.seek(0)
        repl.execute("1.rolled()")
        self.assertIn("E0308", err.getvalue())


class FormatterTest(unittest.TestCase):
    def test_impl_type_params_format_tight_and_idempotently(self) -> None:
        from ya.fmt import format_source

        src = (
            "impl<T> List<T> {\n"
            "    fn second(self) -> Option<T> {\n"
            "        return self.try_get(1)\n"
            "    }\n"
            "}\n"
            "\n"
            "impl<T, E> Result<T, E> {\n"
            "    fn ok_or_default(self, fallback: T) -> T {\n"
            "        return self.unwrap_or(fallback)\n"
            "    }\n"
            "}\n"
            "\n"
            "impl<K, V> HashMap<K, V> {\n"
            "    fn size_text(self) -> String {\n"
            "        return \"map({self.len()})\"\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() {\n"
            "    print([1, 2].second())\n"
            "}\n"
        )
        once = format_source(src)
        twice = format_source(once)
        self.assertEqual(once, twice, "格式化必须幂等")
        self.assertIn("impl<T> List<T> {", once)
        self.assertIn("impl<T, E> Result<T, E> {", once)
        self.assertIn("impl<K, V> HashMap<K, V> {", once)
        # 格式化后仍能编译运行
        res = run_both_same(self, once)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "Some(2)\n")


class LspTest(unittest.TestCase):
    SRC = (
        "impl Int {\n"
        "    fn double(self) -> Int {\n"
        "        return self * 2\n"
        "    }\n"
        "}\n"
        "\n"
        "fn main() {\n"
        "    let n = 3\n"
        "    print(n.double())\n"
        "}\n"
    )

    @staticmethod
    def _position_of(code: str, needle: str, char_offset: int) -> dict:
        pos = code.index(needle) + char_offset
        before = code[:pos]
        line0 = before.count("\n")
        last_nl = before.rfind("\n")
        col_text = code[last_nl + 1:pos]
        return {"line": line0, "character": len(col_text.encode("utf-16-le")) // 2}

    def test_member_completion_includes_impl_methods(self) -> None:
        server = YLanguageServer(notify=lambda m, p: None)
        server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"processId": os.getpid(), "rootUri": ROOT.as_uri(),
                                  "capabilities": {}}})
        with tempfile.TemporaryDirectory() as tmp_name:
            path = Path(tmp_name) / "main.ya"
            path.write_text(self.SRC, encoding="utf-8", newline="\n")
            uri = path.resolve().as_uri()
            server.handle({"jsonrpc": "2.0", "method": "textDocument/didOpen",
                           "params": {"textDocument": {"uri": uri, "languageId": "ya",
                                                       "version": 1, "text": self.SRC}}})
            resp = server.handle({
                "jsonrpc": "2.0", "id": 2, "method": "textDocument/completion",
                "params": {"textDocument": {"uri": uri},
                           "position": self._position_of(self.SRC, "n.double()", 2)},
            })
        labels = {item["label"] for item in resp["result"]}
        self.assertIn("double", labels)
        self.assertIn("to_string", labels)


if __name__ == "__main__":
    unittest.main()
