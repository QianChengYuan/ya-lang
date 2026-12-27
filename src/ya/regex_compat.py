"""正则公共子集：解释器（Python re）与 JS 后端（RegExp）的校验与翻译。

两个后端的正则引擎不同：Python 3.11+ 的 `re` 与 ECMAScript 的 `RegExp`（带 `u` 标志）。
为了让同一条模式和同一段文本在两个后端得到同样的结果，这里定义一个公共子集：

支持：
- 字面字符、`.`、`^`、`$`（都是「只匹配字符串开头/结尾」，不会在末尾换行前提前匹配）；
- 字符类 `[...]`、`[^...]`、转义 `\\d \\D \\w \\W \\s \\S \\b \\B`（`\\d`、`\\w` 只认 ASCII，
  解释器侧用 re.ASCII 对齐 JS 的语义）；
- 分组 `(...)`、非捕获 `(?:...)`、前瞻 `(?=...)` / `(?!...)`、命名分组
  （`(?P<name>...)` 与 `(?<name>...)` 两种写法都接受，自动互相翻译）、
  命名反向引用（`(?P=name)` 与 `\\k<name>` 都接受，自动互相翻译）、数字反向引用 `\\1`；
- 量词 `* + ? {m} {m,} {m,n}` 及非贪婪变体 `*? +? ?? {m,n}?`；
- 忽略大小写 / 多行 / 点号匹配换行：只在整条模式最前面写 `(?i)`、`(?m)`、`(?s)`（可组合，如 `(?im)`）。

两边都拒绝（返回同一个中文 Err）：
- `\\p{...}` / `\\P{...}`（Unicode 属性）、`\\N{...}`、`\\A` / `\\Z` 锚点；
- 后行断言 `(?<=...)` / `(?<!...)`、原子分组 `(?>...)`、注释分组 `(?#...)`、条件分组 `(?(...)...)`；
- 内联标志分组 `(?i:...)`，或不在最前面的 `(?i)`；
- 占有量词（`a++`、`a?+`、`a{2,}+`）。

只要模式里出现上述不支持的写法，或引擎编译失败，两端都得到同一句中文 `Err`。
JS 后端的 `__yaRegexPrepare` 是这里 `translate_for_python` 的逐条镜像，改动时两边必须同步。
"""

from __future__ import annotations

import re
from typing import Optional

# 引擎报语法错误时的统一中文文案（两端必须一字不差）
REGEX_INVALID = "正则表达式无效：写法有误，请检查括号、方括号与转义是否配对"

MSG_UNICODE_PROP = "不支持的正则写法：\\p{...} / \\P{...}（Unicode 属性），请改用字符范围"
MSG_UNICODE_NAME = "不支持的正则写法：\\N{...}，请改用字面字符或 \\uXXXX"
MSG_ANCHOR = "不支持的正则写法：\\A / \\Z 锚点，请改用 ^ 和 $"
MSG_LOOKBEHIND = "暂不支持后行断言 (?<=...) / (?<!...)"
MSG_ATOMIC = "不支持的正则写法：原子分组 (?>...)"
MSG_COMMENT = "不支持的正则写法：注释分组 (?#...)"
MSG_CONDITIONAL = "不支持的正则写法：条件分组 (?(...)...)"
MSG_POSSESSIVE = "不支持占有量词（如 a++、a?+、a{2,}+）：请改用普通量词"
MSG_FLAG_GROUP = "不支持内联标志分组 (?i:...)：请把 (?i) 写在整条正则的最前面"
MSG_FLAG_LATE = "不支持内联标志分组：请把 (?i) 等标志写在整条正则的最前面"

_GROUP_NAME_RE = re.compile(r"^[^\W\d]\w*$", re.UNICODE)


def _flag_error(ch: str) -> str:
    return f"不支持的标志「{ch}」：只支持 i、m、s（忽略大小写、多行、点号匹配换行）"


def _group_name_ok(name: str) -> bool:
    return bool(_GROUP_NAME_RE.match(name))


