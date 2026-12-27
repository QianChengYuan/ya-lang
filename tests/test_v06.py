"""v0.6 补充测试：在线演练场运行接口与自包含页面构建。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
TOOLS = ROOT / "tools"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(TOOLS))

import build_site  # noqa: E402
import playground_page  # noqa: E402
from ya.playground import check_source, format_code, run_source  # noqa: E402


def _ya_run(file: Path, stdin: str = "") -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, PYTHONPATH=str(SRC), PYTHONIOENCODING="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "ya", "run", str(file)],
        cwd=ROOT, env=env, input=stdin, capture_output=True, text=True, encoding="utf-8",
    )


def _extract_payload(html: str) -> dict:
    match = re.search(
        r'<script id="pg-data" type="application/json">(.*?)</script>',
        html, flags=re.S,
    )
    assert match is not None, "页面缺少内嵌数据脚本"
    raw_json = match.group(1)
    assert "</script>" not in raw_json, "内嵌 JSON 未转义 </script>，会提前闭合脚本标签"
    return json.loads(raw_json)


class PlaygroundRunnerTest(unittest.TestCase):
    def test_basic_and_stdlib_outputs_match_cli(self) -> None:
        sources = [
            'fn main() {\n    print("你好，演练场！")\n}\n',
            'use stdlib.text\nuse stdlib.list\nfn main() {\n'
            '    let xs = text.split("苹果,香蕉,梨", ",")\n'
            '    print(text.join(xs, " / "))\n'
            '    print(list.sum_int([1, 2, 3, 4]))\n}\n',
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cli_file = tmp_dir / "cli_main" / "main.ya"
            cli_file.parent.mkdir(parents=True)
            for src in sources:
                with self.subTest(source=src[:24]):
                    cli_file.write_text(src, encoding="utf-8", newline="\n")
                    expected = _ya_run(cli_file)
                    got = run_source(src, workdir=tmp_dir / "pg")
                    self.assertTrue(got["ok"], got["stderr"])
                    self.assertEqual(got["code"], 0)
                    self.assertEqual(got["stdout"], expected.stdout)
                    self.assertEqual(got["stderr"], expected.stderr)

    def test_stdin_lines_and_eof_match_cli(self) -> None:
        src = (
            "fn main() {\n"
            '    print("金额：" + input())\n'
            '    print(input().to_int() * 2)\n'
            "}\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cli_file = tmp_dir / "main.ya"
            cli_file.write_text(src, encoding="utf-8", newline="\n")
            for stdin in ("100\n15\n", "100\n"):
                with self.subTest(stdin=stdin):
                    expected = _ya_run(cli_file, stdin=stdin)
                    got = run_source(src, stdin=stdin, workdir=tmp_dir / "pg")
                    self.assertEqual(got["code"], expected.returncode)
                    self.assertEqual(got["stdout"], expected.stdout)
                    self.assertEqual(got["stderr"], expected.stderr)
                    if len(stdin.splitlines()) < 2:
                        self.assertEqual(got["stage"], "run")
                        self.assertIn("E0704", got["stderr"])

    def test_compile_error_and_partial_stdout_match_cli(self) -> None:
        sources = [
            'fn main() {\n    let total = "十二元" + 1\n}\n',
            'fn main() {\n    print("先打印这一句")\n    print(10 / 0)\n}\n',
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cli_file = tmp_dir / "main.ya"
            for src in sources:
                with self.subTest(source=src[:24]):
                    cli_file.write_text(src, encoding="utf-8", newline="\n")
                    expected = _ya_run(cli_file)
                    got = run_source(src, workdir=tmp_dir / "pg")
                    self.assertFalse(got["ok"])
                    self.assertEqual(got["code"], 1)
                    self.assertEqual(got["stdout"], expected.stdout)
                    self.assertEqual(got["stderr"], expected.stderr)
                    self.assertIn("main.ya:", got["stderr"])

    def test_interactive_prompt_echo_cancel_and_prefill(self) -> None:
        src = (
            'fn main() {\n'
            '    print("小费计算器")\n'
            '    print("请输入消费金额（元）：")\n'
            '    let amount = input().to_float()\n'
            '    print("请输入百分比：")\n'
            '    let pct = input().to_int()\n'
            '    print("结果 {amount + pct.to_float()}")\n'
            '}\n'
        )
        # 1. 留空时两次都弹窗，prompt 带提示文字，输入回显到输出
        prompts: list[str] = []
        answers = iter(["100", "15"])

        def ask(msg: str) -> str | None:
            prompts.append(msg)
            return next(answers)

        res = run_source(src, workdir=None, ask_input=ask)
        self.assertTrue(res["ok"], res["stderr"])
        self.assertEqual(len(prompts), 2)
        self.assertIn("请输入消费金额（元）", prompts[0])
        self.assertIn("请输入百分比", prompts[1])
        self.assertIn("请输入消费金额（元）：\n100\n", res["stdout"])
        self.assertIn("请输入百分比：\n15\n", res["stdout"])
        self.assertIn("结果 115.0", res["stdout"])

        # 2. 预填一行、用完后再弹窗一次；echo_input=True 时预填行也回显
        prompts.clear()
        res2 = run_source(src, stdin="200\n", echo_input=True,
                          ask_input=lambda m: (prompts.append(m) or "10"))
        self.assertTrue(res2["ok"], res2["stderr"])
        self.assertEqual(len(prompts), 1)
        self.assertIn("请输入消费金额（元）：\n200\n", res2["stdout"])
        self.assertIn("结果 210.0", res2["stdout"])

        # 3. 弹窗点取消 → 返回 None 或跨语言哨兵 CANCEL_TOKEN → E0704
        from ya.playground import CANCEL_TOKEN
        for cancel_ret in (None, CANCEL_TOKEN):
            with self.subTest(cancel_ret=repr(cancel_ret)):
                res3 = run_source(src, ask_input=lambda m, v=cancel_ret: v)
                self.assertFalse(res3["ok"])
                self.assertEqual(res3["stage"], "run")
                self.assertIn("E0704", res3["stderr"])

        # 4. 弹窗里直接按回车（空字符串）不算 EOF，返回空文本后交给后续逻辑处理
        empty_res = run_source(
            'fn main() {\n    let s = input()\n    print("[" + s + "]")\n}\n',
            ask_input=lambda m: "",
        )
        self.assertTrue(empty_res["ok"], empty_res["stderr"])
        self.assertEqual(empty_res["stdout"], "\n[]\n")

    def test_check_source_and_format_code(self) -> None:
        self.assertTrue(check_source('fn main() {\n    print(1 / 0)\n}\n')["ok"])
        bad = check_source('fn main() {\n    let x = "a" + 1\n}\n')
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["stage"], "compile")

        res = format_code("fn main(){let x=1+2}\n")
        self.assertTrue(res["ok"])
        self.assertTrue(res["changed"])
        self.assertFalse(format_code(res["formatted"])["changed"])


class PlaygroundSiteTest(unittest.TestCase):
    def test_site_contains_self_contained_playground(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            out = tmp_dir / "site"
            build_site.build_site(ROOT, out)
            self.assertTrue((out / "playground.html").is_file())

            page = (out / "playground.html").read_text(encoding="utf-8")
            payload = _extract_payload(page)
            self.assertIn("src/ya/playground.py", payload["pyFiles"])
            self.assertIn("src/ya/check.py", payload["pyFiles"])
            self.assertEqual(len(payload["stdlibFiles"]), 11)
            self.assertGreaterEqual(len(payload["examples"]), 6)
            self.assertIn("pyodide@", payload["pyodideScript"])
            self.assertIn("window.prompt", page)
            self.assertIn("ask_input=__ya_ask_input", page)
            # 终端一体化布局：输入队列紧贴右侧输出区，不再在左侧代码下方放独立预填框
            self.assertIn('id="pg-queue-input"', page)
            self.assertIn('id="pg-queue-tags"', page)
            self.assertNotIn('id="pg-stdin"', page)
            self.assertIn("renderDiagnostic", page)
            self.assertIn("pg-err-code", page)
            self.assertIn("pg-toolbar", page)
            self.assertIn("pg-dots", page)
            tip_ex = next(x for x in payload["examples"] if x["id"] == "tip")
            self.assertNotIn("stdin", tip_ex)

            index = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('href="playground.html"', index)
            self.assertIn("立即在线试玩", index)
            self.assertIn('href="playground.html"', (out / "spec.html").read_text(encoding="utf-8"))

            # 把内嵌源码解压到全新独立目录（不引用仓库的 src/stdlib），验证可独立运行。
            ws = tmp_dir / "ws"
            for rel, content in {**payload["pyFiles"], **payload["stdlibFiles"]}.items():
                target = ws / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8", newline="\n")

            payload_file = tmp_dir / "payload.json"
            payload_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            driver_src = (
                "import json as _j0\n"
                f"_d = _j0.loads(open({str(payload_file)!r}, encoding='utf-8').read())\n"
                "__YA_PY_FILES__ = _d['pyFiles']\n"
                "__YA_STDLIB_FILES__ = _d['stdlibFiles']\n"
                + playground_page._BOOTSTRAP_PY.replace("/ya-playground", ws.as_posix())
                + "\nimport json as _j\n"
                + "from ya.playground import run_source as _run\n"
                + "r1 = _run(__EX0__)\n"
                + "r2 = _run('use stdlib.text\\nfn main() {\\n    print(text.at(\"你好世界\", 2))\\n}\\n')\n"
                + "print(_j.dumps([r1, r2], ensure_ascii=False))\n"
            )
            driver_src = driver_src.replace("__EX0__", repr(payload["examples"][0]["code"]))
            script = tmp_dir / "driver.py"
            script.write_text(driver_src, encoding="utf-8", newline="\n")
            env = dict(os.environ)
            env.pop("PYTHONPATH", None)
            proc = subprocess.run(
                [sys.executable, str(script)], cwd=tmp_dir, env=env,
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            r1, r2 = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertTrue(r1["ok"], r1["stderr"])
            self.assertTrue(r2["ok"], r2["stderr"])
            self.assertEqual(r2["stdout"], "世\n")

    def test_local_pyodide_and_mirror_options(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pkg = base / "package"
            (pkg / "nested").mkdir(parents=True)
            (pkg / "pyodide.js").write_text("// fake runtime for packaging test", encoding="utf-8")
            (pkg / "pyodide.asm.wasm").write_bytes(b"\x00asm")
            (pkg / "nested" / "python_stdlib.zip").write_bytes(b"PK\x05\x06")

            out_local = base / "site_local"
            build_site.build_site(ROOT, out_local, local_pyodide_dir=pkg)
            self.assertTrue((out_local / "pyodide" / "pyodide.js").is_file())
            self.assertTrue((out_local / "pyodide" / "pyodide.asm.wasm").is_file())
            self.assertTrue((out_local / "pyodide" / "nested" / "python_stdlib.zip").is_file())
            page = (out_local / "playground.html").read_text(encoding="utf-8")
            payload = _extract_payload(page)
            self.assertEqual(payload["pyodideScript"], "pyodide/pyodide.js")
            self.assertEqual(payload["pyodideIndex"], "pyodide/")
            self.assertIn('get("pyodide_base")', page)

            out_mirror = base / "site_mirror"
            build_site.build_site(ROOT, out_mirror, pyodide_base="https://mirror.example.com/pyodide/314/")
            payload_m = _extract_payload((out_mirror / "playground.html").read_text(encoding="utf-8"))
            self.assertEqual(payload_m["pyodideScript"],
                             "https://mirror.example.com/pyodide/314/pyodide.js")
            self.assertEqual(payload_m["pyodideIndex"],
                             "https://mirror.example.com/pyodide/314/")

            bad_pkg = base / "not_pyodide"
            bad_pkg.mkdir()
            with self.assertRaises(ValueError):
                build_site.build_site(ROOT, base / "bad", local_pyodide_dir=bad_pkg)


if __name__ == "__main__":
    unittest.main()
