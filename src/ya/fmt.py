"""芽语言代码格式化器（ya fmt）。

规则（见 docs/SCOPE_v0.3.md）：
- 缩进统一 4 个空格，按括号深度重排；
- 行尾不留空白，LF 换行，文件末尾恰好一个换行；
- 连续空行最多保留一行；
- 运算符两侧留一个空格，逗号后留一个空格，花括号前留一个空格；
- 字符串字面量与 # 注释的内容原样保留；
- 幂等：fmt(fmt(x)) == fmt(x)。
"""

from __future__ import annotations

import re
from pathlib import Path

INDENT = "    "
OPEN = "([{"
CLOSE = ")]}"
_PROTECT = {"->": "@@ARROW@@", "=>": "@@FATARROW@@", "..=": "@@RANGEINC@@",
            "..": "@@RANGE@@", "==": "@@EQ@@", "!=": "@@NE@@", "<=": "@@LE@@", ">=": "@@GE@@"}


def _split_line(line: str) -> list[tuple[str, str]]:
    """把一行拆成 code / string / comment 段，字符串与注释内容保持原样。"""
    segments: list[tuple[str, str]] = []
    buf: list[str] = []
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "#":
            if buf:
                segments.append(("code", "".join(buf)))
                buf = []
            segments.append(("comment", line[i:]))
            break
        if ch == '"':
            if buf:
                segments.append(("code", "".join(buf)))
                buf = []
            start = i
            i += 1
            while i < len(line):
                if line[i] == "\\":
                    i += 2
                    continue
                if line[i] == '"':
                    i += 1
                    break
                i += 1
            segments.append(("string", line[start:i]))
            continue
        buf.append(ch)
        i += 1
    if buf:
        segments.append(("code", "".join(buf)))
    return segments


def _normalize_code(code: str) -> str:
    if not code.strip():
        return ""
    # 先把多字符运算符保护起来，避免被单字符规则拆开
    for op, marker in _PROTECT.items():
        code = code.replace(op, marker)
    code = code.replace("\t", " ")
    code = re.sub(r" {2,}", " ", code)

    code = re.sub(r"\s*,", ",", code)
    code = re.sub(r",\s*(?=[)\]])", ",", code)
    code = re.sub(r",(?![)\]$])", ", ", code)
    code = re.sub(r"\s*:", ":", code)
    code = re.sub(r":(?!\s*$)", ": ", code)
    for marker in _PROTECT.values():
        code = re.sub(r"\s*" + re.escape(marker) + r"\s*", " " + marker + " ", code)
    # < 与 > 不自动加空格，避免把泛型 List<Int> 拆成比较运算
    code = re.sub(r"\s*([=+\*/%!|])\s*", r" \1 ", code)
    # 一元负号：只在两个操作数之间加空格
    code = re.sub(r"(?<=[\w\]\)])\s*-\s*(?=[\w\(\[\"])", " - ", code)
    code = re.sub(r"\s*\{", " {", code)
    code = re.sub(r"\(\s+", "(", code)
    code = re.sub(r"\s+\)", ")", code)
    code = re.sub(r"\[\s+", "[", code)
    code = re.sub(r"\s+\]", "]", code)
    code = re.sub(r"\s+", " ", code)
    code = code.strip()

    for marker, op in ((v, k) for k, v in _PROTECT.items()):
        code = code.replace(" " + marker + " ", " " + op + " ")
        code = code.replace(marker, op)
    # 区间符号紧贴两端，写成 1..=10、0..n
    code = re.sub(r"\s+(\.\.=|\.\.)", r"\1", code)
    code = re.sub(r"(\.\.=|\.\.)\s+", r"\1", code)
    return code


def _depth_delta(code: str) -> int:
    segments = _split_line(code)
    delta = 0
    for kind, text in segments:
        if kind != "code":
            continue
        for ch in text:
            if ch in OPEN:
                delta += 1
            elif ch in CLOSE:
                delta -= 1
    return delta


def format_source(source: str) -> str:
    """把 .ya 源码格式化为规范风格，返回新文本（LF 换行）。"""
    text = source.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    out: list[str] = []
    depth = 0
    previous_starts_pipe = False
    enum_context = False

    for raw in lines:
        segments = _split_line(raw.rstrip())
        code = "".join(t for k, t in segments if k == "code")
        stripped = code.strip()
        if not any(seg.strip() for _, seg in segments):
            if out and out[-1] != "":
                out.append("")
            previous_starts_pipe = False
            continue

        starts_pipe = stripped.startswith("|")
        # 先处理闭合括号带来的退格
        leading_close = 0
        for ch in stripped:
            if ch in CLOSE:
                leading_close += 1
            else:
                break
        local_depth = max(0, depth - leading_close)
        if starts_pipe and enum_context:
            local_depth = max(0, depth) + 1

        pieces: list[str] = []
        for idx, (k, seg) in enumerate(segments):
            if k == "code":
                piece = _normalize_code(seg)
                if (piece and idx + 1 < len(segments)
                        and seg.endswith(" ") and piece[-1] in "=>+-*/%:,|>"):
                    piece += " "
                pieces.append(piece)
            else:
                pieces.append(seg.rstrip())
        normalized = "".join(pieces).strip()
        indent = local_depth if not starts_pipe else (depth + 1 if enum_context else depth)
        out.append(INDENT * max(0, indent) + normalized)

        depth += _depth_delta(code)
        if depth < 0:
            depth = 0
        if re.match(r"^type\s+\S+\s*=\s*$", stripped):
            enum_context = True
        elif starts_pipe:
            enum_context = True
        else:
            enum_context = False
        previous_starts_pipe = starts_pipe

    while out and out[-1] == "":
        out.pop()
    return "\n".join(out) + "\n"


def format_file(path: Path, check_only: bool = False) -> tuple[bool, str]:
    """格式化单个文件；check_only=True 时只报告是否需要格式化。返回 (是否一致, 新文本)。"""
    source = path.read_text(encoding="utf-8")
    formatted = format_source(source)
    if not check_only and formatted != source:
        path.write_text(formatted, encoding="utf-8", newline="\n")
    return formatted == source, formatted