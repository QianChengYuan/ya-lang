"""芽语言代码格式化器（ya fmt）。

规则（v0.3 起，未发布版本升级为基于词法 token 的行内间距）：
- 缩进统一 4 个空格，按括号深度重排；注释保留并随所在代码行对齐；
- 行尾不留空白，LF 换行，文件末尾恰好一个换行；连续空行最多保留一行；
- 间距由相邻 token 类型决定，而不是正则替换代码段，因此字符串与运算符/花括号之间不会丢空格；
- `<`/`>` 的泛型尖括号与比较运算区分；一元负号与二元减号区分；`..`/`..=` 区间符号紧贴两端；
- 字符串字面量原样保留，行结构保持原文件的逻辑行划分（不改变语法树语义）；
- 幂等：fmt(fmt(x)) == fmt(x)。
"""

from __future__ import annotations

import re
from pathlib import Path

from .lex import Token, tokenize

INDENT = "    "
_OPEN_KINDS = {"(", "[", "{"}
_CLOSE_KINDS = {")", "]", "}"}
_WORD_KINDS = {"IDENT", "KEYWORD", "INT", "FLOAT", "STRING"}
_BINARY_KINDS = {
    "+", "*", "/", "%", "=", "==", "!=", "<=", ">=", "<", ">", "->", "=>", "|",
    "+=", "-=", "*=", "/=", "%=",
    "**", "<<", ">>", "&", "^",
    "**=", "&=", "|=", "^=", "<<=", ">>=",
}
_GENERIC_NAMES = {"List", "Option", "Result", "HashMap", "HashSet"}
_UNARY_PREV_KEYWORDS = {"return", "if", "while", "in", "and", "or", "not", "else", "match"}


def _comment_start(raw_line: str, string_tokens: list[Token]) -> int | None:
    """找出行内注释的 # 下标（跳过字符串 token 覆盖的区间，包括插值里的 #）。"""
    ranges = sorted(
        (max(0, t.column - 1), max(0, t.column - 1 + t.length))
        for t in string_tokens if t.line >= 1
    )
    i = 0
    while i < len(raw_line):
        hit = next((end for start, end in ranges if start <= i < end), None)
        if hit is not None:
            i = max(i + 1, hit)
            continue
        if raw_line[i] == "#":
            return i
        i += 1
    return None


def _roles(tokens: list[Token], prev_line_tok: Token | None, generic_depth: int) -> tuple[list[str], Token | None, int]:
    """为同一行的 token 标注分隔角色（gen_lt/gen_gt/unary），并返回行尾状态。"""
    out: list[str] = []
    prev = prev_line_tok
    depth = generic_depth
    for idx, tok in enumerate(tokens):
        role = ""
        if tok.kind == "<":
            if prev is not None and prev.kind == "IDENT" and prev.text in _GENERIC_NAMES:
                role = "gen_lt"
                depth += 1
            elif prev is not None and prev.kind == "KEYWORD" and prev.text == "impl":
                # impl<T> 的类型参数列表：impl 后面只可能是类型参数或类型名
                role = "gen_lt"
                depth += 1
            elif depth > 0:
                # 泛型列表里的嵌套泛型（impl<T> Box<T>、List<Option<Int>>）
                role = "gen_lt"
                depth += 1
            elif depth == 0 and prev is not None and prev.kind == "IDENT" and _call_generic_ahead(tokens, idx):
                # 显式泛型实参的调用：id<Int>(3) 或函数声明 fn id<T>(x: T) -> T
                role = "gen_lt"
                depth += 1
        elif tok.kind == ">":
            if depth > 0:
                role = "gen_gt"
                depth -= 1
        elif tok.kind == ">>":
            # 嵌套泛型收尾：List<List<Int>> 的 >> 紧贴无空格；表达式里的位移则按二元运算符处理
            if depth >= 2:
                role = "gen_gt"
                depth -= 2
        elif tok.kind == "-":
            is_unary = (
                prev is None
                or prev.kind in _OPEN_KINDS
                or prev.kind in _CLOSE_KINDS - {")", "]"}
                or prev.kind in (",", ":", "=", "=>", "->", "+", "-", "*", "/", "%", "<", ">", "<=", ">=", "==", "!=", ";",
                                 "+=", "-=", "*=", "/=", "%=",
                                 "**", "<<", ">>", "&", "^", "|",
                                 "**=", "&=", "|=", "^=", "<<=", ">>=")
                or (prev.kind == "KEYWORD" and prev.text in _UNARY_PREV_KEYWORDS)
            )
            # `)`、`]` 后通常是二元减法；`}` 后一般也是新语句/二元位置，保守按二元处理。
            if prev is not None and prev.kind in (")", "]"):
                is_unary = False
            if is_unary:
                role = "unary"
        out.append(role)
        prev = tok
    return out, prev, depth


