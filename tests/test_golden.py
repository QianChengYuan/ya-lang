"""黄金用例测试：逐个运行 tests/golden 下的样例，并与 tests/expected 逐字比对。

运行方式（在仓库根目录）：
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
GOLDEN = ROOT / "tests" / "golden"
EXPECTED = ROOT / "tests" / "expected"


def _run_file(path: Path, stdin: str = "") -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "ya", "run", str(path.relative_to(ROOT))],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=ROOT,
        input=stdin,
    )


class GoldenTest(unittest.TestCase):
    def test_golden_cases_match_expected(self) -> None:
        cases = sorted(GOLDEN.glob("*.ya"))
        self.assertGreaterEqual(len(cases), 5)
        for case in cases:
            name = case.stem
            with self.subTest(case=name):
                out_file = EXPECTED / f"{name}.out"
                err_file = EXPECTED / f"{name}.err"
                if not out_file.exists() and not err_file.exists():
                    self.fail(f"缺少期望文件：tests/expected/{name}.out 或 .err")

                result = _run_file(case)
                exp_out = out_file.read_text(encoding="utf-8") if out_file.exists() else ""
                exp_err = err_file.read_text(encoding="utf-8") if err_file.exists() else ""

                self.assertEqual(result.stderr, exp_err, f"{name} 的报错文本与期望不一致")
                self.assertEqual(result.stdout, exp_out, f"{name} 的输出与期望不一致")
                expected_code = 1 if exp_err else 0
                self.assertEqual(result.returncode, expected_code,
                                 f"{name} 的退出码应为 {expected_code}")


if __name__ == "__main__":
    unittest.main()
