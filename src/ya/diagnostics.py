"""错误码与诊断信息。

设计约定（见 docs/PLAN.md 3.5 与 docs/ERRORS.md）：

- 每条报错必须包含四段：错误码、位置、人话描述、修改建议；
- 错误码按大类分段：
    E01xx 词法   E02xx 语法   E03xx 类型
    E04xx 名称   E05xx 穷尽性  E06xx 模块   E07xx 运行时
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field, replace

# 错误码分段
LEXICAL = "E01"
SYNTAX = "E02"
TYPE = "E03"
NAME = "E04"
EXHAUSTIVENESS = "E05"
MODULE = "E06"
RUNTIME = "E07"


@dataclass(frozen=True)
class Span:
    """源码位置：行、列均从 1 开始，length 为占用的字符数。"""

    line: int
    column: int
    length: int = 1


@dataclass(frozen=True)
class Related:
    """报错里顺带指出的另一处位置（例如「这个值的类型是 String」）。"""

    span: Span
    label: str
    path: str = ""            # 关联位置来自其他模块时的显示路径
    source: str = ""          # 关联位置来自其他模块时的源码


@dataclass(frozen=True)
class Diagnostic:
    """一条面向用户的报错。"""

    code: str                      # 错误码，例如 "E0301"
    message: str                   # 人话描述：错在哪（显示在 ^^^^ 后面）
    span: Span                     # 主要出错位置
    hint: str = ""                 # 修改建议：怎么改
    related: tuple[Related, ...] = field(default_factory=tuple)
    path: str = ""                 # 出错所在模块的显示路径（多模块时用于选中源码）
    source: str = ""               # 出错所在模块的源码


class YaError(Exception):
    """芽语言所有面向用户的错误的基类，携带一条或多条诊断。"""

    def __init__(self, diagnostics: list[Diagnostic] | tuple[Diagnostic, ...]):
        self.diagnostics = list(diagnostics)
        super().__init__("; ".join(d.message for d in self.diagnostics))


class CompileError(YaError):
    """编译期错误（词法、语法、名称、类型）。"""


class RuntimeFault(YaError):
    """运行期错误（除零、溢出、转换失败等）。只有一个诊断。"""

    def __init__(self, diagnostic: Diagnostic):
        super().__init__([diagnostic])


# 错误码登记表。写进测试快照后不得再改含义。
ERROR_CODES: dict[str, str] = {
    # E01xx 词法
    "E0101": "遇到无法识别的字符",
    "E0102": "文本没有闭合引号",
    "E0103": "数字字面量写法不合法或超出范围",
    "E0104": "无法识别的转义写法",
    "E0105": "字符串插值里的 { 没有配对的 }",
    "E0106": "文本里的花括号 { } 是插值符号，不能单独出现",
    # E02xx 语法
    "E0201": "缺少语句或表达式",
    "E0202": "括号或花括号不匹配",
    "E0203": "这里出现了意外的内容",
    "E0204": "关键字不能用作名字",
    "E0205": "这项语法在当前版本尚未支持（计划在后续版本推出）",
    "E0206": "return 只能写在函数里",
    "E0207": "break/continue 只能写在循环里",
    # E03xx 类型
    "E0301": "类型不匹配",
    "E0302": "函数调用的参数不对",
    "E0303": "条件必须是 Bool",
    "E0304": "未知的类型名",
    "E0305": "函数声明了返回类型，但没给出返回值",
    "E0306": "函数没有声明返回类型，却算出了一个值",
    "E0307": "区间只能用在 for 循环里",
    "E0308": "这个类型上没有这个方法",
    "E0309": "无法推导类型，需要显式标注",
    "E0310": "列表元素类型不一致",
    "E0311": "这个类型上没有这个字段",
    "E0312": "模式不属于被匹配的枚举类型",
    # E04xx 名称与作用域
    "E0401": "使用了未声明的名字",
    "E0402": "同一作用域内名字重复声明",
    "E0403": "给不可变变量重新赋值",
    # E05xx 穷尽性
    "E0501": "match 没有覆盖所有情况",
    "E0502": "match 分支重复或不可达",
    "E0503": "match 只支持枚举、Option、Result、Int、Float、String、Bool",
    # E06xx 模块
    "E0601": "找不到要导入的模块",
    "E0602": "名字在模块里没有公开",
    "E0603": "模块循环导入",
    "E0604": "模块里没有这个名字",
    "E0605": "导入的模块名冲突",
    # E07xx 运行时
    "E0701": "除数为 0",
    "E0702": "整数运算溢出",
    "E0703": "文本转数字失败",
    "E0704": "程序等待输入，但输入已经结束",
    "E0705": "列表下标越界",
    "E0706": "断言失败",
    "E0707": "文本下标越界或分隔符为空",
    "E0708": "函数调用层数过深（递归超过上限）",
    "E0709": "无穷大或 NaN 不能转成整数 Int",
    "E0710": "Int 的 ** 指数不能是负数",
    "E0711": "负数的非整数次幂不是实数",
    "E0712": "移位位数不在 0～63 之间",
}


def describe(code: str) -> str:
    """返回错误码对应的中文说明；未登记时返回「未登记的错误码」。"""
    return ERROR_CODES.get(code, "未登记的错误码")


def display_width(text: str) -> int:
    """按终端显示宽度计算字符串宽度：中日韩全角字符占 2 列，其余占 1 列。"""
    width = 0
    for ch in text:
        if unicodedata.east_asian_width(ch) in ("W", "F"):
            width += 2
        else:
            width += 1
    return width


def attach_source(err: YaError, path: str, source: str) -> YaError:
    """给异常里的每条诊断补上所属模块的路径与源码（已填的不覆盖）。"""
    err.diagnostics = [
        d if d.path else replace(d, path=path, source=source)
        for d in err.diagnostics
    ]
    return err


def render(diag: Diagnostic, path: str, source: str) -> str:
    """把一条诊断渲染成四段式文本：错误码+位置、代码片段、描述、修改建议。"""
    path = diag.path or path
    source = diag.source or source
    lines = source.splitlines()
    entries: list[tuple[Span, str, str, str]] = [
        (diag.span, diag.message, path, source)
    ]
    entries.extend((r.span, r.label, r.path or path, r.source or source)
                   for r in diag.related)
    entries.sort(key=lambda e: (e[0].line, e[0].column))

    gutter = max(2, max(len(str(sp.line)) for sp, _, _, _ in entries))
    out = [f"错误[{diag.code}]  {path}:{diag.span.line}:{diag.span.column}"]

    # 按源码文件分组：主位置所在文件在前，关联位置保持出现顺序；每组自动带前后一行上下文。
    groups: list[tuple[str, str, list[tuple[Span, str]]]] = []
    for span, label, e_path, e_source in entries:
        found = next((g for g in groups if g[0] == e_path and g[1] == e_source), None)
        if found is None:
            found = (e_path, e_source, [])
            groups.append(found)
        found[2].append((span, label))

    for g_idx, (e_path, e_source, group_entries) in enumerate(groups):
        if g_idx > 0 and e_path != path:
            out.append(f"  ── {e_path}")
        e_lines = e_source.splitlines()
        by_line: dict[int, list[tuple[Span, str]]] = {}
        visible: set[int] = set()
        for span, label in group_entries:
            by_line.setdefault(span.line, []).append((span, label))
            visible.update(n for n in (span.line - 1, span.line, span.line + 1)
                           if 1 <= n <= max(1, len(e_lines)))
        prev_line = 0
        for line_no in sorted(visible):
            if prev_line and line_no > prev_line + 1:
                out.append(f"  {' ' * gutter} | ⋮")
            prev_line = line_no
            text = e_lines[line_no - 1] if 1 <= line_no <= len(e_lines) else ""
            out.append(f"  {str(line_no).rjust(gutter)} | {text}".rstrip())
            for span, label in sorted(by_line.get(line_no, []), key=lambda e: e[0].column):
                pad = display_width(text[: max(0, span.column - 1)])
                fragment = text[max(0, span.column - 1) : max(0, span.column - 1) + max(1, span.length)]
                width = max(1, display_width(fragment))
                out.append(f"  {' ' * gutter} | {' ' * pad}{'^' * width} {label}")

    if diag.hint:
        out.append("")
        out.append(f"  提示：{diag.hint}")
    return "\n".join(out)
