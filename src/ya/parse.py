"""阶段 2：语法分析（parser）。

输入：Token 列表
输出：抽象语法树（AST）

计划版本：v0.1
实现要点（摘自 docs/PLAN.md 4.2）：
- 语句用递归下降，表达式用 Pratt 优先级解析；
- 枚举分支（如 Circle(radius)）属于标签联合体，注意解析歧义；
- 报错后要做错误恢复，不能遇到一个错词就整体崩溃。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .lex import Token


@dataclass(frozen=True)
class Program:
    """一个 .ya 文件解析后的根节点。"""

    items: list[Any]  # 顶层声明：函数、类型、导入等（v0.1 实现具体节点）


def parse(tokens: list[Token]) -> Program:
    """把 Token 列表解析为语法树。

    v0.0：尚未实现。
    """
    raise NotImplementedError("语法分析尚未实现（计划 v0.1）")
