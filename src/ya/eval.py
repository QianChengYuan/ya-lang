"""阶段 6：后端——树遍历求值器（evaluator）。

输入：IR（v0.1 可直接走 AST，待 IR 稳定后改为按 IR 执行）
输出：程序运行结果，标准输出写到 stdout

计划版本：v0.1
实现要点（摘自 docs/PLAN.md 4.2）：
- 按 IR 逐条执行；
- 边界行为（整数溢出、除零）的语义在这里定死，并写入 docs/SPEC.md；
- v0.5 起另加 JavaScript 后端，二者边界行为必须一致。
"""

from __future__ import annotations

from typing import Any


def evaluate(ir: Any) -> Any:
    """执行降级后的中间表示。

    v0.0：尚未实现。
    """
    raise NotImplementedError("求值器尚未实现（计划 v0.1）")
