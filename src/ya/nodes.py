"""语法树（AST）节点。

各阶段共用：语法分析负责构造，名称解析填 sym / decl，类型检查写 ty。
ty 约定为类型名字符串：Int / Float / Bool / String / Void / Never，
以及 List<T>、Option<T>、Result<T,E> 和用户类型名（跨模块带限定，如 text.Shape）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar, Optional

from .diagnostics import Span


@dataclass
class Node:
    span: Span
    ty: ClassVar[Optional[str]] = None
    module: Any = field(default=None, init=False, repr=False, compare=False)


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
class TryExpr(Node):
    """后缀 ?：Result/Option 成功取值，失败从当前函数提前返回。"""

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
    inclusive: bool = True  # a..=b 含终点；a..b 不含


@dataclass
class Call(Node):
    name: str
    name_span: Span
    args: list[Node]
    qualifier: Optional[str] = None  # 模块名（use 导入后的最后一段），None 表示本模块
    type_args: list[str] = field(default_factory=list)  # 显式泛型实参：id<Int>(3) 里的 ["Int"]
    type_args_span: Optional[Span] = None
    sym: Any = field(default=None, init=False)
    type_info: Any = field(default=None, init=False)  # 构造器所属类型


@dataclass
class CallExpr(Node):
    """把任意算出函数值的表达式直接调用：f(x)、make()(x)、(f)(x)。"""

    callee: Node
    args: list[Node]
    sym: Any = field(default=None, init=False)  # 检查阶段：若被调值是具名函数则回填


@dataclass
class LambdaExpr(Node):
    """匿名函数：fn(x: Int) -> Int { x * 2 }。参数类型可省略，由期望的 fn 类型推断。"""

    params: list["Param"]
    ret: Optional[str]
    ret_span: Optional[Span]
    body: "Block"
    type_params: list[str] = field(default_factory=list)
    param_types: list[str] = field(default_factory=list, init=False)
    sym: Any = field(default=None, init=False)
    lambda_id: int = 0


@dataclass
class MethodCall(Node):
    receiver: Node
    name: str
    name_span: Span
    args: list[Node]
    type_args: list[str] = field(default_factory=list)  # 模块限定调用的显式泛型实参：list.map<Int, Int>(...)
    type_args_span: Optional[Span] = None
    sym: Any = field(default=None, init=False)        # 模块限定调用时指向被调声明
    type_info: Any = field(default=None, init=False)  # 模块限定构造器所属类型


@dataclass
class IfExpr(Node):
    cond: Node
    then_block: "Block"
    else_branch: Any = None  # Block | IfExpr | None


@dataclass
class ListLit(Node):
    items: list[Node]


@dataclass
class MatchExpr(Node):
    scrutinee: Node
    arms: list["MatchArm"]


@dataclass
class MatchArm(Node):
    pattern: "Pattern"
    body: Any  # 表达式节点或 Block
    guard: Optional[Node] = None  # 分支条件：pattern if 条件 => ...


# ---------- 模式（match 分支与 let 解构共用） ----------

@dataclass
class Pattern(Node):
    pass


@dataclass
class WildcardPattern(Pattern):
    """_：匹配任意值，不绑定名字。"""


@dataclass
class BindPattern(Pattern):
    """小写名字：匹配任意值并把值绑定到这个名字。"""

    name: str
    name_span: Span
    sym: Any = field(default=None, init=False)


@dataclass
class LiteralPattern(Pattern):
    """字面量模式：0、-1、1.5、"文本"、true/false。kind 为 Int/Float/String/Bool。"""

    kind: str
    value: Any
    text: str = ""


@dataclass
class CtorPattern(Pattern):
    """构造器模式：Some(v)、Circle(r)、None。"""

    name: str
    name_span: Span
    args: list[Pattern]
    has_parens: bool = False


@dataclass
class RecordPattern(Pattern):
    """记录模式：Point { x, y } 或 Point { x: 0, y: b }；fields 为 (字段名, 字段名 span, 子模式)。"""

    type_name: str
    name_span: Span
    fields: list[tuple[str, Span, Pattern]]
    type_info: Any = field(default=None, init=False)


@dataclass
class ListPattern(Pattern):
    """列表模式：[a, b] 匹配长度恰好为 2 的列表；[] 只匹配空列表。"""

    items: list[Pattern]


@dataclass
class FieldAccess(Node):
    receiver: Node
    name: str
    name_span: Span


@dataclass
class IndexExpr(Node):
    """下标访问：列表或文本的 receiver[index]，下标从 0 开始。"""

    receiver: Node
    index: Node


@dataclass
class RecordLit(Node):
    # fields: (字段名, 字段名 span, 值表达式)
    type_name: str
    name_span: Span
    fields: list[tuple[str, Span, Node]]
    sym: Any = field(default=None, init=False)
    type_info: Any = field(default=None, init=False)


@dataclass
class RecordUpdate(Node):
    """record with { field: value, ... }：复制一条记录并替换指定字段。"""

    base: Node
    fields: list[tuple[str, Span, Node]]


@dataclass
class ConstructExpr(Node):
    # 内建构造：Some / None / Ok / Err
    ctor: str
    args: list[Node]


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
    is_self: bool = False
    sym: Any = field(default=None, init=False)


@dataclass
class LetDestructure(Node):
    """let 解构：let Point { x, y } = 值（模式必须是记录模式且一定能匹配）。"""

    pattern: Pattern
    value: Node


@dataclass
class Assign(Node):
    # target 是 VarRef 或 IndexExpr；op 为 "=" 或复合赋值
    # "+=" "-=" "*=" "/=" "%=" "**=" "&=" "|=" "^=" "<<=" ">>="
    target: Node
    value: Node
    op: str = "="


@dataclass
class ReturnStmt(Node):
    value: Optional[Node]


@dataclass
class BreakStmt(Node):
    pass


@dataclass
class ContinueStmt(Node):
    pass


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
    pub: bool = False
    type_params: list[str] = field(default_factory=list)
    constraints: list[tuple[str, str]] = field(default_factory=list)
    param_types: list[str] = field(default_factory=list, init=False)
    sym: Any = field(default=None, init=False)


@dataclass
class Variant(Node):
    # fields: (字段名, 字段名 span, 类型名, 类型 span)
    name: str
    name_span: Span
    fields: list[tuple[str, Span, str, Span]]


@dataclass
class TypeDecl(Node):
    # kind: "enum"（| 分支）或 "record"（{ 字段 }）
    # enum_fields: (字段名, 字段名 span, 类型名, 类型 span)
    name: str
    name_span: Span
    kind: str
    variants: list[Variant]
    fields: list[tuple[str, Span, str, Span]]
    pub: bool = False
    type_params: list[str] = field(default_factory=list)
    sym: Any = field(default=None, init=False)


@dataclass
class TraitMethod(Node):
    """接口里只声明签名、不写函数体的方法。"""

    name: str
    name_span: Span
    params: list["Param"]
    ret: Optional[str]
    ret_span: Optional[Span]
    param_types: list[str] = field(default_factory=list, init=False)
    sym: Any = field(default=None, init=False)


@dataclass
class TraitDecl(Node):
    name: str
    name_span: Span
    methods: list[TraitMethod]
    pub: bool = False
    sym: Any = field(default=None, init=False)


@dataclass
class ImplDecl(Node):
    """impl 块：impl Person { ... } 或 impl Show for Person { ... }。"""

    trait_name: Optional[str]
    trait_span: Optional[Span]
    type_name: str
    type_span: Span
    methods: list[FnDecl]
    type_params: list[str] = field(default_factory=list)
    pub: bool = False
    sym: Any = field(default=None, init=False)


@dataclass
class UseDecl(Node):
    path: list[str]  # use a.b → ["a", "b"]
    path_span: Span


@dataclass
class Program(Node):
    items: list[Any]  # FnDecl | TypeDecl | UseDecl
