"""错误码与诊断信息。

设计约定（见 docs/PLAN.md 3.5 与 docs/ERRORS.md）：

- 每条报错必须包含四段：错误码、位置、人话描述、修改建议；
- 错误码按大类分段：E01 词法、E02 语法、E03 类型、E04 名称、E05 穷尽性、E06 模块。
"""

from __future__ import annotations

from dataclasses import dataclass


# 错误码分段
LEXICAL = "E01"
SYNTAX = "E02"
TYPE = "E03"
NAME = "E04"
EXHAUSTIVENESS = "E05"
MODULE = "E06"


@dataclass(frozen=True)
class Span:
    """源码位置：行、列均从 1 开始。"""

    line: int
    column: int


@dataclass(frozen=True)
class Diagnostic:
    """一条面向用户的报错。"""

    code: str          # 例如 "E0301"
    span: Span         # 出错位置
    message: str       # 人话描述：错在哪
    hint: str = ""     # 修改建议：怎么改


# 已登记的错误码（详见 docs/ERRORS.md）。
#
# 注意：以下是「错误码登记表」的初始草稿，具体编号可在实现各阶段时调整；
# 一旦某个错误码写入测试快照，就不应再改动其含义。
ERROR_CODES: dict[str, str] = {
    "E0101": "遇到无法识别的字符",
    "E0201": "缺少语句或表达式",
    "E0202": "括号或花括号不匹配",
    "E0301": "类型不匹配（例如文本与整数相加）",
    "E0302": "函数调用参数数量或类型不对",
    "E0401": "使用了未声明的名字",
    "E0402": "同一作用域内名字重复声明",
    "E0501": "match 没有覆盖所有情况",
    "E0601": "找不到要导入的模块",
}


def describe(code: str) -> str:
    """返回错误码对应的中文说明；未登记时返回「未登记的错误码」。"""
    return ERROR_CODES.get(code, "未登记的错误码")
