"""阶段 1：词法分析（lexer）。

输入：.ya 源码字符串
输出：Token 列表，末尾带一个 EOF Token

v0.1 支持：
- 注释：# 到行尾
- 标识符：Unicode 字母或下划线开头，可含数字（支持中文）
- 关键字：24 个英文关键字（含 Some/None/Ok/Err 与新增的 break/continue）
- 字面量：整数（可含下划线分隔）、小数、布尔、文本（支持 {表达式} 插值）
- 运算符与标点：见 _PUNCT
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .diagnostics import CompileError, Diagnostic, Span

KEYWORDS = frozenset(
    {
        "fn", "let", "var", "if", "else", "match", "for", "in", "while", "return",
        "break", "continue", "type", "use", "pub", "true", "false", "and", "or", "not",
        "trait", "impl",
        "Some", "None", "Ok", "Err",
    }
)

# 长符号要排在短符号前面，保证最长匹配
_PUNCT = [
    "**=", "<<=", ">>=", "&=", "|=", "^=",
    "**", "<<", ">>",
    "..=", "->", "=>", "==", "!=", "<=", ">=", "+=", "-=", "*=", "/=", "%=", "..",
    "(", ")", "{", "}", "[", "]", ",", ":", ".", "+", "-", "*", "/", "%", "<", ">", "=", "|", ";", "?",
    "&", "^",
]

_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "{": "{", "}": "}"}

# 中文全角标点 → 应该用的英文半角符号
_FULLWIDTH_HINT = {
    "，": ",", "。": ".", "；": ";", "：": ":", "（": "(", "）": ")",
    "“": '"', "”": '"', "‘": "'", "’": "'", "＃": "#", "！": "!", "＝": "=",
    "＜": "<", "＞": ">", "＋": "+", "－": "-", "＊": "*", "／": "/", "【": "[", "】": "]",
}

INT_MIN = -(2 ** 63)
INT_MAX = 2 ** 63 - 1


@dataclass(frozen=True)
class Token:
    """一个词法单元。kind 为 INT/FLOAT/STRING/IDENT/KEYWORD/EOF 或符号本身。"""

    kind: str
    text: str
    line: int
    column: int
    length: int
    value: Any = None  # INT→int，FLOAT→float，STRING→parts 列表


def _span(line: int, column: int, length: int) -> Span:
    return Span(line, column, max(1, length))


class _Scanner:
    def __init__(self, source: str) -> None:
        self.src = source
        self.i = 0
        self.line = 1
        self.col = 1

    # ---- 基础 ----

    def peek(self, k: int = 0) -> str:
        j = self.i + k
        return self.src[j] if j < len(self.src) else ""

    def advance(self) -> str:
        ch = self.src[self.i]
        self.i += 1
        if ch == "\n":
            self.line += 1
            self.col = 1
        else:
            self.col += 1
        return ch

    def fail(self, code: str, line: int, col: int, length: int, message: str, hint: str = "") -> None:
        raise CompileError([Diagnostic(code, message, _span(line, col, length), hint)])

    # ---- 主循环 ----

    def tokens(self) -> list[Token]:
        out: list[Token] = []
        while True:
            self._skip_trivia()
            if self.i >= len(self.src):
                out.append(Token("EOF", "", self.line, self.col, 0))
                return out
            out.append(self._scan_token())

    def _skip_trivia(self) -> None:
        while self.i < len(self.src):
            ch = self.peek()
            if ch in (" ", "\t", "\n", "\r"):
                self.advance()
            elif ch == "#":
                while self.i < len(self.src) and self.peek() != "\n":
                    self.advance()
            else:
                return

    # ---- 单个词法单元 ----

    def _scan_token(self) -> Token:
        line, col = self.line, self.col
        ch = self.peek()

        if ch.isdigit():
            return self._scan_number()
        if ch == '"':
            return self._scan_string()
        if ch == "_" or ch.isalpha():
            return self._scan_ident(line, col)

        for p in _PUNCT:
            if self.src.startswith(p, self.i):
                for _ in range(len(p)):
                    self.advance()
                return Token(p, p, line, col, len(p))

        if ch in _FULLWIDTH_HINT:
            self.fail(
                "E0101", line, col, 1,
                f"遇到了中文全角符号「{ch}」",
                f"代码里的符号要用英文半角：把「{ch}」改成 {_FULLWIDTH_HINT[ch]}",
            )
        self.fail(
            "E0101", line, col, 1,
            f"遇到不认识的字符「{ch}」",
            "检查是不是多打了一个符号；注释用 # 开头，文本要用英文双引号括起来。",
        )
        raise AssertionError("unreachable")

    def _scan_ident(self, line: int, col: int) -> Token:
        start = self.i
        while self.i < len(self.src) and (self.peek().isalnum() or self.peek() == "_"):
            self.advance()
        text = self.src[start:self.i]
        kind = "KEYWORD" if text in KEYWORDS else "IDENT"
        return Token(kind, text, line, col, len(text))

    def _scan_number(self) -> Token:
        line, col = self.line, self.col
        start = self.i
        while self.i < len(self.src) and (self.peek().isdigit() or self.peek() == "_"):
            self.advance()
        digits = self.src[start:self.i]

        if digits.endswith("_") or "__" in digits:
            self.fail(
                "E0103", line, col, len(digits),
                "数字里的下划线只能夹在两个数字之间",
                "例如写 1_000_000；不要写成 1000_ 或 1__000。",
            )

        is_float = False
        if self.peek() == "." and self.peek(1).isdigit():
            is_float = True
            self.advance()
            frac_start = self.i
            while self.i < len(self.src) and (self.peek().isdigit() or self.peek() == "_"):
                self.advance()
            frac = self.src[frac_start:self.i]
            if frac.endswith("_") or "__" in frac:
                self.fail(
                    "E0103", line, col, self.i - start,
                    "数字里的下划线只能夹在两个数字之间",
                    "例如写 3.14；不要写成 3.14_ 或 3._14。",
                )

        text = self.src[start:self.i]

        # 科学计数法：1e16、1.5e-3、2E+10；e/E 后面必须是数字，或符号加数字
        if self.peek() in ("e", "E"):
            nxt = self.peek(1)
            if nxt.isdigit() or (nxt in ("+", "-") and self.peek(2).isdigit()):
                is_float = True
                self.advance()  # e / E
                if self.peek() in ("+", "-"):
                    self.advance()
                while self.peek().isdigit():
                    self.advance()
                text = self.src[start:self.i]

        if self.peek().isalnum() or self.peek() == "_":
            self.fail(
                "E0103", line, col, len(text) + 1,
                f"数字 {text} 后面不能直接跟字母",
                "在数字和名字之间加一个空格，例如 1 + x，或者检查是不是写错了。"
                "科学计数法要写成 1e16、1.5e-3 这样完整的形式。",
            )

        clean = text.replace("_", "")
        length = len(text)
        if is_float:
            try:
                value = float(clean)
            except ValueError:
                self.fail("E0103", line, col, length, f"数字 {text} 的写法不完整",
                          "科学计数法要写成 1e16、1.5e-3 这样完整的形式。")
                raise AssertionError("unreachable")
            if value in (float("inf"), float("-inf")):
                self.fail("E0103", line, col, length, f"小数 {text} 太大，超出了 Float 的范围", "写一个小一点的数。")
            return Token("FLOAT", text, line, col, length, value)

        value = int(clean)
        if value < INT_MIN or value > INT_MAX:
            self.fail(
                "E0103", line, col, length,
                f"整数 {text} 超出了 Int 的范围（-9223372036854775808 到 9223372036854775807）",
                "换一个小一点的整数；需要更大的范围可以写成小数（加 .0）。",
            )
        return Token("INT", text, line, col, length, value)

    def _scan_string(self) -> Token:
        line, col = self.line, self.col
        start = self.i
        self.advance()  # 开头的双引号
        buf: list[str] = []
        parts: list[tuple[Any, ...]] = []

        def flush() -> None:
            if buf:
                parts.append(("text", "".join(buf)))
                buf.clear()

        while True:
            if self.i >= len(self.src) or self.peek() == "\n":
                self.fail(
                    "E0102", line, col, 1,
                    "这段文本没有收尾的双引号",
                    '在文本末尾补上 "；如果文本要跨行，可以分成几个字符串拼起来。',
                )
            ch = self.peek()
            if ch == '"':
                self.advance()
                break
            if ch == "\\":
                e_line, e_col = self.line, self.col
                self.advance()
                nxt = self.peek()
                if nxt in _ESCAPES:
                    self.advance()
                    buf.append(_ESCAPES[nxt])
                else:
                    shown = nxt if nxt else "（文本结尾）"
                    self.fail(
                        "E0104", e_line, e_col, 2,
                        f"不认识的转义写法「\\{shown}」",
                        '可用的转义有：\\n 换行、\\t 制表符、\\\\ 反斜杠、\\" 双引号、\\{ 和 \\} 字面花括号。',
                    )
                continue
            if ch == "{":
                flush()
                b_line, b_col = self.line, self.col
                brace_span = _span(b_line, b_col, 1)
                self.advance()
                tokens: list[Token] = []
                while True:
                    self._skip_trivia()
                    if self.i >= len(self.src):
                        self.fail(
                            "E0105", b_line, b_col, 1,
                            "文本插值里的 { 没有配对的 }",
                            "补上配对的 }；想显示字面花括号请写 \\{ 或 \\}。",
                        )
                    if self.peek() == "}":
                        self.advance()
                        break
                    tokens.append(self._scan_token())
                tokens.append(Token("EOF", "", self.line, self.col, 0))
                parts.append(("expr", tokens, brace_span))
                continue
            if ch == "}":
                self.fail(
                    "E0106", self.line, self.col, 1,
                    "文本里的花括号 { } 是插值符号，不能单独出现",
                    "想显示字面花括号请写 \\} 或 \\{。",
                )
            buf.append(ch)
            self.advance()

        flush()
        raw = self.src[start:self.i]
        return Token("STRING", raw, line, col, self.i - start, parts)


def tokenize(source: str) -> list[Token]:
    """把源码切分为 Token 列表（末尾含 EOF）。"""
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    return _Scanner(normalized).tokens()
