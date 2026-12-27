"""阶段 3：名称解析（resolver）。

输入：语法树
输出：带符号信息的语法树（每个标识符指向它的声明）

计划版本：v0.1
实现要点（摘自 docs/PLAN.md 4.2）：
- 作用域链：全局 → 模块 → 函数 → 代码块；
- 同名遮蔽规则要固定下来并写进文档；
- 未声明的名字在这一阶段报 E0401。
"""

from __future__ import annotations

from typing import Any, Protocol


class ResolvedProgram(Protocol):
    """带符号信息的程序（v0.1 用具体类替换本协议）。"""


def resolve(program: Any) -> Any:
    """为语法树中的每个名字绑定声明。

    v0.0：尚未实现。
    """
    raise NotImplementedError("名称解析尚未实现（计划 v0.1）")