def translate_for_python(pattern: str) -> tuple[Optional[str], Optional[str]]:
    """把公共子集里的模式翻译成给 Python re 使用的写法。

    返回 `(翻译后的模式, None)` 或 `(None, 中文错误信息)`。
    翻译内容：`(?<name>`→`(?P<name>`、`\\k<name>`→`(?P=name)`、`$`→`\\Z`。
    """
    out: list[str] = []
    i = 0
    n = len(pattern)
    in_class = False
    seen_content = False
    while i < n:
        c = pattern[i]
        if c == "\\":
            if i + 1 >= n:
                return None, REGEX_INVALID
            nxt = pattern[i + 1]
            if nxt in ("p", "P") and i + 2 < n and pattern[i + 2] == "{":
                return None, MSG_UNICODE_PROP
            if nxt == "N" and i + 2 < n and pattern[i + 2] == "{":
                return None, MSG_UNICODE_NAME
            if nxt in ("A", "Z"):
                return None, MSG_ANCHOR
            if nxt == "k" and not in_class and i + 2 < n and pattern[i + 2] == "<":
                end = pattern.find(">", i + 3)
                if end == -1:
                    return None, REGEX_INVALID
                name = pattern[i + 3:end]
                if not _group_name_ok(name):
                    return None, REGEX_INVALID
                out.append(f"(?P={name})")
                i = end + 1
                seen_content = True
                continue
            out.append(pattern[i:i + 2])
            i += 2
            seen_content = True
            continue
        if in_class:
            if c == "]":
                in_class = False
            out.append(c)
            i += 1
            continue
        if c == "[":
            in_class = True
            out.append(c)
            i += 1
            if i < n and pattern[i] == "^":
                out.append("^")
                i += 1
            if i < n and pattern[i] == "]":
                out.append("]")
                i += 1
            seen_content = True
            continue
        if c == "(":
            if i + 1 < n and pattern[i + 1] == "?":
                if i + 2 >= n:
                    return None, REGEX_INVALID
                k = pattern[i + 2]
                if k in (":", "=", "!"):
                    out.append(pattern[i:i + 3])
                    i += 3
                    seen_content = True
                    continue
                if k == "<":
                    if i + 3 < n and pattern[i + 3] in ("=", "!"):
                        return None, MSG_LOOKBEHIND
                    end = pattern.find(">", i + 3)
                    if end == -1:
                        return None, REGEX_INVALID
                    name = pattern[i + 3:end]
                    if not _group_name_ok(name):
                        return None, REGEX_INVALID
                    out.append(f"(?P<{name}>")
                    i = end + 1
                    seen_content = True
                    continue
                if k == "P":
                    if i + 3 < n and pattern[i + 3] == "<":
                        end = pattern.find(">", i + 4)
                        if end == -1:
                            return None, REGEX_INVALID
                        name = pattern[i + 4:end]
                        if not _group_name_ok(name):
                            return None, REGEX_INVALID
                        out.append(f"(?P<{name}>")
                        i = end + 1
                        seen_content = True
                        continue
                    if i + 3 < n and pattern[i + 3] == "=":
                        end = pattern.find(")", i + 4)
                        if end == -1:
                            return None, REGEX_INVALID
                        name = pattern[i + 4:end]
                        if not _group_name_ok(name):
                            return None, REGEX_INVALID
                        out.append(f"(?P={name})")
                        i = end + 1
                        seen_content = True
                        continue
                    return None, REGEX_INVALID
                if k == ">":
                    return None, MSG_ATOMIC
                if k == "#":
                    return None, MSG_COMMENT
                if k == "(":
                    return None, MSG_CONDITIONAL
                if k.isalpha():
                    j = i + 2
                    flags_chars = ""
                    while j < n and pattern[j].isalpha():
                        flags_chars += pattern[j]
                        j += 1
                    for ch in flags_chars:
                        if ch not in "ims":
                            return None, _flag_error(ch)
                    if seen_content:
                        return None, MSG_FLAG_LATE
                    if j < n and pattern[j] == ":":
                        return None, MSG_FLAG_GROUP
                    if j < n and pattern[j] == ")":
                        out.append(pattern[i:j + 1])
                        i = j + 1
                        seen_content = True
                        continue
                    return None, REGEX_INVALID
                return None, REGEX_INVALID
            out.append(c)
            i += 1
            seen_content = True
            continue
        if c == "$":
            # Python 的 $ 会在末尾换行之前提前匹配；\Z 才是严格的字符串结尾（与 JS 的 $ 一致）
            out.append("\\Z")
            i += 1
            seen_content = True
            continue
        if c in "*+?":
            if i + 1 < n and pattern[i + 1] == "+":
                return None, MSG_POSSESSIVE
            out.append(c)
            i += 1
            seen_content = True
            continue
        if c == "}":
            if i + 1 < n and pattern[i + 1] == "+":
                return None, MSG_POSSESSIVE
            out.append(c)
            i += 1
            seen_content = True
            continue
        out.append(c)
        i += 1
        seen_content = True
    if in_class:
        return None, REGEX_INVALID
    return "".join(out), None