def _separator(prev: Token, cur: Token, prev_role: str, cur_role: str) -> str:
    """计算同一行相邻两个 token 之间的空格（返回 "" 或 " "）。"""
    # 紧贴类后缀/右定界符
    if cur.kind in (")", "]", ",", ".", "?", ";"):
        return ""
    if prev.kind in ("(", "[", "."):
        return ""
    if cur_role in ("gen_lt", "gen_gt"):
        return ""
    if prev_role == "gen_lt":
        return ""
    if prev_role == "gen_gt":
        return "" if cur.kind in (">", ">>", "(") else " "

    # 区间符号
    if cur.kind in ("..", "..=") or prev.kind in ("..", "..="):
        return ""
    # 一元负号：左边按需留空格，右边与数字紧贴
    if prev_role == "unary":
        return ""
    if cur_role == "unary":
        return "" if prev.kind in ("(", "[", "{", ",", ":") else " "

    # 花括号与括号
    if cur.kind == "{":
        return "" if prev.kind in ("(", "[", "{") else " "
    if cur.kind == "}":
        return "" if prev.kind == "{" else " "
    if prev.kind == "{":
        return " "
    if cur.kind == "(":
        if prev.kind == "IDENT" or prev.text in ("Some", "None", "Ok", "Err", "fn") or prev.kind in ("(", "["):
            return ""
        return " "
    if cur.kind == "[":
        # 下标访问 xs[0]、s[i]、f(x)[0] 紧贴前一个值；列表字面量前保留空格
        return "" if prev.kind in ("(", "[", "IDENT", ")", "]", "?") else " "
    if cur.kind == ":":
        return ""
    if prev.kind in (":", ",", ";"):
        return " "

    # 二元/关键字运算符与比较符
    if cur.kind in _BINARY_KINDS or prev.kind in _BINARY_KINDS:
        return " "
    if cur.kind in ("and", "or", "not") or prev.kind in ("and", "or", "not"):
        return " "

    if prev.kind == ")" and _is_wordlike(cur):
        return " "
    if _is_wordlike(prev) and _is_wordlike(cur):
        return " "
    return " "


def _call_generic_ahead(tokens: list[Token], idx: int) -> bool:
    """判断 tokens[idx] 的 < 是否开启一组显式泛型实参，且右尖括号后面紧跟 (。"""
    depth = 1
    j = idx + 1
    while j < len(tokens):
        t = tokens[j]
        if t.kind == "<":
            depth += 1
        elif t.kind == ">":
            depth -= 1
            if depth == 0:
                return j + 1 < len(tokens) and tokens[j + 1].kind == "("
        elif t.kind == ">>":
            depth -= 2
            if depth == 0:
                return j + 1 < len(tokens) and tokens[j + 1].kind == "("
            if depth < 0:
                return False
        elif not (t.kind == "IDENT" or t.kind == "," or t.kind in ("(", ")", "->")
                  or (t.kind == "KEYWORD" and t.text == "fn")):
            return False
        j += 1
    return False


