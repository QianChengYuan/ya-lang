"""语法树（AST）节点。

各阶段共用：语法分析负责构造，名称解析填 sym / decl，类型检查写 ty。
ty 约定为类型名字符串：Int / Float / Bool / String / Void。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar, Optional

from .diagnostics import Span


@dataclass
class Node:
    span: Span
    ty: ClassVar[Optional[str]] = None


# ---------- 表达式 ----------

@dataclass
class IntLit(Node):
    value: int


@dataclass
class FloatLit(Node):
    value: float


@dataclass
class BoolLit(Node):
    value: bool


@dataclass
class StringLit(Node):
    # parts 的元素：("text", 文本) 或 ("expr", 表达式节点, 插值区域 span)
    parts: list[tuple[Any, ...]]


@dataclass
class VarRef(Node):
    name: str
    sym: Any = field(default=None, init=False)


@dataclass
class Unary(Node):
    op: str
    operand: Node


@dataclass
class Binary(Node):
    op: str
    left: Node
    right: Node


@dataclass
class RangeExpr(Node):
    start: Node
    end: Node


@dataclass
class Call(Node):
    name: str
    name_span: Span
    args: list[Node]
    sym: Any = field(default=None, init=False)


@dataclass
class MethodCall(Node):
    receiver: Node
    name: str
    name_span: Span
    args: list[Node]


@dataclass
class IfExpr(Node):
    cond: Node
    then_block: "Block"
    else_branch: Any = None  # Block | IfExpr | None


# ---------- 语句与声明 ----------

@dataclass
class Block(Node):
    items: list[Any]


@dataclass
class VarDecl(Node):
    name: str
    name_span: Span
    mutable: bool
    annotation: Optional[str]
    annotation_span: Optional[Span]
    value: Optional[Node]
    sym: Any = field(default=None, init=False)


@dataclass
class Param(Node):
    name: str
    name_span: Span
    type_name: str
    type_span: Span = None  # type: ignore[assignment]
    sym: Any = field(default=None, init=False)


@dataclass
class Assign(Node):
    target: VarRef
    value: Node


@dataclass
class ReturnStmt(Node):
    value: Optional[Node]


@dataclass
class WhileStmt(Node):
    cond: Node
    body: Block


@dataclass
class ForRangeStmt(Node):
    var: VarDecl
    iterable: RangeExpr
    body: Block


@dataclass
class ExprStmt(Node):
    expr: Node


@dataclass
class FnDecl(Node):
    name: str
    name_span: Span
    params: list[Param]
    ret: Optional[str]
    ret_span: Optional[Span]
    body: Block
    param_types: list[str] = field(default_factory=list, init=False)
    sym: Any = field(default=None, init=False)


@dataclass
class Program(Node):
    items: list[FnDecl]
