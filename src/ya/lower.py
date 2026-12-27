"""阶段 5：降级（lower）。

输入：HIR
输出：三地址码式 IR（语法糖全部拆掉）

计划版本：v0.1（基础子集）、v0.2（match、for、? 展开）
实现要点（摘自 docs/PLAN.md 4.2）：
- for 展开为迭代表达式；
- match 展开为判断链；
- ? 展开为提前返回；
- 必须有「降级前后行为一致」的测试保护。
"""

from __future__ import annotations

from typing import Any


def lower(hir: Any) -> Any:
    """把 HIR 降级为 IR。

    v0.0：尚未实现。
    """
    raise NotImplementedError("降级尚未实现（计划 v0.1）")
