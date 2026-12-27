"""语言服务器（v0.7）：纯 Python 标准库实现的 LSP（JSON-RPC 2.0 over stdio）。

支持能力：
- 实时诊断 `textDocument/publishDiagnostics`：编译期中文报错（错误码 + 说明 + 修改提示）；
- 悬停提示 `textDocument/hover`：变量、参数、函数、构造器与类型的签名和类型；
- 跳转定义 `textDocument/definition`：跳到变量、函数、类型或构造器声明位置；
- 自动补全 `textDocument/completion`：关键字、内建函数、当前文件符号与 `.` 成员方法。

特点：
- 不依赖第三方包；未保存的编辑器内容通过 `Session(source_overrides=...)` 编译，不改磁盘文件；
- 诊断文本来自与 `ya check` 相同的诊断结构，提示文案保持一致。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from . import __version__
from . import nodes as N
from .diagnostics import CompileError, Span
from .modules import Session
from .types import human

KEYWORDS = [
    "fn", "let", "var", "if", "else", "match", "for", "in", "while", "return",
    "break", "continue", "type", "use", "pub", "true", "false", "and", "or", "not",
    "Some", "None", "Ok", "Err",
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
}

MEMBER_METHODS: dict[str, list[tuple[str, str]]] = {
    "String": [
        ("len", "len() -> Int · 字符数"),
        ("at", "at(index: Int) -> String · 取第 index 个字符"),
        ("slice", "slice(start: Int, end: Int) -> String · 切片 [start, end)"),
        ("find", "find(target: String) -> Option<Int> · 查找子文本位置"),
        ("contains", "contains(target: String) -> Bool · 是否包含子文本"),
        ("starts_with", "starts_with(prefix: String) -> Bool · 是否以某文本开头"),
        ("ends_with", "ends_with(suffix: String) -> Bool · 是否以某文本结尾"),
        ("replace", "replace(from: String, to: String) -> String · 替换文本"),
        ("split", "split(sep: String) -> List<String> · 按分隔符切分"),
        ("trim", "trim() -> String · 去掉首尾空白"),
        ("to_int", "to_int() -> Int · 转成整数"),
        ("to_float", "to_float() -> Float · 转成小数"),
        ("to_string", "to_string() -> String · 转成文本"),
    ],
    "Int": [("to_float", "to_float() -> Float"), ("to_string", "to_string() -> String")],
    "Float": [("to_int", "to_int() -> Int · 向 0 截断取整"), ("to_string", "to_string() -> String")],
    "Bool": [("to_string", "to_string() -> String")],
}

LIST_METHODS = [
    ("len", "len() -> Int · 列表长度"),
    ("get", "get(index: Int) -> 元素类型 · 按下标取值"),
    ("push", "push(value: 元素类型) · 末尾追加一个元素"),
    ("set", "set(index: Int, value: 元素类型) · 原位替换指定位置元素"),
    ("remove_at", "remove_at(index: Int) -> 元素类型 · 移除并返回指定位置元素"),
    ("contains", "contains(value: 元素类型) -> Bool · 是否包含该元素"),
    ("try_get", "try_get(index: Int) -> Option<元素类型> · 安全按下标取值，越界返回 None"),
    ("sort", "sort() -> List<元素类型> · Int/Float/String 列表升序，返回新列表"),
    ("sort_by", "sort_by(cmp: fn(元素类型, 元素类型) -> Int) -> List<元素类型> · 稳定排序，返回新列表"),
]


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


def _fn_signature(sym: Any, name: str) -> str:
    decl = sym.decl
    params: list[str] = []
    if isinstance(decl, N.FnDecl):
        for p in decl.params:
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
            else:
                if msg_id is not None:
                    return {
                        "jsonrpc": "2.0", "id": msg_id,
                        "error": {"code": -32601, "message": f"不支持的方法：{method}"},
                    }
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

    def _find_node_at(self, uri: str, source: str, line0: int, char0: int) -> N.Node | None:
        snapshot = self.compiled.get(uri)
        if snapshot is None:
            # 没有成功快照时尝试按当前文本编译一次（不推送诊断）
            path = uri_to_path(uri)
            try:
                session = Session(path, source_overrides={path: source})
                prog = session.compile().program
                snapshot = (session, prog)
            except CompileError:
                return None
        _session, program = snapshot
        candidates: list[tuple[int, N.Node]] = []
        for node in _iter_nodes(program):
            if not (isinstance(node, (N.VarRef, N.Call, N.MethodCall, N.VarDecl, N.Param, N.FnDecl, N.TypeDecl, N.FieldAccess))):
                continue
            rng = to_lsp_range(_node_span(node), source)
            if _pos_in_range(line0, char0, rng):
                span_len = rng["end"]["character"] - rng["start"]["character"] + (rng["end"]["line"] - rng["start"]["line"]) * 1000
                candidates.append((span_len, node))
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0])
        return candidates[0][1]

    def _hover(self, params: dict[str, Any]) -> dict[str, Any] | None:
        uri, _path, source, line0, char0 = self._context(params)
        node = self._find_node_at(uri, source, line0, char0)
        if node is None:
            return None
        text = _hover_text(node)
        if not text:
            return None
        return {
            "contents": {"kind": "markdown", "value": text},
            "range": to_lsp_range(_node_span(node), source),
        }

    def _definition(self, params: dict[str, Any]) -> dict[str, Any] | None:
        uri, _path, source, line0, char0 = self._context(params)
        node = self._find_node_at(uri, source, line0, char0)
        sym = getattr(node, "sym", None) if node is not None else None
        if sym is None or sym.kind == "builtin":
            return None
        span = sym.span
        target_path: Path | None = None
        decl = sym.decl
        # type 符号的 decl 是 TypeInfo，再解包一层到 TypeDecl
        inner = getattr(decl, "decl", None) if not isinstance(decl, N.Node) else None
        for cand in (decl, inner):
            mod = getattr(cand, "module", None)
            if mod is not None and getattr(mod, "path", None):
                target_path = Path(mod.path)
                break
        if target_path is None and getattr(sym, "owner", None) is not None:
            target_path = Path(sym.owner.module.path)
        target_uri = uri
        target_src = source
        if target_path is not None:
            # 若目标就是当前文档本身，沿用客户端传入的 uri 原样字符串（避免短路径/软链接形式差异）
            if target_path.resolve() == uri_to_path(uri).resolve():
                target_uri = uri
                target_src = source
            else:
                target_uri = path_to_uri(target_path)
                try:
                    target_src = target_path.read_text(encoding="utf-8")
                except OSError:
                    target_src = source
        return {"uri": target_uri, "range": to_lsp_range(span, target_src)}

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
            for m_name, detail in self._methods_for_type(ty):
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
        if ty.startswith("List<"):
            return LIST_METHODS
        for key in ("String", "Int", "Float", "Bool"):
            if ty == key or ty.endswith("." + key):
                return MEMBER_METHODS[key]
        # 未知类型不瞎猜 String 方法，避免把模块名/拼错的变量误导成字符串。
        return []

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
