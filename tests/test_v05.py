"""v0.5 补充测试：JavaScript 后端、HTML 发布物、ya new / ya build 与项目依赖。"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
NODE = shutil.which("node")


def _run(cmd: list[str], cwd: Path = ROOT, stdin: str = "",
         env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["PYTHONIOENCODING"] = "utf-8"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8",
        input=stdin,
    )


def _cli(*args: str, cwd: Path = ROOT, stdin: str = "",
         env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return _run([sys.executable, "-m", "ya", *args], cwd=cwd, stdin=stdin, env_extra=env_extra)


def _node(script: Path, cwd: Path = ROOT, stdin: str = "") -> subprocess.CompletedProcess[str]:
    if NODE is None:
        raise unittest.SkipTest("没有找到 node，跳过 JavaScript 后端运行测试")
    return _run([NODE, str(script)], cwd=cwd, stdin=stdin)


def _write_project(root: Path, name: str, version: str = "0.1.0", entry: str = "src/main.ya") -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "ya.toml").write_text(
        f'[package]\nname = "{name}"\ndisplay = "{name}"\nversion = "{version}"\nentry = "{entry}"\n',
        encoding="utf-8", newline="\n",
    )


class JsBackendTest(unittest.TestCase):
    def _build_and_run(self, source_file: Path, out_dir: Path, stdin: str = "") -> subprocess.CompletedProcess[str]:
        out = out_dir / f"{source_file.stem}.mjs"
        build = _cli("build", str(source_file), "-o", str(out))
        self.assertEqual(build.returncode, 0, build.stderr)
        self.assertTrue(out.is_file())
        self.assertTrue(out.with_suffix(".html").is_file())
        return _node(out, stdin=stdin)

    def test_examples_and_golden_outputs_match_evaluator(self) -> None:
        cases: list[tuple[str, str]] = [
            ("examples/01_hello.ya", ""),
            ("examples/02_factorial.ya", ""),
            ("examples/03_sum.ya", ""),
            ("examples/04_even_odd.ya", ""),
            ("examples/05_shapes.ya", ""),
            ("examples/06_safe_divide.ya", ""),
            ("examples/07_list_fruit.ya", ""),
            ("examples/08_guess_number.ya", "10\n60\n42\n"),
            ("examples/09_option_name.ya", ""),
            ("examples/10_mixed_names.ya", ""),
            ("examples/11_wordbook.ya", "3\napple\n苹果\n1\n苹果\n5\n0\n"),
            ("examples/12_tip_calc.ya", "100\n15\n"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            for rel, stdin in cases:
                with self.subTest(case=rel):
                    file = ROOT / rel
                    expected = _cli("run", rel, stdin=stdin)
                    got = self._build_and_run(file, out_dir, stdin=stdin)
                    self.assertEqual(got.returncode, expected.returncode, got.stderr)
                    self.assertEqual(got.stdout, expected.stdout)
                    self.assertEqual(got.stderr, expected.stderr)

    def test_input_reads_line_by_line_without_waiting_for_eof(self) -> None:
        if NODE is None:
            raise unittest.SkipTest("没有找到 node，跳过 JavaScript 后端运行测试")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            file = tmp_dir / "stream.ya"
            file.write_text(
                'fn main() {\n    let a = input()\n    print("收到 {a}")\n'
                '    let b = input()\n    print("收到 {b}")\n}\n',
                encoding="utf-8", newline="\n",
            )
            out = tmp_dir / "stream.mjs"
            build = _cli("build", str(file), "-o", str(out))
            self.assertEqual(build.returncode, 0, build.stderr)

            proc = subprocess.Popen(
                [NODE, str(out)], cwd=ROOT,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8",
            )
            lines: queue.Queue[str] = queue.Queue()

            def _reader() -> None:
                assert proc.stdout is not None
                for line in proc.stdout:
                    lines.put(line)

            threading.Thread(target=_reader, daemon=True).start()
            try:
                assert proc.stdin is not None
                # 不关闭 stdin，模拟逐行输入：收到下一行之前必须先处理完上一行。
                proc.stdin.write("第一行\r\n")
                proc.stdin.flush()
                self.assertEqual(lines.get(timeout=15).rstrip("\r\n"), "收到 第一行")
                proc.stdin.write("second\n")
                proc.stdin.flush()
                self.assertEqual(lines.get(timeout=15).rstrip("\r\n"), "收到 second")
                proc.stdin.close()
                self.assertEqual(proc.wait(timeout=15), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.stderr is not None:
                    proc.stderr.close()

    def test_all_golden_cases_match_snapshots_on_js(self) -> None:
        expected_dir = ROOT / "tests" / "expected"
        cases = sorted((ROOT / "tests" / "golden").glob("*.ya"))
        self.assertGreaterEqual(len(cases), 20)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            for case in cases:
                with self.subTest(case=case.stem):
                    out_mjs = out_dir / f"{case.stem}.mjs"
                    build = _cli("build", str(case), "-o", str(out_mjs), cwd=ROOT)
                    out_file = expected_dir / f"{case.stem}.out"
                    err_file = expected_dir / f"{case.stem}.err"
                    exp_out = out_file.read_text(encoding="utf-8") if out_file.exists() else ""
                    exp_err = err_file.read_text(encoding="utf-8") if err_file.exists() else ""
                    if build.returncode != 0:
                        # 编译期反例：ya build 的四段式报错必须与 .err 快照逐字一致。
                        self.assertTrue(err_file.exists(), f"{case.stem} 编译失败但缺少 .err：{build.stderr}")
                        self.assertEqual(build.returncode, 1)
                        self.assertEqual(build.stderr, exp_err)
                        continue
                    got = _node(out_mjs, cwd=ROOT)
                    self.assertEqual(got.returncode, 1 if exp_err else 0, got.stderr)
                    self.assertEqual(got.stdout, exp_out)
                    self.assertEqual(got.stderr, exp_err)

    def test_ya_test_files_pass_on_js_backend(self) -> None:
        cases = sorted((ROOT / "tests" / "ya").rglob("*_test.ya"))
        self.assertGreaterEqual(len(cases), 1)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            for case in cases:
                with self.subTest(case=case.name):
                    rel = case.relative_to(ROOT).as_posix()
                    expected = _cli("run", rel, cwd=ROOT)
                    self.assertEqual(expected.returncode, 0, expected.stderr)
                    out_mjs = out_dir / f"{case.stem}.mjs"
                    build = _cli("build", rel, "-o", str(out_mjs), cwd=ROOT)
                    self.assertEqual(build.returncode, 0, build.stderr)
                    got = _node(out_mjs, cwd=ROOT)
                    self.assertEqual(got.returncode, 0, got.stderr)
                    self.assertEqual(got.stdout, expected.stdout)
                    self.assertEqual(got.stderr, expected.stderr)

    def test_runtime_errors_match_evaluator(self) -> None:
        programs = {
            "div_zero": "fn main() {\n    let a = 10\n    let b = 0\n    print(a / b)\n}\n",
            "div_zero_float": "fn main() {\n    print(1.0 / 0.0)\n}\n",
            "overflow": "fn main() {\n    let n = 9223372036854775807\n    print(n + 1)\n}\n",
            "to_int_bad": 'fn main() {\n    print("abc".to_int())\n}\n',
            "split_empty": 'fn main() {\n    print("a".split(""))\n}\n',
            "input_eof": "fn main() {\n    print(input())\n}\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            for name, source in programs.items():
                with self.subTest(case=name):
                    file = tmp_dir / f"{name}.ya"
                    file.write_text(source, encoding="utf-8", newline="\n")
                    expected = _cli("run", str(file))
                    got = self._build_and_run(file, tmp_dir)
                    self.assertEqual(got.returncode, 1)
                    self.assertEqual(got.returncode, expected.returncode)
                    self.assertEqual(got.stdout, expected.stdout)
                    self.assertEqual(got.stderr, expected.stderr)
        for rel in ("tests/golden/018_index_out_of_range.ya",
                    "tests/golden/023_string_index_out_of_range.ya",
                    "tests/golden/024_assert_failed.ya"):
            with self.subTest(case=rel):
                file = ROOT / rel
                expected = _cli("run", rel)
                with tempfile.TemporaryDirectory() as tmp:
                    got = self._build_and_run(file, Path(tmp))
                self.assertEqual(got.returncode, expected.returncode)
                self.assertEqual(got.stdout, expected.stdout)
                self.assertEqual(got.stderr, expected.stderr)

    def test_language_features_in_js(self) -> None:
        source = """\
