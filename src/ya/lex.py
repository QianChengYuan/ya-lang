"""阶段 1：词法分析（lexer）。

输入：.ya 源码字符串
输出：Token 列表，每个 Token 记录种类、字面量、起止行列

计划版本：v0.1
实现要点（摘自 docs/PLAN.md 4.2）：
- 状态机或规则表扫描；中文标识符按 Unicode 字母判断边界；
- 字符串插值 "{表达式}" 需拆分为多个 Token；
- 关键字共 22 个，见 docs/SPEC.md 3.1。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Token:
    """一个词法单元。"""

    kind: str      # 种类，例如 "IDENT"、"INT"、"KEYWORD_FN"
    text: str      # 源码中的原始文本
    line: int      # 起始行（从 1 开始）
    column: int    # 起始列（从 1 开始）


def tokenize(source: str) -> list[Token]:
    """把源码切分为 Token 列表。

    v0.0：尚未实现。
    """
    raise NotImplementedError("词法分析尚未实现（计划 v0.1）")
