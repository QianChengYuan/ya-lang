"""语言服务器：纯 Python 标准库实现的 LSP（JSON-RPC 2.0 over stdio）。

支持能力：
- 实时诊断 `textDocument/publishDiagnostics`：编译期中文报错（错误码 + 说明 + 修改提示）；
- 悬停提示 `textDocument/hover`：变量、参数、函数、方法、构造器、类型与记录字段的签名和类型；
- 跳转定义 `textDocument/definition`：跳到变量、函数、方法、类型、构造器或记录字段的声明位置；
- 自动补全 `textDocument/completion`：关键字、内建函数、当前文件符号、模块成员与类型成员方法；
- 快速修复 `textDocument/codeAction`、参数签名 `textDocument/signatureHelp`；
- 查找引用 `textDocument/references`、重命名 `textDocument/prepareRename` + `textDocument/rename`；
- 文档符号 `textDocument/documentSymbol`：函数、类型、接口、实现、枚举分支、记录字段与模块级变量；
- 整篇格式化 `textDocument/formatting`：复用 `ya fmt` 的 `format_source`，编辑器可「保存即格式化」。

特点：
- 不依赖第三方包；未保存的编辑器内容通过 `Session(source_overrides=...)` 编译，不改磁盘文件；
- 诊断文本来自与 `ya check` 相同的诊断结构，提示文案保持一致；
- 成员方法签名直接取自 `check.py` 的方法表，LSP 不会与类型检查器给出的方法集合脱节；
- 引用/重命名优先按符号身份匹配；跨模块、跨会话的模块级符号按「声明模块 + 种类 + 名字 + 所属类型」匹配。
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from . import __version__
from . import nodes as N
from .check import (
    LIST_METHODS as CHECK_LIST_METHODS,
    MAP_METHODS as CHECK_MAP_METHODS,
    METHODS as CHECK_MEMBER_METHODS,
    OPTION_METHODS as CHECK_OPTION_METHODS,
    RESULT_METHODS as CHECK_RESULT_METHODS,
    SET_METHODS as CHECK_SET_METHODS,
)
from .diagnostics import CompileError, Span
from .fmt import format_source
from .lex import tokenize
from .modules import Session, builtin_impl_type
from .parse import parse
from .types import human

KEYWORDS = [
    "fn", "let", "var", "if", "else", "match", "for", "in", "while", "return",
    "break", "continue", "type", "use", "pub", "true", "false", "and", "or", "not",
    "trait", "impl", "Some", "None", "Ok", "Err",
]

BUILTIN_SIGNATURES: dict[str, tuple[str, list[str]]] = {
    "print": ("print(value, ...)", ["value（任意类型的可打印值）"]),
    "print_err": ("print_err(value, ...)", ["value（任意类型的可打印值）"]),
    "input": ("input() -> String", []),
    "read_file": ("read_file(path: String) -> Result<String, String>", ["path: String"]),
    "write_file": ("write_file(path: String, content: String) -> Result<Bool, String>", ["path: String", "content: String"]),
    "append_file": ("append_file(path: String, content: String) -> Result<Bool, String>", ["path: String", "content: String"]),
    "env_get": ("env_get(name: String) -> Option<String>", ["name: String"]),
    "exit": ("exit(code: Int) -> Never", ["code: Int"]),
    "join_text": ("join_text(parts: List<String>, sep: String) -> String", ["parts: List<String>", "sep: String"]),
    "random": ("random() -> Float", []),
    "abort": ("abort(message: String) -> Never", ["message: String"]),
    "panic": ("panic(message: String) -> Never", ["message: String"]),
    "command_args": ("command_args() -> List<String>", []),
    "time_now": ("time_now() -> Int", []),
    "time_now_ms": ("time_now_ms() -> Int", []),
    "from_code_point": ("from_code_point(code: Int) -> Option<String>", ["code: Int"]),
    "regex_matches": ("regex_matches(text: String, pattern: String) -> Result<Bool, String>", ["text: String", "pattern: String"]),
    "regex_find_all": ("regex_find_all(text: String, pattern: String) -> Result<List<String>, String>", ["text: String", "pattern: String"]),
    "regex_replace": ("regex_replace(text: String, pattern: String, replacement: String) -> Result<String, String>", ["text: String", "pattern: String", "replacement: String"]),
    "regex_split": ("regex_split(text: String, pattern: String) -> Result<List<String>, String>", ["text: String", "pattern: String"]),
    "HashMap": ("HashMap() -> HashMap<K, V>", []),
    "HashSet": ("HashSet() -> HashSet<T>", []),
}

BUILTIN_DOCS = {
    "print": "print(...) — 打印内容到标准输出",
    "print_err": "print_err(...) — 打印内容到标准错误（诊断、日志用）",
    "input": "input() -> String — 读取一行标准输入",
    "read_file": "read_file(path: String) -> Result<String, String> — 读取文本文件",
    "write_file": "write_file(path: String, content: String) -> Result<Bool, String> — 覆盖写入文本文件",
    "append_file": "append_file(path: String, content: String) -> Result<Bool, String> — 追加写入文本文件",
    "env_get": "env_get(name: String) -> Option<String> — 读取环境变量，没有则为 None",
    "exit": "exit(code: Int) -> Never — 立即结束程序，退出码取低 8 位",
    "join_text": "join_text(parts: List<String>, sep: String) -> String — 一次性拼接文本列表（O(n)，text.join 的底层实现）",
    "random": "random() -> Float — 生成 0 到 1 之间的随机小数",
    "abort": "abort(message: String) -> Never — 立即终止并报告断言/失败信息",
    "panic": "panic(message: String) -> Never — 立即终止并报告运行期错误信息",
    "command_args": "command_args() -> List<String> — 命令行参数（ya run -- 参数... 透传）",
    "time_now": "time_now() -> Int — 当前时间戳（秒）",
    "time_now_ms": "time_now_ms() -> Int — 当前时间戳（毫秒）",
    "from_code_point": "from_code_point(code: Int) -> Option<String> — 按码点生成单字符文本",
    "regex_matches": "regex_matches(text, pattern) -> Result<Bool, String> — 整段是否匹配",
    "regex_find_all": "regex_find_all(text, pattern) -> Result<List<String>, String> — 找出全部匹配片段",
    "regex_replace": "regex_replace(text, pattern, replacement) -> Result<String, String> — 按正则替换（替换文本按字面量处理）",
    "regex_split": "regex_split(text, pattern) -> Result<List<String>, String> — 按正则切分",
    "HashMap": "HashMap() — 创建空映射（键限 Int/Float/Bool/String）",
    "HashSet": "HashSet() — 创建空集合（元素限 Int/Float/Bool/String）",
}

METHOD_NOTES: dict[str, str] = {
    "len": "长度",
    "at": "取第 index 个字符",
    "slice": "切片 [start, end)",
    "find": "查找子文本位置",
    "contains": "是否包含",
    "starts_with": "是否以某文本开头",
    "ends_with": "是否以某文本结尾",
    "replace": "替换文本",
    "split": "按分隔符切分",
    "trim": "去掉首尾空白",
    "to_int": "转成整数",
    "to_float": "转成小数",
    "to_string": "转成文本",
    "try_to_int": "转成整数，失败返回 None",
    "try_to_float": "转成小数，失败返回 None",
    "try_at": "按下标取字符，越界返回 None",
    "get": "取值",
    "push": "末尾追加一个元素",
    "set": "原位替换指定位置的元素",
    "remove_at": "移除并返回指定位置的元素",
    "try_get": "安全按下标取值，越界返回 None",
    "sort": "升序排序，返回新列表（仅 Int/Float/String）",
    "sort_by": "按比较函数稳定排序，返回新列表",
    "is_empty": "是否为空",
    "contains_key": "是否包含该键",
    "insert": "插入",
    "remove": "移除",
    "keys": "所有键（按插入顺序）",
    "values": "所有值（按插入顺序）",
    "clear": "清空",
    "is_some": "是否为 Some",
    "is_none": "是否为 None",
    "is_ok": "是否为 Ok",
    "is_err": "是否为 Err",
    "unwrap_or": "失败时改用默认值",
    "ok": "Ok 时取出值",
    "err": "Err 时取出错误",
    "ok_or": "把选项转成结果",
    "map_err": "只转换错误值",
}

# 各方法表里的参数名（check.py 只记录参数类型，这里补上可读的名字）
MEMBER_PARAM_NAMES = {
    "at": ["index"], "slice": ["start", "end"], "find": ["target"], "contains": ["target"],
    "starts_with": ["prefix"], "ends_with": ["suffix"], "replace": ["from", "to"],
    "split": ["sep"], "try_at": ["index"],
}
LIST_PARAM_NAMES = {
    "get": ["index"], "push": ["value"], "set": ["index", "value"],
    "remove_at": ["index"], "contains": ["value"], "try_get": ["index"], "sort_by": ["cmp"],
}
MAP_PARAM_NAMES = {"get": ["key"], "contains_key": ["key"], "insert": ["key", "value"], "remove": ["key"]}
SET_PARAM_NAMES = {"contains": ["value"], "insert": ["value"], "remove": ["value"]}
OPTION_PARAM_NAMES = {"unwrap_or": ["default"], "ok_or": ["err"]}
RESULT_PARAM_NAMES = {"unwrap_or": ["default"], "map_err": ["f"]}


def _split_generic(ty: str) -> tuple[str, list[str]]:
    """把 'Box<Int, String>' 拆成 ('Box', ['Int', 'String'])；不是泛型时参数为空。"""
    if "<" not in ty or not ty.endswith(">"):
        return ty, []
    base, rest = ty.split("<", 1)
    inner = rest[:-1]
    args: list[str] = []
    depth = 0
    cur = ""
    for ch in inner:
        if ch in "(<":
            depth += 1
            cur += ch
        elif ch in ")>":
            depth -= 1
            cur += ch
        elif ch == "," and depth == 0:
            args.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        args.append(cur.strip())
    return base.strip(), args


def _fill_placeholders(text: str, mapping: dict[str, str]) -> str:
    for key, value in mapping.items():
        text = text.replace(key, value)
    return text


def _method_detail(name: str, params: list[str], ret: str) -> str:
    sig = f"{name}({', '.join(params)})" if params else f"{name}()"
    detail = f"{sig} -> {ret}"
    note = METHOD_NOTES.get(name)
    return f"{detail} · {note}" if note else detail


def _render_methods(
    table: dict[str, tuple[list[str], str]],
    mapping: dict[str, str],
    param_names: dict[str, list[str]],
) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for m_name, (params, ret) in table.items():
        names = param_names.get(m_name) or []
        rendered: list[str] = []
        for idx, p in enumerate(params):
            ty_text = _fill_placeholders(p, mapping)
            rendered.append(f"{names[idx]}: {ty_text}" if idx < len(names) else ty_text)
        out.append((m_name, _method_detail(m_name, rendered, _fill_placeholders(ret, mapping))))
    return out


def _builtin_member_methods(ty: str) -> list[tuple[str, str]]:
    """按类型字符串给出内建类型的成员方法；签名与 check.py 的方法表保持一致。"""
    if not ty:
        return []
    base, args = _split_generic(ty)
    name = base.rpartition(".")[2]
    if name in CHECK_MEMBER_METHODS:
        return _render_methods(CHECK_MEMBER_METHODS[name], {}, MEMBER_PARAM_NAMES)
    if name == "List":
        elem = args[0] if args else "元素"
        out = _render_methods(CHECK_LIST_METHODS, {"$ELEM": elem}, LIST_PARAM_NAMES)
        out.append(("sort", _method_detail("sort", [], f"List<{elem}>")))
        out.append(("sort_by", _method_detail(
            "sort_by", [f"cmp: fn({elem}, {elem}) -> Int"], f"List<{elem}>")))
        return out
    if name == "HashMap":
        k = args[0] if len(args) > 0 else "K"
        v = args[1] if len(args) > 1 else "V"
        return _render_methods(CHECK_MAP_METHODS, {"$K": k, "$V": v}, MAP_PARAM_NAMES)
    if name == "HashSet":
        t = args[0] if args else "T"
        return _render_methods(CHECK_SET_METHODS, {"$T": t}, SET_PARAM_NAMES)
    if name == "Option":
        t = args[0] if args else "T"
        out = _render_methods(CHECK_OPTION_METHODS, {"$T": t, "$E": "E"}, OPTION_PARAM_NAMES)
        return [item for item in out if item[0] != "ok_or"] + [
            ("ok_or", _method_detail("ok_or", ["err: E"], f"Result<{t}, E>")),
        ]
    if name == "Result":
        t = args[0] if len(args) > 0 else "T"
        e = args[1] if len(args) > 1 else "E"
        out = _render_methods(CHECK_RESULT_METHODS, {"$T": t, "$E": e}, RESULT_PARAM_NAMES)
        return out + [("map_err", _method_detail("map_err", [f"f: fn({e}) -> F"], f"Result<{t}, F>"))]
    return []


def uri_to_path(uri: str) -> Path:
    parsed = urlparse(uri)
    raw = unquote(parsed.path)
    if re.match(r"^/[A-Za-z]:", raw):  # Windows 盘符路径 /D:/...
        raw = raw[1:]
    return Path(raw)


def path_to_uri(path: Path) -> str:
    return path.resolve().as_uri()


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def _utf16_to_index(line_text: str, char0: int) -> int:
    """把 LSP 的 UTF-16 character 偏移换算成该行的码点下标。"""
    units = 0
    for idx, ch in enumerate(line_text):
        if units >= char0:
            return idx
        units += _utf16_len(ch)
    return len(line_text)


def to_lsp_range(span: Span, source: str) -> dict[str, Any]:
    """把 1-based 码点列号的 Span 转成 LSP 0-based UTF-16 坐标 Range。"""
    lines = source.split("\n")
    line_idx = max(0, span.line - 1)
    text_line = lines[line_idx] if line_idx < len(lines) else ""
    c0 = min(max(0, span.column - 1), len(text_line))
    c1 = min(c0 + max(1, span.length), len(text_line))
    u0 = _utf16_len(text_line[:c0])
    u1 = max(u0 + 1, _utf16_len(text_line[:c1]))
    return {
        "start": {"line": line_idx, "character": u0},
        "end": {"line": line_idx, "character": u1},
    }


def _pos_in_range(line0: int, char0: int, rng: dict[str, Any]) -> bool:
    s, e = rng["start"], rng["end"]
    start = (s["line"], s["character"])
    end = (e["line"], e["character"])
    return start <= (line0, char0) <= end


def _lsp_pos(lines: list[str], line: int, column: int) -> dict[str, Any]:
    """1-based 码点行列 → LSP 0-based UTF-16 位置。"""
    text = lines[line - 1] if 0 < line <= len(lines) else ""
    return {"line": max(0, line - 1), "character": _utf16_len(text[:max(0, column - 1)])}


def _range_from_offsets(source: str, start_off: int, end_off: int) -> dict[str, Any]:
    """源码绝对偏移区间 → LSP Range（可跨行）。"""
    lines = source.split("\n")
    s_line, s_col = _offset_to_pos(source, start_off)
    e_line, e_col = _offset_to_pos(source, end_off)
    return {"start": _lsp_pos(lines, s_line, s_col), "end": _lsp_pos(lines, e_line, e_col)}


def _union_range(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """取两个 Range 的并集（保证 range 包含 selectionRange）。"""
    def key(pos: dict[str, Any]) -> tuple[int, int]:
        return (pos["line"], pos["character"])

    start = a["start"] if key(a["start"]) <= key(b["start"]) else b["start"]
    end = a["end"] if key(a["end"]) >= key(b["end"]) else b["end"]
    return {"start": dict(start), "end": dict(end)}


def _iter_nodes(root: Any) -> list[N.Node]:
    found: list[N.Node] = []
    seen: set[int] = set()

    def visit(val: Any) -> None:
        if val is None or isinstance(val, (str, int, float, bool, Span)):
            return
        oid = id(val)
        if oid in seen:
            return
        seen.add(oid)
        if isinstance(val, N.Node):
            found.append(val)
        if isinstance(val, (list, tuple)):
            for item in val:
                visit(item)
            return
        if hasattr(val, "__dataclass_fields__") and not isinstance(val, type):
            for f in getattr(val, "__dataclass_fields__", {}).values():
                if f.name in ("module", "sym", "type_info"):
                    continue
                try:
                    visit(getattr(val, f.name, None))
                except Exception:
                    continue

    visit(root)
    return found


def _node_span(node: N.Node) -> Span:
    ns = getattr(node, "name_span", None)
    return ns if isinstance(ns, Span) else node.span


_PATH_KEY_CACHE: dict[str, str] = {}


def _path_key(path: Any) -> str:
    """比较模块路径时用的规范化键（解析短路径/软链接，忽略大小写差异）。"""
    raw = str(path)
    cached = _PATH_KEY_CACHE.get(raw)
    if cached is not None:
        return cached
    try:
        key = os.path.normcase(str(Path(raw).resolve()))
    except Exception:
        try:
            key = os.path.normcase(os.path.abspath(raw))
        except Exception:
            key = raw
    if len(_PATH_KEY_CACHE) < 4096:
        _PATH_KEY_CACHE[raw] = key
    return key


def _pos_to_offset(source: str, line: int, column: int) -> int:
    """1-based 行列（码点）→ 源码绝对偏移。"""
    idx = 0
    cur = 1
    while cur < line:
        nl = source.find("\n", idx)
        if nl < 0:
            return len(source)
        idx = nl + 1
        cur += 1
    return min(len(source), idx + max(0, column - 1))


def _offset_to_pos(source: str, offset: int) -> tuple[int, int]:
    """源码绝对偏移 → 1-based 行列（码点）。"""
    offset = max(0, min(len(source), offset))
    line = source.count("\n", 0, offset) + 1
    last_nl = source.rfind("\n", 0, offset)
    return line, offset - (last_nl + 1) + 1


def _text_at(source: str, span: Span | None) -> str:
    if not isinstance(span, Span):
        return ""
    lines = source.split("\n")
    if span.line - 1 >= len(lines) or span.line < 1:
        return ""
    line = lines[span.line - 1]
    c0 = max(0, span.column - 1)
    return line[c0:c0 + max(0, span.length)]


def _resolve_ctor_pattern(node: Any, ctx: dict[str, Any], module: Any) -> tuple[Any, Any] | None:
    """解析模式里的构造器名：返回 (所属 TypeInfo, 分支节点)。"""
    name = getattr(node, "name", "")
    cands: list[tuple[Any, Any]] = []
    for ti in _visible_enums(module):
        v = ti.variant(name)
        if v is not None:
            cands.append((ti, v))
    if not cands:
        return None
    scrut = ctx.get("scrutinee_ty")
    if scrut:
        ti = _resolve_type_info(module, scrut)
        for cand_ti, v in cands:
            if cand_ti is ti:
                return cand_ti, v
    return cands[0] if len(cands) == 1 else None


def _pattern_child_types(node: Any, ctx: dict[str, Any], module: Any) -> list[tuple[Any, str]]:
    """模式里各子模式及其字段类型：(子模式, 类型名)，用于解析嵌套构造器。"""
    out: list[tuple[Any, str]] = []
    if isinstance(node, N.CtorPattern):
        resolved = _resolve_ctor_pattern(node, ctx, module)
        if resolved is None:
            return out
        _owner, variant = resolved
        for arg, field in zip(node.args, getattr(variant, "fields", []) or []):
            ftype = field[2] if isinstance(field, (list, tuple)) and len(field) >= 3 else None
            if isinstance(ftype, str) and ftype:
                out.append((arg, ftype))
    elif isinstance(node, N.RecordPattern):
        ti = getattr(node, "type_info", None)
        if ti is None:
            return out
        ftypes = {f[0]: f[2] for f in getattr(ti, "fields", []) or [] if len(f) >= 3}
        for fname, _fspan, sub in node.fields:
            ftype = ftypes.get(fname)
            if ftype:
                out.append((sub, ftype))
    elif isinstance(node, N.ListPattern):
        scrut = ctx.get("scrutinee_ty")
        if isinstance(scrut, str) and scrut.startswith("List<") and scrut.endswith(">"):
            elem = scrut[len("List<"):-1].strip()
            if elem:
                out.extend((item, elem) for item in node.items)
    return out


def _iter_nodes_ctx(root: Any, module: Any = None) -> list[tuple[Any, dict[str, Any]]]:
    """遍历语法树并附带上下文：模式节点能拿到被匹配值的类型（用于解析模式里的构造器）。

    传入 module 时，嵌套模式还会按外层字段类型继续细化上下文。
    """
    out: list[tuple[Any, dict[str, Any]]] = []
    seen: set[int] = set()

    def visit(val: Any, ctx: dict[str, Any]) -> None:
        if val is None or isinstance(val, (str, int, float, bool, Span)):
            return
        oid = id(val)
        if oid in seen:
            return
        seen.add(oid)
        if isinstance(val, (list, tuple)):
            for item in val:
                visit(item, ctx)
            return
        if not hasattr(val, "__dataclass_fields__") or isinstance(val, type):
            return
        if isinstance(val, N.Node):
            out.append((val, ctx))
        inner = ctx
        if isinstance(val, N.MatchExpr):
            inner = {**ctx, "scrutinee_ty": getattr(val.scrutinee, "ty", None)}
        elif isinstance(val, N.LetDestructure):
            inner = {**ctx, "scrutinee_ty": getattr(val.value, "ty", None)}
        if module is not None:
            # 嵌套模式：先按字段类型给子模式正确的上下文（后面的通用遍历会跳过已访问节点）
            for sub, sub_ty in _pattern_child_types(val, inner, module):
                visit(sub, {**inner, "scrutinee_ty": sub_ty})
        for f in getattr(val, "__dataclass_fields__", {}).values():
            if f.name in ("module", "sym", "type_info"):
                continue
            try:
                visit(getattr(val, f.name, None), inner)
            except Exception:
                continue

    visit(root, {"scrutinee_ty": None})
    return out


def _candidate_spans(node: Any) -> list[Span]:
    """一个节点上「光标可以停」的名字位置：声明/引用名，以及记录、枚举字段名。"""
    out: list[Span] = []
    ns = getattr(node, "name_span", None)
    if isinstance(ns, Span):
        out.append(ns)
    elif isinstance(node, N.VarRef):
        out.append(node.span)
    for field in getattr(node, "fields", None) or []:
        if isinstance(field, (list, tuple)) and len(field) >= 2 and isinstance(field[1], Span):
            out.append(field[1])
    return out


def _resolve_type_info(module: Any, ty: str | None) -> Any | None:
    """把类型字符串（可带模块限定与泛型实参）解析成本会话里的 TypeInfo。"""
    if not ty or module is None:
        return None
    base, _args = _split_generic(ty)
    qualifier, _, name = base.rpartition(".")
    if qualifier:
        imp = module.imports.get(qualifier)
        if imp is None:
            return None
        ti = imp.types.get(name)
        return ti if ti is not None and ti.pub else None
    ti = module.types.get(name)
    if ti is not None:
        return ti
    return None


def _visible_enums(module: Any) -> list[Any]:
    """当前模块里能直接写构造器名的枚举（本模块 + 导入模块的公开枚举）。"""
    out: list[Any] = []
    if module is None:
        return out
    for ti in module.types.values():
        if ti.kind == "enum":
            out.append(ti)
    for imp in module.imports.values():
        for ti in imp.types.values():
            if ti.kind == "enum" and ti.pub:
                out.append(ti)
    return out


def _skip_string(source: str, i: int) -> int:
    """从开头的引号处跳过整个字符串字面量（含 `{...}` 插值），返回结尾后的偏移。"""
    n = len(source)
    i += 1
    while i < n:
        ch = source[i]
        if ch == "\\":
            i += 2
            continue
        if ch == '"':
            return i + 1
        if ch == "\n":
            return i  # 未闭合的字符串：到行尾为止
        if ch == "{":
            depth = 1
            i += 1
            while i < n and depth > 0:
                c = source[i]
                if c == '"':
                    i = _skip_string(source, i)
                    continue
                if c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                i += 1
            continue
        i += 1
    return n


class _RequestError(Exception):
    """需要按 JSON-RPC 错误码返回给客户端的请求错误。"""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class _Target:
    """引用查找/重命名的目标符号。"""

    kind: str                       # let / var / param / fn / type / ctor / method
    name: str
    sym: Any = None                 # 同一会话内按身份匹配
    type_info: Any = None           # ctor/method 的所属类型；type 目标本身就是 TypeInfo
    decl_module: Any = None         # 声明所在 Module
    owner_name: str = ""            # ctor/method 所属类型名
    owner_kind: str = ""            # 所属类型种类（enum / record / trait）
    type_pub: bool = True
    renameable: bool = True


_DECL_NODE_TYPES = (
    N.VarDecl, N.Param, N.FnDecl, N.TypeDecl, N.TraitDecl, N.TraitMethod, N.BindPattern, N.Variant,
)


def _fn_signature(sym: Any, name: str) -> str:
    decl = sym.decl
    params: list[str] = []
    if isinstance(decl, (N.FnDecl, N.TraitMethod)):
        for p in decl.params:
            if p.name == "self":
                params.append("self")  # self 的类型在 impl/trait 里记法不一，签名里不重复写
            else:
                params.append(f"{p.name}: {human(p.type_name)}")
        ret = human(decl.ret) if decl.ret else decl.ret
    else:
        types = getattr(sym, "params", []) or []
        params = list(types)
        ret = getattr(sym, "ty", None)
    sig = f"fn {name}({', '.join(params)})"
    if ret and ret != "Void":
        sig += f" -> {ret}"
    return sig


def _hover_text(node: N.Node) -> str | None:
    sym = getattr(node, "sym", None)
    if sym is not None:
        if sym.kind in ("let", "var", "param"):
            label = {"let": "let（不可变绑定）", "var": "var（可变绑定）", "param": "函数参数"}[sym.kind]
            ty = sym.ty or getattr(node, "ty", None) or "待推导类型"
            return f"```ya\n{sym.name}: {ty}\n```\n{label}"
        if sym.kind == "fn":
            sig = _fn_signature(sym, sym.name)
            doc = BUILTIN_DOCS.get(sym.name, "")
            extra = f"\n\n{doc}" if doc else ""
            return f"```ya\n{sig}\n```{extra}"
        if sym.kind == "method":
            sig = _fn_signature(sym, sym.name)
            owner = getattr(sym, "owner", None)
            owner_name = getattr(owner, "name", "")
            where = f"{owner_name} 的方法" if owner_name else "方法"
            return f"```ya\n{sig}\n```\n{where}"
        if sym.kind == "ctor":
            params = ", ".join(sym.params or [])
            return f"```ya\n{sym.name}({params}) -> {sym.ty}\n```\n枚举构造器"
        if sym.kind == "type":
            info = sym.decl
            if hasattr(info, "variants") and getattr(info, "variants"):
                names = " | ".join(v.name for v in info.variants)
                return f"```ya\ntype {sym.name} = {names}\n```\n枚举类型"
            if hasattr(info, "fields") and getattr(info, "fields"):
                fs = ", ".join(f"{n}: {t}" for n, _, t, _ in info.fields)
                return f"```ya\ntype {sym.name} = {{ {fs} }}\n```\n记录类型"
            return f"```ya\ntype {sym.name}\n```"
        if sym.kind == "builtin":
            doc = BUILTIN_DOCS.get(sym.name, sym.name)
            return f"```ya\n{doc}\n```" if "`" not in doc else doc

    ty = getattr(node, "ty", None)
    if isinstance(ty, str) and ty and ty != "Void":
        if isinstance(node, N.MethodCall):
            return f"```ya\n方法 {node.name}\n返回类型：{ty}\n```"
        return f"类型：`{ty}`"
    if isinstance(node, N.FieldAccess) and ty:
        return f"字段 `{node.name}`，类型：`{ty}`"
    return None


class YLanguageServer:
    """协议处理核心；io 写入通过回调注入，便于测试与 stdio 驱动。"""

    def __init__(self, notify: Any) -> None:
        self.notify = notify  # notify(method: str, params: dict) -> None
        self.docs: dict[str, dict[str, Any]] = {}
        self.compiled: dict[str, tuple[Session, N.Program]] = {}
        self.last_good: dict[str, tuple[Session, N.Program]] = {}
        self.diags: dict[str, list[tuple[Any, str]]] = {}
        self.last_diag_uris: set[str] = set()
        # 按（路径, 文本）缓存的编译结果：同一份文本重复分析时复用同一个 Session，
        # 这样引用/重命名才能按符号身份匹配局部变量。
        self._text_sessions: dict[tuple[str, str], Session] = {}
        self.shutdown_requested = False
        self.exit_code: int | None = None

    # ---- 生命周期与消息入口 ----

    def handle(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method")
        msg_id = msg.get("id")
        params = msg.get("params") or {}
        if method == "exit":
            self.exit_code = 0 if self.shutdown_requested else 1
            return None

        result: Any = None
        try:
            if method == "initialize":
                result = self._initialize(params)
            elif method in ("initialized", "$/cancelRequest", "window/workDoneProgress/cancel"):
                pass
            elif method == "shutdown":
                self.shutdown_requested = True
                result = None
            elif method == "textDocument/didOpen":
                self._did_open(params)
            elif method == "textDocument/didChange":
                self._did_change(params)
            elif method == "textDocument/didSave":
                uri = params.get("textDocument", {}).get("uri")
                if uri and uri in self.docs:
                    self._check_and_publish(uri)
            elif method == "textDocument/didClose":
                uri = params.get("textDocument", {}).get("uri")
                self.docs.pop(uri, None)
                self.compiled.pop(uri, None)
                self.last_good.pop(uri, None)
                self.notify("textDocument/publishDiagnostics", {"uri": uri, "diagnostics": []})
            elif method == "textDocument/hover":
                result = self._hover(params)
            elif method == "textDocument/definition":
                result = self._definition(params)
            elif method == "textDocument/completion":
                result = self._completion(params)
            elif method == "textDocument/codeAction":
                result = self._code_action(params)
            elif method == "textDocument/signatureHelp":
                result = self._signature_help(params)
            elif method == "textDocument/references":
                result = self._references(params)
            elif method == "textDocument/prepareRename":
                result = self._prepare_rename(params)
            elif method == "textDocument/rename":
                result = self._rename(params)
            elif method == "textDocument/documentSymbol":
                result = self._document_symbol(params)
            elif method == "textDocument/formatting":
                result = self._formatting(params)
            else:
                if msg_id is not None:
                    return {
                        "jsonrpc": "2.0", "id": msg_id,
                        "error": {"code": -32601, "message": f"不支持的方法：{method}"},
                    }
        except _RequestError as exc:
            if msg_id is not None:
                return {
                    "jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": exc.code, "message": exc.message},
                }
            return None
        except Exception as exc:  # 保证单个请求失败不会杀死整个语言服务器
            import traceback
            traceback.print_exc(file=sys.stderr)
            sys.stderr.flush()
            if msg_id is not None:
                return {
                    "jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32603, "message": f"内部错误：{exc}"},
                }

        if msg_id is not None:
            return {"jsonrpc": "2.0", "id": msg_id, "result": result}
        return None

    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "capabilities": {
                "textDocumentSync": 1,  # 全量同步
                "hoverProvider": True,
                "definitionProvider": True,
                "completionProvider": {"triggerCharacters": ["."]},
                "codeActionProvider": True,
                "signatureHelpProvider": {"triggerCharacters": ["(", ","]},
                "referencesProvider": True,
                "renameProvider": {"prepareProvider": True},
                "documentSymbolProvider": True,
                "documentFormattingProvider": True,
            },
            "serverInfo": {"name": "ya-lsp", "version": __version__},
        }

    # ---- 文档同步与诊断 ----

    def _did_open(self, params: dict[str, Any]) -> None:
        td = params.get("textDocument", {})
        uri = td.get("uri", "")
        self.docs[uri] = {
            "text": td.get("text", ""),
            "version": td.get("version", 0),
        }
        self._check_and_publish(uri)

    def _did_change(self, params: dict[str, Any]) -> None:
        td = params.get("textDocument", {})
        uri = td.get("uri", "")
        if uri not in self.docs:
            return
        changes = params.get("contentChanges") or []
        if changes:
            # textDocumentSync=1 全量同步：取最后一个完整文本（兼容逐次全量列表）
            self.docs[uri]["text"] = changes[-1].get("text", "")
        self.docs[uri]["version"] = td.get("version", self.docs[uri]["version"])
        self._check_and_publish(uri)

    def _check_and_publish(self, uri: str) -> None:
        path = uri_to_path(uri)
        text = self.docs[uri]["text"]
        # 清除上一轮发布的全部诊断位置与对应的原始诊断对象
        for old_uri in self.last_diag_uris:
            if old_uri != uri:
                self.notify("textDocument/publishDiagnostics", {"uri": old_uri, "diagnostics": []})
            self.diags.pop(old_uri, None)
        self.last_diag_uris.clear()

        grouped: dict[str, list[dict[str, Any]]] = {}
        grouped_diags: dict[str, list[tuple[Any, str]]] = {}
        try:
            session = Session(path, source_overrides={path: text})
            module = session.compile()
            self.compiled[uri] = (session, module.program)
            self.last_good[uri] = (session, module.program)
            self.diags[uri] = []
        except CompileError as err:
            self.compiled.pop(uri, None)
            # 为已加载但报错模块建立 path → source 索引，尽量把跨模块诊断放到正确文件上
            for diag in err.diagnostics:
                target_uri = uri
                target_src = text
                for mod_path, mod_src in self._guess_sources(path, text, err):
                    if (diag.path and diag.path == Path(mod_path).name and diag.source == mod_src) or (
                        diag.source and diag.source == mod_src and Path(mod_path).name == diag.path
                    ):
                        # 属于当前打开文档的诊断必须回指客户端传入的原始 uri 字符串，
                        # 不能调用 resolve() 改变短路径名或软链接表示（Windows 8.3 短名 / macOS /var）。
                        target_uri = uri
                        target_src = mod_src
                        break
                message = diag.message
                if diag.hint:
                    message += f"\n提示：{diag.hint}"
                item = {
                    "range": to_lsp_range(diag.span, target_src),
                    "severity": 1,
                    "code": diag.code,
                    "source": "ya",
                    "message": message,
                }
                grouped.setdefault(target_uri, []).append(item)
                grouped_diags.setdefault(target_uri, []).append((diag, target_src))

        for target_uri in set(grouped) or {uri}:
            # 若只涉及当前文档，强制使用客户端原始 uri（保持与 docs 字典键一致）
            out_uri = uri if target_uri == uri or len(grouped) <= 1 else target_uri
            self.notify("textDocument/publishDiagnostics", {
                "uri": out_uri,
                "diagnostics": grouped.get(target_uri, []),
            })
            self.diags[out_uri] = grouped_diags.get(target_uri, [])
            self.last_diag_uris.add(out_uri)

    @staticmethod
    def _guess_sources(entry_path: Path, entry_src: str, err: CompileError) -> list[tuple[Path, str]]:
        pairs: list[tuple[Path, str]] = [(entry_path, entry_src)]
        # 诊断自带 source 字段时优先使用其原文本渲染行列
        for d in err.diagnostics:
            if d.source and d.path:
                cand = entry_path.parent / d.path
                pairs.append((cand, d.source))
        return pairs

    # ---- 位置与智能提示 ----

    def _context(self, params: dict[str, Any]) -> tuple[str, Path, str, int, int]:
        td = params.get("textDocument", {})
        uri = td.get("uri", "")
        pos = params.get("position", {})
        line0 = int(pos.get("line", 0))
        char0 = int(pos.get("character", 0))
        if uri in self.docs:
            return uri, uri_to_path(uri), self.docs[uri]["text"], line0, char0
        path = uri_to_path(uri)
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        return uri, path, text, line0, char0

    def _session_for_text(self, path: Path, source: str) -> Session | None:
        """按给定文本编译一次并缓存；编译失败返回 None。"""
        key = (_path_key(path), source)
        cached = self._text_sessions.get(key)
        if cached is not None:
            return cached
        try:
            sess = Session(path, source_overrides={path: source})
            sess.compile()
        except Exception:
            return None
        if len(self._text_sessions) > 32:
            self._text_sessions.clear()
        self._text_sessions[key] = sess
        return sess

    def _scan_sessions(self, uri: str, path: Path, source: str) -> list[Session]:
        """给出可分析的 Session：当前文本 → 当前文档快照 → 其他已打开文档的快照。"""
        sessions: list[Session] = []

        def add(sess: Any) -> None:
            if sess is not None and all(s is not sess for s in sessions):
                sessions.append(sess)

        add(self._session_for_text(path, source))
        for snap in (self.compiled.get(uri), self.last_good.get(uri)):
            if snap is not None:
                add(snap[0])
        for other_uri in list(self.compiled) + list(self.last_good):
            if other_uri == uri:
                continue
            for snap in (self.compiled.get(other_uri), self.last_good.get(other_uri)):
                if snap is not None:
                    add(snap[0])
        return sessions

    @staticmethod
    def _module_for_path(sess: Session, path: Path) -> Any | None:
        key = _path_key(path)
        for mod_path, mod in getattr(sess, "by_path", {}).items():
            if _path_key(mod_path) == key:
                return mod
        entry = getattr(sess, "entry", None)
        if entry is not None and _path_key(entry.path) == key:
            return entry
        return None

    def _uri_and_source_for_path(self, target_path: Any, uri: str, path: Path, source: str) -> tuple[str, str]:
        """声明所在文件的客户端 uri 与文本：当前文档沿用原样 uri，其他已打开文档用内存文本。"""
        key = _path_key(target_path)
        if key == _path_key(path):
            return uri, source
        for other_uri, doc in self.docs.items():
            if _path_key(uri_to_path(other_uri)) == key:
                return other_uri, doc["text"]
        try:
            text = Path(target_path).read_text(encoding="utf-8")
        except OSError:
            text = ""
        return path_to_uri(Path(target_path)), text

    _NAME_NODE_TYPES = (
        N.VarRef, N.Call, N.MethodCall, N.VarDecl, N.Param, N.FnDecl, N.TypeDecl,
        N.TraitDecl, N.TraitMethod, N.Variant, N.BindPattern, N.CtorPattern,
        N.RecordLit, N.RecordPattern, N.FieldAccess,
    )

    def _find_node_at(self, uri: str, source: str, line0: int, char0: int) -> tuple[Any, dict[str, Any], Any, Span] | None:
        """返回 (节点, 上下文, 所在模块, 命中的名字位置)；找不到返回 None。"""
        path = uri_to_path(uri)
        for sess in self._scan_sessions(uri, path, source):
            mod = self._module_for_path(sess, path)
            if mod is None:
                continue
            best: tuple[int, Any, dict[str, Any], Any, Span] | None = None
            for node, ctx in _iter_nodes_ctx(mod.program, mod):
                if not isinstance(node, self._NAME_NODE_TYPES):
                    continue
                for span in _candidate_spans(node):
                    rng = to_lsp_range(span, source)
                    if not _pos_in_range(line0, char0, rng):
                        continue
                    width = (rng["end"]["character"] - rng["start"]["character"]
                             + (rng["end"]["line"] - rng["start"]["line"]) * 1000)
                    if best is None or width < best[0]:
                        best = (width, node, ctx, mod, span)
            if best is not None:
                return best[1], best[2], best[3], best[4]
        return None

    # ---- 符号解析辅助（模式构造器、枚举分支、记录字段） ----

    @staticmethod
    def _owner_of_variant(node: Any, module: Any) -> Any | None:
        """找出枚举分支声明节点所属的 TypeInfo。"""
        for ti in list(getattr(module, "types", {}).values()):
            for v in ti.variants:
                if v is node:
                    return ti
        for imp in getattr(module, "imports", {}).values():
            for ti in imp.types.values():
                for v in ti.variants:
                    if v is node:
                        return ti
        return None

    @staticmethod
    def _ctor_target_for_pattern(node: Any, ctx: dict[str, Any], module: Any) -> tuple[Any, Any] | None:
        """解析模式里的构造器名：返回 (所属 TypeInfo, 分支节点)。"""
        return _resolve_ctor_pattern(node, ctx, module)

    @staticmethod
    def _field_decl(node: Any, module: Any, field_name: str) -> Any | None:
        """按字段名找记录类型里的字段声明条目。"""
        ti = getattr(node, "type_info", None)
        if ti is None and isinstance(node, N.TypeDecl):
            ti = getattr(module, "types", {}).get(node.name)
        if ti is None:
            return None
        for f in ti.fields:
            if f[0] == field_name:
                return f
        return None

    @staticmethod
    def _type_hover(ti: Any) -> str:
        if ti.kind == "enum":
            names = " | ".join(v.name for v in ti.variants)
            return f"```ya\ntype {ti.name} = {names}\n```\n枚举类型"
        if ti.kind == "trait":
            methods = ", ".join(ti.methods)
            return f"```ya\ntrait {ti.name} {{ {methods} }}\n```\n接口"
        if ti.fields:
            fs = ", ".join(f"{f[0]}: {f[2]}" for f in ti.fields)
            return f"```ya\ntype {ti.name} = {{ {fs} }}\n```\n记录类型"
        return f"```ya\ntype {ti.name}\n```"

    def _hover_for(self, node: Any, ctx: dict[str, Any], mod: Any, span: Span) -> str | None:
        ns = getattr(node, "name_span", None)
        if isinstance(ns, Span) and span != ns:
            # 命中的是字段名位置（记录字面量 / 记录模式 / 类型声明里的字段）
            field = self._field_decl(node, mod, _text_at(getattr(mod, "source", "") or "", span))
            if field is not None:
                return f"字段 `{field[0]}`，类型：`{field[2]}`"
        text = _hover_text(node)
        if text:
            return text
        if isinstance(node, N.CtorPattern):
            resolved = self._ctor_target_for_pattern(node, ctx, mod)
            if resolved is None:
                return None
            owner, variant = resolved
            params = ", ".join(f[2] for f in variant.fields)
            return f"```ya\n{variant.name}({params}) -> {owner.name}\n```\n枚举构造器（模式）"
        if isinstance(node, N.Variant):
            owner = self._owner_of_variant(node, mod)
            if owner is None:
                return None
            params = ", ".join(f[2] for f in node.fields)
            return f"```ya\n{node.name}({params}) -> {owner.name}\n```\n枚举构造器（声明）"
        if isinstance(node, (N.RecordLit, N.RecordPattern)):
            ti = getattr(node, "type_info", None)
            return self._type_hover(ti) if ti is not None else None
        return None

    def _annotation_hit(self, uri: str, path: Path, source: str, line0: int,
                        char0: int) -> tuple[Any, Span] | None:
        """光标停在类型注解 / 显式类型实参上时，返回 (类型信息, 名字位置)。"""
        for sess in self._scan_sessions(uri, path, source):
            mod = self._module_for_path(sess, path)
            if mod is None:
                continue
            for node, _ctx in _iter_nodes_ctx(mod.program, mod):
                for span in self._annotation_spans(node):
                    if not _pos_in_range(line0, char0, to_lsp_range(span, source)):
                        continue
                    got = self._target_from_annotation(node, span, source, mod, line0, char0)
                    if got is not None and got[0].type_info is not None:
                        return got[0].type_info, got[1]
        return None

    def _hover(self, params: dict[str, Any]) -> dict[str, Any] | None:
        uri, path, source, line0, char0 = self._context(params)
        found = self._find_node_at(uri, source, line0, char0)
        if found is None:
            hit = self._annotation_hit(uri, path, source, line0, char0)
            if hit is None:
                return None
            ti, name_span = hit
            return {
                "contents": {"kind": "markdown", "value": self._type_hover(ti)},
                "range": to_lsp_range(name_span, source),
            }
        node, ctx, mod, span = found
        text = self._hover_for(node, ctx, mod, span)
        if not text:
            return None
        return {
            "contents": {"kind": "markdown", "value": text},
            "range": to_lsp_range(span, source),
        }

    def _declaration_location(self, node: Any, ctx: dict[str, Any], mod: Any, span: Span) -> tuple[Any, Span] | None:
        """返回 (声明所在文件路径或 None, 声明位置)。"""
        sym = getattr(node, "sym", None)
        if sym is not None:
            if sym.kind == "builtin":
                return None
            decl_path: Any = None
            decl = sym.decl
            # type 符号的 decl 是 TypeInfo，再解包一层到 TypeDecl
            inner = getattr(decl, "decl", None) if not isinstance(decl, N.Node) else None
            for cand in (decl, inner):
                m = getattr(cand, "module", None)
                if m is not None and getattr(m, "path", None):
                    decl_path = Path(m.path)
                    break
            if decl_path is None and getattr(sym, "owner", None) is not None:
                owner_mod = getattr(sym.owner, "module", None)
                if owner_mod is not None and getattr(owner_mod, "path", None):
                    decl_path = Path(owner_mod.path)
            return decl_path, sym.span

        ns = getattr(node, "name_span", None)
        if isinstance(ns, Span) and span != ns:
            # 记录字面量 / 记录模式 / 类型声明里的字段名 → 跳到字段声明
            field = self._field_decl(node, mod, _text_at(getattr(mod, "source", "") or "", span))
            if field is None:
                return None
            ti = getattr(node, "type_info", None)
            if ti is None and isinstance(node, N.TypeDecl):
                ti = getattr(mod, "types", {}).get(node.name)
            tmod = getattr(ti, "module", None)
            return (Path(tmod.path) if tmod is not None and getattr(tmod, "path", None) else None), field[1]

        if isinstance(node, N.FieldAccess):
            recv_ty = getattr(node.receiver, "ty", None)
            ti = _resolve_type_info(mod, recv_ty)
            if ti is None:
                return None
            for f in ti.fields:
                if f[0] == node.name:
                    tmod = getattr(ti, "module", None)
                    return (Path(tmod.path) if tmod is not None and getattr(tmod, "path", None) else None), f[1]
            return None
        if isinstance(node, N.CtorPattern):
            resolved = self._ctor_target_for_pattern(node, ctx, mod)
            if resolved is None:
                return None
            owner, variant = resolved
            omod = getattr(owner, "module", None)
            return (Path(omod.path) if omod is not None and getattr(omod, "path", None) else None), variant.name_span
        if isinstance(node, N.Variant):
            owner = self._owner_of_variant(node, mod)
            omod = getattr(owner, "module", None) if owner is not None else None
            return (Path(omod.path) if omod is not None and getattr(omod, "path", None) else None), node.name_span
        if isinstance(node, (N.RecordLit, N.RecordPattern)):
            ti = getattr(node, "type_info", None)
            decl = getattr(ti, "decl", None) if ti is not None else None
            if decl is None:
                return None
            dmod = getattr(decl, "module", None)
            return (Path(dmod.path) if dmod is not None and getattr(dmod, "path", None) else None), decl.name_span
        return None

    def _definition(self, params: dict[str, Any]) -> dict[str, Any] | None:
        uri, path, source, line0, char0 = self._context(params)
        found = self._find_node_at(uri, source, line0, char0)
        if found is None:
            hit = self._annotation_hit(uri, path, source, line0, char0)
            if hit is None:
                return None
            ti, _name_span = hit
            decl = getattr(ti, "decl", None)
            decl_span = getattr(decl, "name_span", None)
            if not isinstance(decl_span, Span):
                return None
            tmod = getattr(ti, "module", None)
            decl_path = Path(tmod.path) if tmod is not None and getattr(tmod, "path", None) else None
            target_uri, target_src = self._uri_and_source_for_path(decl_path or path, uri, path, source)
            return {"uri": target_uri, "range": to_lsp_range(decl_span, target_src)}
        node, ctx, mod, span = found
        loc = self._declaration_location(node, ctx, mod, span)
        if loc is None:
            return None
        decl_path, decl_span = loc
        target_uri, target_src = self._uri_and_source_for_path(decl_path or path, uri, path, source)
        return {"uri": target_uri, "range": to_lsp_range(decl_span, target_src)}

    def _code_action(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        uri = params.get("textDocument", {}).get("uri", "")
        if uri not in self.docs or not self.diags.get(uri):
            return []
        source = self.docs[uri]["text"]
        lines = source.split("\n")
        req_range = params.get("range", {})
        req_start_line = int(req_range.get("start", {}).get("line", 0))
        req_end_line = int(req_range.get("end", {}).get("line", req_start_line))
        actions: list[dict[str, Any]] = []

        def edit_range(line_idx: int, c0: int, c1: int) -> dict[str, Any]:
            text_line = lines[line_idx]
            u0 = _utf16_len(text_line[:c0])
            u1 = _utf16_len(text_line[:c1])
            return {
                "start": {"line": line_idx, "character": u0},
                "end": {"line": line_idx, "character": u1},
            }

        for diag, diag_src in self.diags[uri]:
            # 非当前文档的关联模块诊断不在当前缓冲区里改字
            if diag_src != source:
                continue
            line0 = diag.span.line - 1
            if line0 > req_end_line or line0 < req_start_line:
                continue
            if diag.code == "E0403" and 0 <= line0 < len(lines):
                rest = lines[line0][max(0, diag.span.column - 1):]
                m = re.match(r"\w+", rest)
                if not m:
                    continue
                name = m.group(0)
                found: tuple[int, int, int] | None = None
                for li in range(min(line0, len(lines) - 1), -1, -1):
                    lm = re.search(r"\b(let)\s+" + re.escape(name) + r"\b", lines[li])
                    if lm:
                        found = (li, lm.start(1), lm.end(1))
                        break
                if found is not None:
                    li, c0, c1 = found
                    actions.append({
                        "title": f"把 let {name} 改成 var {name}（允许重新赋值）",
                        "kind": "quickfix",
                        "edit": {"changes": {uri: [{"range": edit_range(li, c0, c1), "newText": "var"}]}},
                    })
            elif diag.code == "E0202" and source.count("{") - source.count("}") == 1:
                last_line = len(lines) - 1
                last_col = len(lines[-1])
                new_text = "\n}" if lines[-1].strip() else "}"
                actions.append({
                    "title": "在文件末尾补上缺少的 }",
                    "kind": "quickfix",
                    "edit": {"changes": {uri: [{"range": edit_range(last_line, last_col, last_col), "newText": new_text}]}},
                })
        return actions

    @staticmethod
    def _prefix_before_cursor(line_text: str, char0: int) -> str:
        """把 LSP 的 UTF-16 character 偏移正确转成 Python 字符串前缀。"""
        units = 0
        for idx, ch in enumerate(line_text):
            next_units = units + _utf16_len(ch)
            if next_units > char0:
                return line_text[:idx]
            units = next_units
        return line_text

    def _analysis_sessions(self, uri: str, source: str, line0: int) -> list[Session]:
        """依次返回可分析的 Session：当前文本、替换未完成点号表达式后的文本、最近成功快照。"""
        path = uri_to_path(uri)
        sessions: list[Session] = []

        def try_compile(text: str) -> None:
            try:
                sess = Session(path, source_overrides={path: text})
                sess.compile()
            except CompileError:
                return
            if all(s.entry is not sess.entry for s in sessions):
                sessions.append(sess)

        try_compile(source)
        lines = source.split("\n")
        if 0 <= line0 < len(lines):
            m = re.search(r"\w+\s*\.\s*[\w]*$", lines[line0])
            if m:
                patched = list(lines)
                patched[line0] = lines[line0][:m.start()] + "0" + lines[line0][m.end():]
                try_compile("\n".join(patched))
        last = self.compiled.get(uri) or self.last_good.get(uri)
        if last is not None and all(s.entry is not last[0].entry for s in sessions):
            sessions.append(last[0])
        return sessions

    def _completion(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        uri, _path, source, line0, char0 = self._context(params)
        lines = source.split("\n")
        line_text = lines[line0] if 0 <= line0 < len(lines) else ""
        prefix = self._prefix_before_cursor(line_text, char0)
        items: dict[str, dict[str, Any]] = {}

        member_match = re.search(r"(\w+)\s*\.\s*[\w]*$", prefix)
        if member_match:
            name = member_match.group(1)
            for sess in self._analysis_sessions(uri, source, line0):
                imp = sess.entry.imports.get(name) if sess.entry is not None else None
                if imp is not None:
                    for fn_name, sym in imp.functions.items():
                        if sym.pub:
                            items[fn_name] = {"label": fn_name, "kind": 3, "detail": _fn_signature(sym, fn_name)}
                    for t_name, ti in imp.types.items():
                        if not ti.pub:
                            continue
                        items.setdefault(t_name, {"label": t_name, "kind": 7, "detail": f"type {t_name}"})
                        for v in ti.variants:
                            field_types = [f[2] for f in v.fields]
                            detail = (f"{v.name}({', '.join(field_types)})" if field_types else v.name)
                            items.setdefault(v.name, {"label": v.name, "kind": 4, "detail": detail})
                    if items:
                        return sorted(items.values(), key=lambda x: x["label"])
            ty = self._ty_of_name(uri, source, name, line0)
            for m_name, detail in self._member_methods(uri, source, ty, line0):
                items[m_name] = {"label": m_name, "kind": 2, "detail": detail}
            return sorted(items.values(), key=lambda x: x["label"])

        for kw in KEYWORDS:
            items[kw] = {"label": kw, "kind": 14, "detail": "芽语言关键字"}
        for b_name, doc in BUILTIN_DOCS.items():
            items[b_name] = {"label": b_name, "kind": 3, "detail": doc}

        for m in re.finditer(r"\b(?:fn|let|var|type)\s+([^\W\d]\w*)", source):
            word = m.group(1)
            items.setdefault(word, {"label": word, "kind": 6, "detail": "当前文件声明的名字"})

        snapshot = self.compiled.get(uri) or self.last_good.get(uri)
        if snapshot is not None:
            session, _prog = snapshot
            entry = session.entry
            if entry is not None:
                for fn_name, sym in entry.functions.items():
                    items.setdefault(fn_name, {"label": fn_name, "kind": 3, "detail": _fn_signature(sym, fn_name)})
                for t_name in entry.types:
                    items.setdefault(t_name, {"label": t_name, "kind": 7, "detail": "类型"})
                for alias in entry.imports:
                    items.setdefault(alias, {"label": alias, "kind": 9, "detail": "导入模块"})
                for node in _iter_nodes(entry.program):
                    if isinstance(node, N.Variant):
                        items.setdefault(node.name, {"label": node.name, "kind": 4, "detail": "枚举分支"})

        return sorted(items.values(), key=lambda x: x["label"])

    def _ty_of_name(self, uri: str, source: str, var_name: str, line0: int = 0) -> str:
        for sess in self._analysis_sessions(uri, source, line0):
            for node in _iter_nodes(sess.entry.program):
                if isinstance(node, (N.VarDecl, N.VarRef, N.Param)) and node.name == var_name:
                    sym = getattr(node, "sym", None)
                    ty = (sym.ty if sym is not None else None) or getattr(node, "ty", None)
                    if ty and ty not in ("Void", "Error"):
                        return ty
        return ""

    @staticmethod
    def _methods_for_type(ty: str) -> list[tuple[str, str]]:
        """内建类型的成员方法（签名取自 check.py 的方法表）。"""
        return _builtin_member_methods(ty)

    def _member_methods(self, uri: str, source: str, ty: str, line0: int) -> list[tuple[str, str]]:
        """成员方法补全：用户自定义类型给 impl/trait 方法，内建类型给方法表 + impl 扩展方法。"""
        if not ty:
            return []
        for sess in self._analysis_sessions(uri, source, line0):
            entry = sess.entry
            if entry is None:
                continue
            ti = _resolve_type_info(entry, ty)
            if ti is not None:
                return [(m_name, _fn_signature(sym, m_name)) for m_name, sym in ti.methods.items()]
        out = list(_builtin_member_methods(ty))
        seen = {m_name for m_name, _ in out}
        base = ty.split("<", 1)[0].strip()
        for sess in self._analysis_sessions(uri, source, line0):
            if sess.entry is None:
                continue
            impl_ti = builtin_impl_type(sess.entry, base)
            if impl_ti is None:
                continue
            for m_name, sym in impl_ti.methods.items():
                if m_name in seen:
                    continue
                seen.add(m_name)
                out.append((m_name, _fn_signature(sym, m_name)))
        return out

    def _signature_help(self, params: dict[str, Any]) -> dict[str, Any] | None:
        uri, _path, source, line0, char0 = self._context(params)
        lines = source.split("\n")
        line_text = lines[line0] if 0 <= line0 < len(lines) else ""
        prefix = self._prefix_before_cursor(line_text, char0)

        stack: list[tuple[int, int]] = []  # (左括号下标, 当前第几个参数)
        in_str = False
        escaped = False
        for idx, ch in enumerate(prefix):
            if in_str:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "(":
                stack.append((idx, 0))
            elif ch == ")":
                if stack:
                    stack.pop()
            elif ch == "," and stack:
                pos, count = stack[-1]
                stack[-1] = (pos, count + 1)
        if not stack:
            return None
        open_pos, active_param = stack[-1]
        m = re.search(r"([\w.]+)\s*$", prefix[:open_pos])
        if not m:
            return None
        ref = m.group(1)
        qualifier, _, simple_name = ref.rpartition(".")

        candidates: list[tuple[str, list[str]]] = []
        for sess in self._analysis_sessions(uri, source, line0):
            if sess.entry is None:
                continue
            if qualifier:
                imp = sess.entry.imports.get(qualifier)
                sym = imp.functions.get(simple_name) if imp is not None else None
                if sym is not None and sym.pub:
                    candidates = self._signature_from_sym(sym, f"{qualifier}.{simple_name}")
            else:
                sym = sess.entry.functions.get(simple_name)
                if sym is not None:
                    candidates = self._signature_from_sym(sym, simple_name)
            if candidates:
                break
        if not candidates and not qualifier and simple_name in BUILTIN_SIGNATURES:
            label, plist = BUILTIN_SIGNATURES[simple_name]
            candidates = [(label, plist)]
        if not candidates:
            return None
        label, plist = candidates[0]
        return {
            "signatures": [{"label": label, "parameters": [{"label": p} for p in plist]}],
            "activeSignature": 0,
            "activeParameter": min(active_param, max(0, len(plist) - 1)),
        }

    @staticmethod
    def _signature_from_sym(sym: Any, label_name: str) -> list[tuple[str, list[str]]]:
        label = _fn_signature(sym, label_name)
        decl = getattr(sym, "decl", None)
        if isinstance(decl, N.FnDecl):
            plist = [f"{p.name}: {human(p.type_name)}" for p in decl.params]
        else:
            plist = list(sym.params or [])
        return [(label, plist)]


    # ---- 引用查找与重命名 ----

    @staticmethod
    def _sym_decl_module(sym: Any) -> Any | None:
        """符号声明所在的 Module（跨模块限定调用会新建 Sym，但 decl/owner 仍指向声明处）。"""
        decl = getattr(sym, "decl", None)
        cands = [decl]
        inner = getattr(decl, "decl", None)
        if inner is not None:
            cands.append(inner)
        for cand in cands:
            mod = getattr(cand, "module", None)
            if mod is not None and getattr(mod, "path", None) is not None:
                return mod
        owner = getattr(sym, "owner", None)
        if owner is not None:
            mod = getattr(owner, "module", None)
            if mod is not None and getattr(mod, "path", None) is not None:
                return mod
        return None

    @staticmethod
    def _is_module_level(module: Any, sym: Any) -> bool:
        """符号是否模块级声明：跨会话只能按模块级符号的名字匹配，局部符号必须靠身份。"""
        if module is None:
            return False
        kind = getattr(sym, "kind", "")
        if kind == "fn":
            return getattr(module, "functions", {}).get(sym.name) is sym
        if kind == "type":
            return getattr(module, "types", {}).get(sym.name) is getattr(sym, "decl", None)
        if kind in ("ctor", "method"):
            owner = getattr(sym, "owner", None)
            if owner is None:
                return False
            if getattr(module, "types", {}).get(owner.name) is not owner:
                return False
            if kind == "ctor":
                return any(getattr(v, "name", "") == sym.name for v in owner.variants)
            return owner.methods.get(sym.name) is sym
        return False

    @staticmethod
    def _type_matches(target: _Target, ti: Any) -> bool:
        if ti is None:
            return False
        if target.type_info is not None and ti is target.type_info:
            return True
        if getattr(ti, "name", "") != target.name:
            return False
        tmod = getattr(ti, "module", None)
        if tmod is None or target.decl_module is None:
            return False
        return _path_key(tmod.path) == _path_key(target.decl_module.path)

    @staticmethod
    def _method_owner_matches(target: _Target, ti: Any) -> bool:
        """方法调用点：接收者类型是否就是目标方法所属类型（或实现了目标接口）。"""
        if ti is None:
            return False
        if target.owner_kind == "trait":
            impls = getattr(ti, "trait_impls", {}) or {}
            return (target.owner_name in (getattr(ti, "traits", []) or [])
                    and target.name in (impls.get(target.owner_name) or {}))
        if getattr(ti, "name", "") != target.owner_name:
            return False
        tmod = getattr(ti, "module", None)
        if tmod is None or target.decl_module is None:
            return False
        return _path_key(tmod.path) == _path_key(target.decl_module.path)

    def _sym_matches(self, target: _Target, sym: Any) -> bool:
        if sym is None:
            return False
        if target.sym is not None and sym is target.sym:
            return True
        if getattr(sym, "kind", "") != target.kind or getattr(sym, "name", "") != target.name:
            return False
        if target.kind in ("let", "var", "param"):
            return False  # 局部符号只按身份匹配，避免同名局部变量互相串
        decl_mod = self._sym_decl_module(sym)
        if decl_mod is None or target.decl_module is None:
            return False
        if not self._is_module_level(decl_mod, sym):
            return False
        owner = getattr(sym, "owner", None)
        owner_name = getattr(owner, "name", "") if owner is not None else ""
        same_module = _path_key(decl_mod.path) == _path_key(target.decl_module.path)
        if target.kind == "method" and target.owner_kind == "trait":
            # 接口方法：接口自身的声明 + 实现了该接口的类型里的同名方法都要一起改
            if owner_name == target.owner_name and same_module:
                return True
            return owner is not None and self._method_owner_matches(target, owner)
        return same_module and owner_name == target.owner_name

    def _type_ref_visible(self, target: _Target, mod: Any, qual: str | None) -> bool:
        """注解里的类型名是否指向目标类型（考虑模块限定与本模块同名遮蔽）。"""
        decl_mod = target.decl_module
        if decl_mod is None or mod is None:
            return False
        if qual:
            imp = getattr(mod, "imports", {}).get(qual)
            if imp is None:
                return False
            return _path_key(imp.path) == _path_key(decl_mod.path) and target.type_pub
        if _path_key(mod.path) == _path_key(decl_mod.path):
            return True
        if getattr(mod, "types", {}).get(target.name) is not None:
            return False  # 本模块有同名类型时，无限定名指向本模块的类型
        for imp in getattr(mod, "imports", {}).values():
            if _path_key(imp.path) == _path_key(decl_mod.path):
                return target.type_pub
        return False

    def _type_name_spans(self, span: Span, src: str, target: _Target, mod: Any) -> list[Span]:
        """在一个注解/类型实参位置里找出指向目标类型的所有名字位置。"""
        text = _text_at(src, span)
        if not text or target.name not in text:
            return []
        out: list[Span] = []
        base_off = _pos_to_offset(src, span.line, span.column)
        for m in re.finditer(r"(?<!\w)" + re.escape(target.name) + r"(?!\w)", text):
            prefix = text[:m.start()].rstrip()
            qual = None
            if prefix.endswith("."):
                qm = re.search(r"([^\W\d]\w*)\s*\.\s*$", prefix)
                qual = qm.group(1) if qm else None
            if not self._type_ref_visible(target, mod, qual):
                continue
            line, column = _offset_to_pos(src, base_off + m.start())
            out.append(Span(line, column, len(target.name)))
        return out

    @staticmethod
    def _annotation_spans(node: Any) -> list[Span]:
        """节点上所有「类型名可能出现」的位置：参数/变量/返回类型、字段类型、impl 头、显式类型实参。"""
        out: list[Span] = []
        for attr in ("type_span", "annotation_span", "ret_span", "trait_span", "type_args_span"):
            value = getattr(node, attr, None)
            if isinstance(value, Span):
                out.append(value)
        for field in getattr(node, "fields", None) or []:
            if isinstance(field, (list, tuple)) and len(field) >= 4 and isinstance(field[3], Span):
                out.append(field[3])
        return out

    @staticmethod
    def _owner_type_matches(target: _Target, ti: Any) -> bool:
        """构造器/方法的目标：比较的是「所属类型」而不是符号自己的名字。"""
        if ti is None:
            return False
        if target.type_info is not None and ti is target.type_info:
            return True
        if getattr(ti, "name", "") != target.owner_name:
            return False
        tmod = getattr(ti, "module", None)
        if tmod is None or target.decl_module is None:
            return False
        return _path_key(tmod.path) == _path_key(target.decl_module.path)

    def _node_occurrences(self, node: Any, ctx: dict[str, Any], mod: Any, target: _Target, src: str) -> list[tuple[Span, bool]]:
        """一个节点上指向目标符号的位置列表：(名字位置, 是否声明点)。"""
        out: list[tuple[Span, bool]] = []
        sym = getattr(node, "sym", None)
        if sym is not None and self._sym_matches(target, sym):
            out.append((_node_span(node), isinstance(node, _DECL_NODE_TYPES)))
        kind = target.kind
        if kind == "ctor":
            if isinstance(node, N.Variant):
                owner = self._owner_of_variant(node, mod)
                if owner is not None and node.name == target.name and self._owner_type_matches(target, owner):
                    out.append((node.name_span, True))
            elif isinstance(node, N.CtorPattern):
                resolved = self._ctor_target_for_pattern(node, ctx, mod)
                if resolved is not None:
                    owner, variant = resolved
                    if variant.name == target.name and self._owner_type_matches(target, owner):
                        out.append((node.name_span, False))
        elif kind == "type":
            if isinstance(node, (N.RecordLit, N.RecordPattern)):
                ti = getattr(node, "type_info", None)
                ns = getattr(node, "name_span", None)
                if ti is not None and isinstance(ns, Span) and self._type_matches(target, ti):
                    out.append((ns, False))
            for span in self._annotation_spans(node):
                out.extend((s, False) for s in self._type_name_spans(span, src, target, mod))
        elif kind == "method":
            if isinstance(node, N.MethodCall) and sym is None and node.name == target.name:
                recv_ty = getattr(node.receiver, "ty", None)
                ti = _resolve_type_info(mod, recv_ty) if recv_ty else None
                if self._method_owner_matches(target, ti):
                    out.append((node.name_span, False))
        return out

    @staticmethod
    def _target_from_type_info(ti: Any) -> _Target:
        decl = getattr(ti, "decl", None)
        return _Target(
            kind="type", name=ti.name, sym=getattr(decl, "sym", None), type_info=ti,
            decl_module=getattr(ti, "module", None), owner_name="",
            owner_kind=getattr(ti, "kind", ""), type_pub=bool(getattr(ti, "pub", False)),
        )

    @staticmethod
    def _target_from_ctor(owner: Any, variant_name: str) -> _Target:
        return _Target(
            kind="ctor", name=variant_name, sym=None, type_info=owner,
            decl_module=getattr(owner, "module", None), owner_name=getattr(owner, "name", ""),
            owner_kind=getattr(owner, "kind", ""), type_pub=bool(getattr(owner, "pub", False)),
        )

    def _target_from_method_sym(self, sym: Any) -> _Target:
        owner = getattr(sym, "owner", None)
        return _Target(
            kind="method", name=sym.name, sym=sym, type_info=owner,
            decl_module=self._sym_decl_module(sym),
            owner_name=getattr(owner, "name", "") if owner is not None else "",
            owner_kind=getattr(owner, "kind", "") if owner is not None else "",
            type_pub=bool(getattr(owner, "pub", True)) if owner is not None else True,
        )

    def _target_from_name_node(self, node: Any, ctx: dict[str, Any], mod: Any) -> _Target | None:
        sym = getattr(node, "sym", None)
        if sym is not None:
            kind = getattr(sym, "kind", "")
            if kind in ("builtin", "impl"):
                return None
            if kind == "method":
                target = self._target_from_method_sym(sym)
                target.renameable = True
                return target
            owner = getattr(sym, "owner", None)
            return _Target(
                kind=kind, name=sym.name, sym=sym,
                type_info=owner if kind == "ctor" else (
                    getattr(sym, "decl", None) if kind == "type" else None),
                decl_module=self._sym_decl_module(sym),
                owner_name=getattr(owner, "name", "") if owner is not None else "",
                owner_kind=getattr(owner, "kind", "") if owner is not None else "",
                type_pub=bool(getattr(owner, "pub", True)) if owner is not None else True,
                renameable=not (kind == "param" and sym.name == "self"),
            )
        if isinstance(node, N.Variant):
            owner = self._owner_of_variant(node, mod)
            return self._target_from_ctor(owner, node.name) if owner is not None else None
        if isinstance(node, N.CtorPattern):
            resolved = self._ctor_target_for_pattern(node, ctx, mod)
            if resolved is None:
                return None
            owner, variant = resolved
            return self._target_from_ctor(owner, variant.name)
        if isinstance(node, (N.RecordLit, N.RecordPattern)):
            ti = getattr(node, "type_info", None)
            return self._target_from_type_info(ti) if ti is not None else None
        if isinstance(node, N.MethodCall):
            # 实例方法调用没有 sym：按接收者类型找到方法声明
            recv_ty = getattr(node.receiver, "ty", None)
            ti = _resolve_type_info(mod, recv_ty) if recv_ty else None
            if ti is None:
                return None
            method_sym = ti.methods.get(node.name)
            if method_sym is None:
                for impls in (getattr(ti, "trait_impls", {}) or {}).values():
                    if node.name in impls:
                        method_sym = impls[node.name]
                        break
            if method_sym is None:
                return None
            return self._target_from_method_sym(method_sym)
        return None  # 记录字段、模块别名等位置暂不支持改名

    @staticmethod
    def _annotation_type_strings(node: Any) -> list[str]:
        """节点上记录的类型文本（type_span 只覆盖简单名时，限定名要从这里取）。"""
        out: list[str] = []
        for attr in ("type_name", "ret", "annotation", "trait_name"):
            value = getattr(node, attr, None)
            if isinstance(value, str) and value:
                out.append(value)
        for field in getattr(node, "fields", None) or []:
            if isinstance(field, (list, tuple)) and len(field) >= 3 and isinstance(field[2], str):
                out.append(field[2])
        for targ in getattr(node, "type_args", None) or []:
            if isinstance(targ, str) and targ:
                out.append(targ)
        return out

    def _target_from_annotation(self, node: Any, ann_span: Span, src: str, mod: Any,
                               line0: int, char0: int) -> tuple[_Target, Span] | None:
        """光标停在类型注解/类型实参上时，按光标处的类型名解析目标。"""
        text = _text_at(src, ann_span)
        if not text:
            return None
        lines = src.split("\n")
        if not (0 <= line0 < len(lines)):
            return None
        idx = _utf16_to_index(lines[line0], char0)
        base_off = _pos_to_offset(src, ann_span.line, ann_span.column)
        cursor_off = _pos_to_offset(src, line0 + 1, idx + 1)
        if not (base_off <= cursor_off <= base_off + len(text)):
            return None
        rel = min(cursor_off - base_off, len(text))
        start = rel
        while start > 0 and (text[start - 1].isalnum() or text[start - 1] == "_"):
            start -= 1
        end = rel
        while end < len(text) and (text[end].isalnum() or text[end] == "_"):
            end += 1
        word = text[start:end]
        if not word:
            return None

        def qualifier_before(prefix: str) -> str | None:
            if not prefix.rstrip().endswith("."):
                return None
            qm = re.search(r"([^\W\d]\w*)\s*\.\s*$", prefix)
            return qm.group(1) if qm else None

        candidates: list[str] = []
        in_span_qual = qualifier_before(text[:start])
        if in_span_qual:
            candidates.append(f"{in_span_qual}.{word}")
        candidates.append(word)
        # type_span 只覆盖简单名时（helper.Color），限定名记在节点的类型文本里
        for type_text in self._annotation_type_strings(node):
            for m in re.finditer(r"(?<!\w)" + re.escape(word) + r"(?!\w)", type_text):
                qual = qualifier_before(type_text[:m.start()])
                if qual:
                    cand = f"{qual}.{word}"
                    if cand not in candidates:
                        candidates.append(cand)
        for cand in candidates:
            ti = _resolve_type_info(mod, cand)
            if ti is not None:
                line, column = _offset_to_pos(src, base_off + start)
                return self._target_from_type_info(ti), Span(line, column, len(word))
        return None

    def _locate_target(self, uri: str, path: Path, source: str, line0: int,
                       char0: int) -> tuple[_Target, Span, list[Session]] | None:
        """找出光标处的可重命名符号、名字位置，以及定位时用的 Session 列表。"""
        sessions = self._scan_sessions(uri, path, source)
        for sess in sessions:
            mod = self._module_for_path(sess, path)
            if mod is None:
                continue
            best: tuple[int, _Target, Span] | None = None
            for node, ctx in _iter_nodes_ctx(mod.program, mod):
                for span in _candidate_spans(node):
                    rng = to_lsp_range(span, source)
                    if not _pos_in_range(line0, char0, rng):
                        continue
                    target = self._target_from_name_node(node, ctx, mod)
                    if target is None:
                        continue
                    width = (rng["end"]["character"] - rng["start"]["character"]
                             + (rng["end"]["line"] - rng["start"]["line"]) * 1000)
                    if best is None or width < best[0]:
                        best = (width, target, span)
            if best is not None:
                return best[1], best[2], sessions
            for node, _ctx in _iter_nodes_ctx(mod.program, mod):
                for span in self._annotation_spans(node):
                    if not _pos_in_range(line0, char0, to_lsp_range(span, source)):
                        continue
                    got = self._target_from_annotation(node, span, source, mod, line0, char0)
                    if got is not None:
                        return got[0], got[1], sessions
        return None

    def _live_text_for(self, mod_path: Any, uri: str, path: Path, source: str) -> str | None:
        """该模块若在编辑器里打开，返回编辑器里的文本；否则返回 None（磁盘内容为准）。"""
        key = _path_key(mod_path)
        if key == _path_key(path):
            return source
        for other_uri, doc in self.docs.items():
            if _path_key(uri_to_path(other_uri)) == key:
                return doc["text"]
        return None

    def _module_uri(self, mod_path: Any, uri: str, path: Path) -> str:
        key = _path_key(mod_path)
        if key == _path_key(path):
            return uri
        for other_uri in self.docs:
            if _path_key(uri_to_path(other_uri)) == key:
                return other_uri
        return path_to_uri(Path(mod_path))

    def _collect_occurrences(self, target: _Target, sessions: list[Session], uri: str, path: Path,
                             source: str, strict: bool) -> list[tuple[str, dict[str, Any], bool]]:
        """收集目标符号的全部位置：(uri, range, 是否声明点)。

        strict=True（重命名用）时，只采信「文本与编辑器缓冲区一致」的模块，避免按过期快照改字。
        """
        modules: dict[str, tuple[Any, str]] = {}
        for sess in sessions:
            for mod in getattr(sess, "by_path", {}).values():
                key = _path_key(mod.path)
                src = getattr(mod, "source", "") or ""
                if strict:
                    live = self._live_text_for(mod.path, uri, path, source)
                    if live is not None and src != live:
                        continue
                if key not in modules:
                    modules[key] = (mod, src)
        out: list[tuple[str, dict[str, Any], bool]] = []
        seen: set[tuple[str, int, int, int]] = set()
        for mod, src in modules.values():
            if not src:
                continue
            mod_uri = self._module_uri(mod.path, uri, path)
            for node, ctx in _iter_nodes_ctx(mod.program, mod):
                for span, is_decl in self._node_occurrences(node, ctx, mod, target, src):
                    dedup = (mod_uri, span.line, span.column, span.length)
                    if dedup in seen:
                        continue
                    seen.add(dedup)
                    out.append((mod_uri, to_lsp_range(span, src), is_decl))
        out.sort(key=lambda item: (item[0], item[1]["start"]["line"], item[1]["start"]["character"]))
        return out

    def _references(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        uri, path, source, line0, char0 = self._context(params)
        hit = self._locate_target(uri, path, source, line0, char0)
        if hit is None:
            return []
        target, _span, sessions = hit
        include_decl = bool((params.get("context") or {}).get("includeDeclaration", True))
        occs = self._collect_occurrences(target, sessions, uri, path, source, strict=False)
        return [{"uri": occ_uri, "range": rng}
                for occ_uri, rng, is_decl in occs if include_decl or not is_decl]

    def _prepare_rename(self, params: dict[str, Any]) -> dict[str, Any] | None:
        uri, path, source, line0, char0 = self._context(params)
        hit = self._locate_target(uri, path, source, line0, char0)
        if hit is None:
            return None
        target, span, _sessions = hit
        if not target.renameable:
            return None
        return {"range": to_lsp_range(span, source), "placeholder": target.name}

    @staticmethod
    def _check_new_name(new_name: str) -> None:
        if not new_name or not re.match(r"^[^\W\d]\w*$", new_name):
            raise _RequestError(
                -32602,
                f"「{new_name}」不是合法的名字：要以字母或下划线开头，后面只能写字母、数字或下划线。")
        if new_name in KEYWORDS or new_name == "self":
            raise _RequestError(-32602, f"「{new_name}」是芽语言的关键字或保留名字，不能用作名字。")

    def _rename(self, params: dict[str, Any]) -> dict[str, Any] | None:
        new_name = str(params.get("newName", ""))
        self._check_new_name(new_name)
        uri, path, source, line0, char0 = self._context(params)
        hit = self._locate_target(uri, path, source, line0, char0)
        if hit is None:
            return None
        target, _span, sessions = hit
        if not target.renameable:
            raise _RequestError(-32602, f"「{target.name}」不能改名。")
        occs = self._collect_occurrences(target, sessions, uri, path, source, strict=True)
        if not occs:
            return None
        changes: dict[str, list[dict[str, Any]]] = {}
        for occ_uri, rng, _is_decl in occs:
            changes.setdefault(occ_uri, []).append({"range": rng, "newText": new_name})
        return {"changes": changes}

    # ---- 文档符号 ----

    def _document_symbol(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        uri = params.get("textDocument", {}).get("uri", "")
        path = uri_to_path(uri)
        if uri in self.docs:
            source = self.docs[uri]["text"]
        else:
            try:
                source = path.read_text(encoding="utf-8")
            except OSError:
                return []
        for sess in self._scan_sessions(uri, path, source):
            mod = self._module_for_path(sess, path)
            if mod is None:
                continue
            src = getattr(mod, "source", "") or source
            return self._symbols_for_module(mod, src)
        return []

    def _symbols_for_module(self, mod: Any, source: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for item in getattr(getattr(mod, "program", None), "items", []) or []:
            out.extend(self._symbols_for_item(item, source))
        return out

    def _symbols_for_item(self, item: Any, source: str) -> list[dict[str, Any]]:
        if isinstance(item, N.FnDecl):
            sym = getattr(item, "sym", None)
            detail = _fn_signature(sym, item.name) if sym is not None else f"fn {item.name}(...)"
            return [self._symbol(item.name, detail, 12, item, source)]
        if isinstance(item, N.TypeDecl):
            children: list[dict[str, Any]] = []
            for v in item.variants:
                fields = ", ".join(f"{f[0]}: {f[2]}" for f in v.fields)
                children.append(self._symbol(v.name, f"({fields})" if fields else "", 22, v, source))
            for f in item.fields:
                children.append(self._symbol_at(f[0], f[2], 8, f[1], source))
            kind = 13 if item.kind == "enum" else 23
            detail = "枚举" if item.kind == "enum" else "记录"
            return [self._symbol(item.name, detail, kind, item, source, children)]
        if isinstance(item, N.TraitDecl):
            children = []
            for m in item.methods:
                sym = getattr(m, "sym", None)
                detail = _fn_signature(sym, m.name) if sym is not None else f"fn {m.name}(...)"
                children.append(self._symbol(m.name, detail, 6, m, source))
            return [self._symbol(item.name, "接口", 11, item, source, children)]
        if isinstance(item, N.ImplDecl):
            children = []
            for fn in item.methods:
                sym = getattr(fn, "sym", None)
                detail = _fn_signature(sym, fn.name) if sym is not None else f"fn {fn.name}(...)"
                children.append(self._symbol(fn.name, detail, 6, fn, source))
            name = f"impl {item.trait_name} for {item.type_name}" if item.trait_name else f"impl {item.type_name}"
            return [self._symbol(name, "实现", 3, item, source, children)]
        if isinstance(item, N.VarDecl):
            sym = getattr(item, "sym", None)
            ty = (getattr(sym, "ty", "") or getattr(item, "ty", "") or "")
            detail = human(ty) if ty and ty != "Void" else ""
            return [self._symbol(item.name, detail, 13, item, source)]
        return []

    def _symbol(self, name: str, detail: str, kind: int, node: Any, source: str,
                children: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        name_span = getattr(node, "name_span", None)
        if not isinstance(name_span, Span):
            name_span = node.span
        selection = to_lsp_range(name_span, source)
        full = self._decl_range(node, source)
        full = _union_range(full, selection)
        out: dict[str, Any] = {
            "name": name,
            "kind": kind,
            "range": full,
            "selectionRange": selection,
        }
        if detail:
            out["detail"] = detail
        if children:
            out["children"] = children
        return out

    @staticmethod
    def _symbol_at(name: str, detail: str, kind: int, name_span: Span, source: str) -> dict[str, Any]:
        selection = to_lsp_range(name_span, source)
        out: dict[str, Any] = {
            "name": name,
            "kind": kind,
            "range": selection,
            "selectionRange": selection,
        }
        if detail:
            out["detail"] = detail
        return out

    def _decl_range(self, node: Any, source: str) -> dict[str, Any]:
        """声明的完整范围：从声明起始到配对花括号（或所在行）结束。"""
        starts = [node.span]
        name_span = getattr(node, "name_span", None)
        if isinstance(name_span, Span):
            starts.append(name_span)
        start_line = min(s.line for s in starts)
        start_col = min(s.column for s in starts if s.line == start_line)
        start_off = _pos_to_offset(source, start_line, start_col)
        end_off = self._decl_end_offset(node, source, start_off)
        if isinstance(name_span, Span):
            name_end = _pos_to_offset(source, name_span.line, name_span.column) + name_span.length
            end_off = max(end_off, name_end)
        return _range_from_offsets(source, start_off, end_off)

    def _decl_end_offset(self, node: Any, source: str, start_off: int) -> int:
        n = len(source)
        end = source.find("\n", start_off)
        end = n if end < 0 else end
        for v in getattr(node, "variants", None) or []:
            ns = getattr(v, "name_span", None)
            if isinstance(ns, Span):
                v_end = source.find("\n", _pos_to_offset(source, ns.line, ns.column))
                end = max(end, n if v_end < 0 else v_end)
        braced = self._match_brace(source, start_off)
        return max(end, braced) if braced is not None else end

    @staticmethod
    def _match_brace(source: str, start_off: int) -> int | None:
        """从声明起始处找到配对的 `}`，返回其后的偏移；声明没有花括号体时返回 None。"""
        i = start_off
        n = len(source)
        depth = 0
        started = False
        while i < n:
            ch = source[i]
            if ch == '"':
                i = _skip_string(source, i)
                continue
            if ch == "#":
                j = source.find("\n", i)
                if j < 0:
                    return None
                i = j
                continue
            if ch == "{":
                depth += 1
                started = True
            elif ch == "}":
                if started:
                    depth -= 1
                    if depth == 0:
                        return i + 1
            elif ch == "\n" and not started:
                rest = source[i + 1:]
                if re.match(r"[ \t]*(?:pub\s+)?(?:fn|type|trait|impl|use|let|var)\b", rest):
                    return None  # 下一个声明开始了：本声明没有花括号体
            i += 1
        return None

    # ---- 格式化 ----

    def _formatting(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        uri = params.get("textDocument", {}).get("uri", "")
        if uri in self.docs:
            source = self.docs[uri]["text"]
        else:
            path = uri_to_path(uri)
            try:
                source = path.read_text(encoding="utf-8")
            except OSError:
                return []
        try:
            parse(tokenize(source))  # 语法错误就不动文档，交给诊断去提示
            formatted = format_source(source)
        except Exception:
            return []  # 词法/语法错误时不改动文档，交给诊断去提示
        if "\r\n" in source:
            formatted = formatted.replace("\n", "\r\n")
        if formatted == source:
            return []
        lines = source.split("\n")
        last_line = lines[-1] if lines else ""
        return [{
            "range": {
                "start": {"line": 0, "character": 0},
                "end": {"line": len(lines) - 1, "character": _utf16_len(last_line)},
            },
            "newText": formatted,
        }]


# ---- stdio JSON-RPC 主循环 ----


def _read_message(stream: Any) -> dict[str, Any] | None:
    content_length: int | None = None
    while True:
        header = stream.readline()
        if not header:
            return None
        stripped = header.strip()
        if not stripped:
            break
        if stripped.lower().startswith(b"content-length:"):
            try:
                content_length = int(stripped.split(b":", 1)[1].strip())
            except ValueError:
                return None
    if content_length is None:
        return None
    body = b""
    while len(body) < content_length:
        chunk = stream.read(content_length - len(body))
        if not chunk:
            return None
        body += chunk
    return json.loads(body.decode("utf-8"))


def _write_message(stream: Any, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    header = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
    stream.write(header + body)
    stream.flush()


def serve_stdio() -> int:
    """启动标准输入输出上的 LSP 服务，返回进程退出码。"""
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer

    server = YLanguageServer(notify=lambda method, params: _write_message(
        stdout, {"jsonrpc": "2.0", "method": method, "params": params}
    ))

    while server.exit_code is None:
        msg = _read_message(stdin)
        if msg is None:
            break
        resp = server.handle(msg)
        if resp is not None:
            _write_message(stdout, resp)

    return server.exit_code if server.exit_code is not None else (0 if server.shutdown_requested else 1)
