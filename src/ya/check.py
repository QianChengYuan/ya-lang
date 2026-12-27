"""阶段 4：类型检查（checker）。

输入：带符号信息的语法树
输出：带类型的中间表示 HIR（所有类型确定）

计划版本：v0.1（基础类型）、v0.2（记录、枚举、泛型、穷尽性）
实现要点（摘自 docs/PLAN.md 4.2）：
- 双向类型检查：已知目标类型时「检查」，未知时「推导」；
- 函数参数与返回值必须写出类型，局部变量可推导；
- 每次函数调用实例化一次泛型；
- 禁止隐式转换（E0301）；match 穷尽性检查（E0501）。
"""

from __future__ import annotations

from typing import Any


def check(program: Any) -> Any:
    """对程序做类型检查，返回 HIR。

    v0.0：尚未实现。
    """
    raise NotImplementedError("类型检查尚未实现（计划 v0.1）")
