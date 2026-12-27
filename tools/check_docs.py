#!/usr/bin/env python3
"""检查版本号与对外文档口径是否同步（CI 与本地提交前均可直接运行）。"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read_version() -> str:
    init = (ROOT / "src" / "ya" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', init, re.M)
    if not match:
        raise AssertionError("src/ya/__init__.py 缺少 __version__")
    return match.group(1)


def check_docs(root: Path = ROOT) -> list[str]:
    problems: list[str] = []
    init_text = (root / "src" / "ya" / "__init__.py").read_text(encoding="utf-8")
    version = re.search(r'^__version__\s*=\s*"([^"]+)"', init_text, re.M).group(1)  # type: ignore[union-attr]
    py_version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    js_version = json.loads((root / "package.json").read_text(encoding="utf-8"))["version"]
    if py_version != version or js_version != version:
        problems.append(f"版本号不一致：__init__={version}, pyproject={py_version}, package.json={js_version}")

    expected = {
        "docs/GETTING_STARTED.md": [f"`ya {version}`", "python -m pip install ."],
        "docs/SPEC.md": [f"草案 v{version}"],
        "docs/ERRORS.md": [f"**状态**：v{version}"],
        "docs/PLAN.md": [f"方案版本：v{version}"],
        "README.md": [f"输出 ya {version}"],
    }
    for rel, needles in expected.items():
        text = (root / rel).read_text(encoding="utf-8")
        for needle in needles:
            if needle not in text:
                problems.append(f"{rel} 未同步当前版本口径：缺少 {needle}")

    required_extra = {
        "README.md": ["test_v09.py", "主干包含未发布改进"],
        "docs/SPEC.md": ["测试文件约定"],
    }
    for rel, needles in required_extra.items():
        text = (root / rel).read_text(encoding="utf-8")
        for needle in needles:
            if needle not in text:
                problems.append(f"{rel} 缺少最新主干文档说明：{needle}")

    banned = {
        "docs/GETTING_STARTED.md": ["PYTHONPATH=", "远程芽圃与版本范围会在后续版本补齐"],
        "docs/SPEC.md": ["**适用版本**：v0.5", "## 9. v0.5 实现范围"],
        "docs/PLAN.md": ["当前实现状态（v0.5）", "远程拉取与版本范围留待"],
    }
    for rel, needles in banned.items():
        text = (root / rel).read_text(encoding="utf-8")
        for needle in needles:
            if needle in text:
                problems.append(f"{rel} 仍含过时表述：{needle}")
    return problems


def main() -> int:
    problems = check_docs()
    if problems:
        for p in problems:
            print("文档检查失败：" + p, file=sys.stderr)
        return 1
    print("文档版本与特性口径检查通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