type Shape = | Circle(radius: Float) | Rect(width: Float, height: Float)
type Person = { name: String, age: Int }

fn area(s: Shape) -> Float {
    match s {
        Circle(r) => 3.14 * r * r
        Rect(w, h) => w * h
    }
}

fn describe(p: Person) -> Option<String> {
    if p.age >= 18 {
        Some("{p.name} 已成年")
    } else {
        None
    }
}

fn fact(n: Int) -> Int {
    if n <= 1 { 1 } else { n * fact(n - 1) }
}

fn main() {
    print(area(Circle(2.0)))
    print(area(Rect(3.0, 4.0)))
    let p = Person(name: "小芽", age: 18)
    match describe(p) {
        Some(text) => print(text)
        None => print("未成年")
    }
    print("{fact(10)}")
    let xs = [3, 1, 2]
    xs.push(4)
    print(xs)
    print(xs.len())
    for x in xs {
        if x % 2 == 0 {
            print("偶数 {x}")
        }
    }
    var i = 0
    var total = 0
    while i < 10 {
        i = i + 1
        total = total + i
    }
    print(total / 3)
    print(-7 / 2)
    print(-7 % 3)
    print("a,b,c".split(","))
    print("你好".at(1))
    print("你好呀".slice(0, 2))
    print("abc".find("b"))
    print("  hi  ".trim())
    print(1 == 1 and not (2 > 3))
    print(Some(1) == Some(1))
    print(p == Person(name: "小芽", age: 18))
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            file = tmp_dir / "features.ya"
            file.write_text(source, encoding="utf-8", newline="\n")
            expected = _cli("run", str(file))
            self.assertEqual(expected.returncode, 0, expected.stderr)
            got = self._build_and_run(file, tmp_dir)
            self.assertEqual(got.returncode, 0, got.stderr)
            self.assertEqual(got.stdout, expected.stdout)
            self.assertEqual(got.stderr, "")
            self.assertIn("3628800", got.stdout)
            self.assertIn("Some(1)", got.stdout)

    def test_html_artifact_is_browser_ready(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            file = tmp_dir / "page.ya"
            file.write_text(
                'fn main() {\n    print("</script> 你好")\n}\n',
                encoding="utf-8", newline="\n",
            )
            build = _cli("build", str(file), "-o", str(tmp_dir / "page.mjs"))
            self.assertEqual(build.returncode, 0, build.stderr)
            html = (tmp_dir / "page.html").read_text(encoding="utf-8")
            self.assertIn('<pre id="ya-output"></pre>', html)
            self.assertIn('<script type="module">', html)
            self.assertIn("__YaFault", html)
            self.assertIn("__recentPrints", html)
            self.assertNotIn("<script src=", html)
            self.assertEqual(html.count("</script>"), 1)
            self.assertIn("page", html)
            self.assertIn("<title>page · 芽语言交互页</title>", html)
            self.assertIn("不是按钮/表单界面", html)

    def test_build_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            no_main = tmp_dir / "no_main.ya"
            no_main.write_text("fn helper() -> Int { 1 }\n", encoding="utf-8", newline="\n")
            result = _cli("build", str(no_main), "-o", str(tmp_dir / "x.mjs"))
            self.assertEqual(result.returncode, 1)
            self.assertIn("错误[E0401]", result.stderr)
            self.assertIn("找不到入口函数 main", result.stderr)
            self.assertFalse((tmp_dir / "x.mjs").exists())

            bad_main = tmp_dir / "bad_main.ya"
            bad_main.write_text("fn main(x: Int) { print(x) }\n", encoding="utf-8", newline="\n")
            result = _cli("build", str(bad_main), "-o", str(tmp_dir / "x.mjs"))
            self.assertEqual(result.returncode, 1)
            self.assertIn("错误[E0302]", result.stderr)
            self.assertIn("main 不能有参数", result.stderr)

            result = _cli("build", "tests/golden/013_non_exhaustive_match.ya",
                          "-o", str(tmp_dir / "x.mjs"))
            self.assertEqual(result.returncode, 1)
            self.assertIn("错误[E0501]", result.stderr)
            self.assertIn("提示：", result.stderr)


class ProjectTest(unittest.TestCase):
    def test_new_project_skeleton_and_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            result = _cli("new", "my-app", cwd=tmp_dir)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("已创建项目：my-app/", result.stdout)
            project = tmp_dir / "my-app"
            for rel in ("ya.toml", "src/main.ya", "tests/ya/main_test.ya"):
                self.assertTrue((project / rel).is_file(), rel)
            toml = (project / "ya.toml").read_text(encoding="utf-8")
            self.assertIn('name = "my-app"', toml)
            self.assertIn("[dependencies]", toml)

            run = _cli("run", cwd=project)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "你好，芽语言！\n")

            check = _cli("check", cwd=project)
            self.assertEqual(check.returncode, 0, check.stderr)
            self.assertEqual(check.stdout, "检查通过：main.ya\n")

            test = _cli("test", cwd=project)
            self.assertEqual(test.returncode, 0, test.stderr)
            self.assertIn("测试通过：1 / 1", test.stdout)

            build = _cli("build", cwd=project)
            self.assertEqual(build.returncode, 0, build.stderr)
            mjs = project / "dist" / "my-app.mjs"
            html = project / "dist" / "my-app.html"
            self.assertTrue(mjs.is_file())
            self.assertTrue(html.is_file())
            self.assertIn("dist/my-app.mjs", build.stdout.replace("\\", "/"))
            self.assertIn("my-app", html.read_text(encoding="utf-8"))

            node = _node(mjs, cwd=project)
            self.assertEqual(node.returncode, 0, node.stderr)
            self.assertEqual(node.stdout, "你好，芽语言！\n")

            build_file = _cli("build", "src/main.ya", "-o", "out/main.mjs", cwd=project)
            self.assertEqual(build_file.returncode, 0, build_file.stderr)
            self.assertTrue((project / "out" / "main.mjs").is_file())
            self.assertTrue((project / "out" / "main.html").is_file())

    def test_new_rejects_bad_name_and_existing_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            bad = _cli("new", "你好", cwd=tmp_dir)
            self.assertEqual(bad.returncode, 1)
            self.assertIn("错误[E0005]", bad.stderr)
            self.assertIn("提示：", bad.stderr)

            first = _cli("new", "demo", cwd=tmp_dir)
            self.assertEqual(first.returncode, 0, first.stderr)
            second = _cli("new", "demo", cwd=tmp_dir)
            self.assertEqual(second.returncode, 1)
            self.assertIn("错误[E0005]", second.stderr)
            self.assertIn("已经存在", second.stderr)

    def test_commands_without_file_need_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            for command in ("run", "check", "build"):
                with self.subTest(command=command):
                    result = _cli(command, cwd=tmp_dir)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("错误[E0003]", result.stderr)
                    self.assertIn("ya new", result.stderr)

    def test_invalid_toml_and_missing_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            broken = tmp_dir / "broken"
            broken.mkdir()
            (broken / "ya.toml").write_text("[package\nname = 'x'\n", encoding="utf-8")
            result = _cli("run", cwd=broken)
            self.assertEqual(result.returncode, 1)
            self.assertIn("错误[E0003]", result.stderr)
            self.assertIn("TOML", result.stderr)

            no_pkg = tmp_dir / "no_pkg"
            no_pkg.mkdir()
            (no_pkg / "ya.toml").write_text("[dependencies]\n", encoding="utf-8")
            result = _cli("run", cwd=no_pkg)
            self.assertEqual(result.returncode, 1)
            self.assertIn("错误[E0003]", result.stderr)
            self.assertIn("[package]", result.stderr)

            missing_entry = tmp_dir / "missing_entry"
            _write_project(missing_entry, "missing")
            result = _cli("run", cwd=missing_entry)
            self.assertEqual(result.returncode, 1)
            self.assertIn("错误[E0001]", result.stderr)
            self.assertIn("找不到项目入口文件", result.stderr)

    def test_path_dependency_module_resolution_and_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            tools = tmp_dir / "tools"
            _write_project(tools, "tools", version="0.2.0")
            (tools / "src").mkdir()
            (tools / "src" / "tools.ya").write_text(
                'pub fn greet(name: String) -> String {\n    "你好，{name}！"\n}\n',
                encoding="utf-8", newline="\n",
            )
            (tools / "src" / "extra.ya").write_text(
                "pub fn double(n: Int) -> Int { n * 2 }\n",
                encoding="utf-8", newline="\n",
            )

            app = tmp_dir / "app"
            _write_project(app, "app", version="0.1.0")
            (app / "ya.toml").write_text(
                '[package]\nname = "app"\ndisplay = "应用"\nversion = "0.1.0"\nentry = "src/main.ya"\n\n'
                '[dependencies]\ntools = { path = "../tools", version = "0.2.0" }\n',
                encoding="utf-8", newline="\n",
            )
            (app / "src").mkdir()
            (app / "src" / "main.ya").write_text(
                "use tools\nuse tools.extra\n\nfn main() {\n"
                '    print(tools.greet("小芽"))\n'
                "    print(extra.double(21))\n}\n",
                encoding="utf-8", newline="\n",
            )
            run = _cli("run", cwd=app)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "你好，小芽！\n42\n")

            # 从子目录也能找到上级的项目配置
            run_sub = _cli("run", cwd=app / "src")
            self.assertEqual(run_sub.returncode, 0, run_sub.stderr)
            self.assertEqual(run_sub.stdout, run.stdout)

            build = _cli("build", cwd=app)
            self.assertEqual(build.returncode, 0, build.stderr)
            mjs = app / "dist" / "app.mjs"
            self.assertTrue(mjs.is_file())
            node = _node(mjs, cwd=app)
            self.assertEqual(node.returncode, 0, node.stderr)
            self.assertEqual(node.stdout, run.stdout)
            self.assertIn("应用", (app / "dist" / "app.html").read_text(encoding="utf-8"))

    def test_nursery_dependency_and_version_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            nursery = tmp_dir / "nursery"
            pkg = nursery / "greet" / "1.0.0"
            _write_project(pkg, "greet", version="1.0.0")
            (pkg / "src").mkdir()
            (pkg / "src" / "greet.ya").write_text(
                'pub fn hello() -> String { "来自芽圃" }\n',
                encoding="utf-8", newline="\n",
            )
            app = tmp_dir / "app"
            app.mkdir()
            (app / "src").mkdir()
            (app / "src" / "main.ya").write_text(
                "use greet\n\nfn main() {\n    print(greet.hello())\n}\n",
                encoding="utf-8", newline="\n",
            )
            (app / "ya.toml").write_text(
                '[package]\nname = "app"\nversion = "0.1.0"\nentry = "src/main.ya"\n\n'
                '[dependencies]\ngreet = "1.0.0"\n',
                encoding="utf-8", newline="\n",
            )
            env = {"YA_NURSERY": str(nursery)}
            run = _cli("run", cwd=app, env_extra=env)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "来自芽圃\n")

            (app / "ya.toml").write_text(
                '[package]\nname = "app"\nversion = "0.1.0"\nentry = "src/main.ya"\n\n'
                '[dependencies]\ngreet = "2.0.0"\n',
                encoding="utf-8", newline="\n",
            )
            missing = _cli("run", cwd=app, env_extra=env)
            self.assertEqual(missing.returncode, 1)
            self.assertIn("错误[E0004]", missing.stderr)
            self.assertIn("找不到依赖「greet」的版本 2.0.0", missing.stderr)

            # 路径依赖版本不一致
            tools = tmp_dir / "tools"
            _write_project(tools, "tools", version="0.2.0")
            (tools / "src").mkdir()
            (tools / "src" / "main.ya").write_text("fn main() {}\n", encoding="utf-8")
            (app / "src" / "main.ya").write_text("fn main() {}\n", encoding="utf-8")
            (app / "ya.toml").write_text(
                '[package]\nname = "app"\nversion = "0.1.0"\nentry = "src/main.ya"\n\n'
                '[dependencies]\ntools = { path = "../tools", version = "9.9.9" }\n',
                encoding="utf-8", newline="\n",
            )
            mismatch = _cli("run", cwd=app)
            self.assertEqual(mismatch.returncode, 1)
            self.assertIn("错误[E0004]", mismatch.stderr)
            self.assertIn("声明的版本是 9.9.9", mismatch.stderr)

            # 依赖名与包名不一致
            (app / "ya.toml").write_text(
                '[package]\nname = "app"\nversion = "0.1.0"\nentry = "src/main.ya"\n\n'
                '[dependencies]\nother = { path = "../tools" }\n',
                encoding="utf-8", newline="\n",
            )
            wrong_name = _cli("run", cwd=app)
            self.assertEqual(wrong_name.returncode, 1)
            self.assertIn("错误[E0004]", wrong_name.stderr)
            self.assertIn("依赖名是「other」", wrong_name.stderr)


if __name__ == "__main__":
    unittest.main()