def _is_wordlike(tok: Token) -> bool:
    return tok.kind in _WORD_KINDS


def _render_code(tokens: list[Token], prev_line_tok: Token | None, generic_depth: int) -> tuple[str, Token | None, int]:
    if not tokens:
        return "", prev_line_tok, generic_depth
    roles, end_prev, end_depth = _roles(tokens, prev_line_tok, generic_depth)
    pieces = [tokens[0].text]
    for i in range(1, len(tokens)):
        pieces.append(_separator(tokens[i - 1], tokens[i], roles[i - 1], roles[i]))
        pieces.append(tokens[i].text)
    return "".join(pieces), end_prev, end_depth


def format_source(source: str) -> str:
    """把 .ya 源码格式化为规范风格，返回新文本（LF 换行、语法树不变）。"""
    text = source.replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = text.split("\n")
    # tokenize 需要非空源码；空输入或纯注释都合法。
    all_tokens = [t for t in tokenize(text) if t.kind != "EOF"]
    tokens_by_line: dict[int, list[Token]] = {}
    strings_by_line: dict[int, list[Token]] = {}
    for t in all_tokens:
        tokens_by_line.setdefault(t.line, []).append(t)
        if t.kind == "STRING":
            strings_by_line.setdefault(t.line, []).append(t)

    out: list[str] = []
    depth = 0
    enum_context = False
    generic_depth = 0
    prev_code_tok: Token | None = None
    max_source_line = max([0] + list(tokens_by_line.keys()))

    # 保留原始逻辑行（也覆盖纯注释与文件末尾）；token 行号均落在 1..max_source_line。
    line_count = max(len(raw_lines) - 1 if raw_lines and raw_lines[-1] == "" else len(raw_lines), max_source_line)
    for line_no in range(1, line_count + 1):
        raw_line = raw_lines[line_no - 1] if line_no <= len(raw_lines) else ""
        line_tokens = tokens_by_line.get(line_no, [])
        hash_idx = _comment_start(raw_line, strings_by_line.get(line_no, []))
        comment = raw_line[hash_idx:].rstrip() if hash_idx is not None else ""

        code_text, new_prev, new_depth = _render_code(line_tokens, prev_code_tok, generic_depth)
        if line_tokens:
            prev_code_tok = new_prev
            generic_depth = new_depth

        delta = sum(1 for t in line_tokens if t.kind in _OPEN_KINDS) - sum(
            1 for t in line_tokens if t.kind in _CLOSE_KINDS
        )
        leading_close = 0
        for t in line_tokens:
            if t.kind in _CLOSE_KINDS:
                leading_close += 1
            else:
                break
        local_depth = max(0, depth - leading_close)

        stripped_code = code_text.strip()
        starts_pipe = stripped_code.startswith("|")
        indent_level = (depth + 1 if enum_context else depth) if starts_pipe else local_depth
        indent = INDENT * max(0, indent_level)

        if not line_tokens and not comment:
            if out and out[-1] != "":
                out.append("")
            continue

        comment_part = (" " + comment) if (code_text and comment) else comment
        line_out = (indent + code_text + comment_part).rstrip()
        out.append(line_out)

        if re.match(r"^type\s+\S+\s*=\s*$", stripped_code):
            enum_context = True
        elif starts_pipe:
            enum_context = True
        else:
            enum_context = False
        depth = max(0, depth + delta)

    while out and out[-1] == "":
        out.pop()
    return "\n".join(out) + "\n" if out else ""


def format_file(path: Path, check_only: bool = False) -> tuple[bool, str]:
    """格式化单个文件；check_only=True 时只报告是否需要格式化。返回 (是否一致, 新文本)。"""
    source = path.read_text(encoding="utf-8")
    formatted = format_source(source)
    if not check_only and formatted != source:
        path.write_text(formatted, encoding="utf-8", newline="\n")
    return formatted == source, formatted
