"""P2-3 `ya check --json` 机器可读诊断回归（docs/REVIEW.md 第 5、7 节）：

- 成功时输出 `ok: true` 与空诊断列表，退出码 0；
- 编译失败时每条诊断带 code / message / hint / path / line / column / length / related，退出码 1；
- 命令行级错误（找不到文件、没有项目入口）也以 E0001 / E0003 诊断出现在同一 JSON 里；
- `--json` 模式不向标准错误写任何内容，退出码与文本模式一致；文本模式输出保持不变。
"""

from __future__ import annotations

import json
import os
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


def _check(args: list[str], cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ya", "check", *args],
        cwd=cwd, env=_env(), capture_output=True, text=True, encoding="utf-8", timeout=180,
    )


class CheckJsonTest(unittest.TestCase):
    def test_success_reports_ok_and_no_diagnostics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_name:
            path = Path(tmp_name) / "ok.ya"
            path.write_text("fn main() {\n    let x: Int = 1\n    print(x)\n}\n",
                            encoding="utf-8", newline="\n")
            res = _check([str(path), "--json"])
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stderr, "", "--json 不应向标准错误写内容")
        data = json.loads(res.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["error_count"], 0)
        self.assertEqual(data["diagnostics"], [])
        self.assertIn("version", data)

    def test_compile_errors_are_machine_readable(self) -> None:
        src = (
            "fn main() {\n"
            "    let x: Int = \"一\"\n"
            "    print(y)\n"
            "    let z = 1 & 1.5\n"
            "}\n"
        )
        with tempfile.TemporaryDirectory() as tmp_name:
            path = Path(tmp_name) / "bad.ya"
            path.write_text(src, encoding="utf-8", newline="\n")
            res = _check([str(path), "--json"])
        self.assertEqual(res.returncode, 1)
        self.assertEqual(res.stderr, "")
        data = json.loads(res.stdout)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error_count"], len(data["diagnostics"]))
        self.assertGreaterEqual(data["error_count"], 3)
        codes = [d["code"] for d in data["diagnostics"]]
        self.assertIn("E0301", codes)
        self.assertIn("E0401", codes)
        for diag in data["diagnostics"]:
            for key in ("code", "severity", "message", "hint", "path", "line", "column", "length", "related"):
                self.assertIn(key, diag)
            self.assertEqual(diag["severity"], "error")
            self.assertEqual(diag["path"], "bad.ya")
            self.assertGreaterEqual(diag["line"], 1)
            self.assertGreaterEqual(diag["column"], 1)
            self.assertGreaterEqual(diag["length"], 1)
            self.assertTrue(diag["message"])
        # 位置可用：未声明名字 y 在第 3 行
        y_diag = next(d for d in data["diagnostics"] if d["code"] == "E0401")
        self.assertEqual(y_diag["line"], 3)
        self.assertIn("y", y_diag["message"])
        # 位运算类型错误带左右操作数两处关联位置
        bit_diag = next(d for d in data["diagnostics"] if "&" in d["message"])
        self.assertEqual(len(bit_diag["related"]), 2)
        for rel in bit_diag["related"]:
            self.assertIn("line", rel)
            self.assertIn("label", rel)

    def test_cli_level_errors_are_reported_as_diagnostics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            missing = _check([str(tmp / "nope.ya"), "--json"])
            no_project = _check(["--json"], cwd=tmp)
        self.assertEqual(missing.returncode, 1)
        self.assertEqual(missing.stderr, "")
        data = json.loads(missing.stdout)
        self.assertFalse(data["ok"])
        self.assertEqual(data["diagnostics"][0]["code"], "E0001")

        self.assertEqual(no_project.returncode, 1)
        self.assertEqual(no_project.stderr, "")
        data = json.loads(no_project.stdout)
        self.assertFalse(data["ok"])
        self.assertEqual(data["diagnostics"][0]["code"], "E0003")
        self.assertIn("ya check", data["diagnostics"][0]["hint"])

    def test_exit_codes_match_text_mode_and_text_output_unchanged(self) -> None:
        src = "fn main() {\n    let x: Int = \"一\"\n}\n"
        with tempfile.TemporaryDirectory() as tmp_name:
            path = Path(tmp_name) / "bad.ya"
            path.write_text(src, encoding="utf-8", newline="\n")
            text = _check([str(path)])
            data = _check([str(path), "--json"])
        self.assertEqual(text.returncode, data.returncode)
        self.assertEqual(text.returncode, 1)
        self.assertEqual(text.stdout, "")
        self.assertIn("错误[E0301]", text.stderr)  # 文本模式仍是四段式中文报错
        self.assertEqual(data.stderr, "")
        self.assertFalse(json.loads(data.stdout)["ok"])

    def test_project_mode_json_uses_entry_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_name:
            root = Path(tmp_name)
            (root / "src").mkdir()
            (root / "src" / "main.ya").write_text("fn main() {\n    print(1)\n}\n",
                                                  encoding="utf-8", newline="\n")
            (root / "ya.toml").write_text(
                "[package]\nname = \"demo\"\nversion = \"0.1.0\"\nentry = \"src/main.ya\"\n",
                encoding="utf-8", newline="\n",
            )
            res = _check(["--json"], cwd=root)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        data = json.loads(res.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(data["file"].endswith("main.ya"))


if __name__ == "__main__":
    unittest.main()
