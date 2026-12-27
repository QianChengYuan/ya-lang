"""v0.7 补充测试：ya lsp 语言服务器（标准 LSP over stdio 端到端测试）。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))


class LspClient:
    """在测试里用标准 Content-Length 帧与 `ya lsp` 子进程通信。"""

    def __init__(self) -> None:
        env = dict(os.environ, PYTHONPATH=str(SRC), PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "ya", "lsp"],
            cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.next_id = 1
        self.messages: list[dict] = []
        self.cond = threading.Condition()
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self._stderr_data: list[bytes] = []
        self._err_thread = threading.Thread(
            target=lambda: self._stderr_data.append(self.proc.stderr.read()), daemon=True
        )
        self._err_thread.start()

    def _read_loop(self) -> None:
        stream = self.proc.stdout
        while True:
            length = None
            while True:
                line = stream.readline()
                if not line:
                    return
                if not line.strip():
                    break
                if line.lower().startswith(b"content-length:"):
                    length = int(line.split(b":", 1)[1].strip())
            if length is None:
                return
            body = b""
            while len(body) < length:
                chunk = stream.read(length - len(body))
                if not chunk:
                    return
                body += chunk
            with self.cond:
                self.messages.append(json.loads(body.decode("utf-8")))
                self.cond.notify_all()

    def send(self, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        header = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
        self.proc.stdin.write(header + body)
        self.proc.stdin.flush()

    def notify(self, method: str, params: dict) -> None:
        self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method: str, params: dict, timeout: float = 15.0) -> dict:
        msg_id = self.next_id
        self.next_id += 1
        self.send({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params})
        return self.wait_for(lambda m: m.get("id") == msg_id and ("result" in m or "error" in m), timeout)

    def wait_for(self, pred, timeout: float = 15.0) -> dict:
        deadline = time.monotonic() + timeout
        with self.cond:
            while True:
                for m in self.messages:
                    if pred(m):
                        return m
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    err = b"".join(self._stderr_data).decode("utf-8", errors="replace")
                    summary = [(m.get("method"), m.get("id")) for m in self.messages[-8:]]
                    raise AssertionError(f"等待 LSP 消息超时；最近收到={summary}；stderr={err[-1500:]}")
                self.cond.wait(min(remaining, 0.5))

    def clear(self) -> None:
        with self.cond:
            self.messages.clear()

    def close(self) -> int:
        try:
            self.request("shutdown", {}, timeout=10)
            self.notify("exit", {})
            code = self.proc.wait(timeout=10)
        finally:
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait(timeout=5)
            self.proc.stdin.close()
            self.proc.stdout.close()
            self.proc.stderr.close()
        return code


def _position_of(code: str, needle: str, char_offset: int = 1) -> dict:
    pos = code.index(needle) + char_offset
    before = code[:pos]
    line0 = before.count("\n")
    last_nl = before.rfind("\n")
    col_text = code[last_nl + 1:pos]
    char0 = len(col_text.encode("utf-16-le")) // 2
    return {"line": line0, "character": char0}


class LspEndToEndTest(unittest.TestCase):
    def test_diagnostics_hover_definition_completion_and_overrides(self) -> None:
        lsp = LspClient()
        try:
            init = lsp.request("initialize", {
                "processId": os.getpid(), "rootUri": ROOT.as_uri(), "capabilities": {},
            })
            self.assertNotIn("error", init)
            result = init["result"]
            self.assertTrue(result["capabilities"]["hoverProvider"])
            self.assertTrue(result["capabilities"]["definitionProvider"])
            self.assertIn(".", result["capabilities"]["completionProvider"]["triggerCharacters"])
            self.assertEqual(result["serverInfo"]["version"], "0.8.0")
            lsp.notify("initialized", {})

            with tempfile.TemporaryDirectory() as tmp:
                tmp_dir = Path(tmp)
                helper = tmp_dir / "helper.ya"
                helper_src = 'pub fn twice(n: Int) -> Int {\n    return n * 2\n}\n'
                helper.write_text(helper_src, encoding="utf-8", newline="\n")

                entry = tmp_dir / "main.ya"
                disk_content = "# 磁盘原始内容，不应被语言服务器覆盖\n"
                entry.write_text(disk_content, encoding="utf-8", newline="\n")
                uri = entry.as_uri()

                # 1. didOpen 带未保存的错误代码 → 实时发布 E0301 诊断，磁盘文件不变
                bad_code = 'fn main() {\n    let x = "十二" + 1\n    print(x)\n}\n'
                lsp.notify("textDocument/didOpen", {
                    "textDocument": {"uri": uri, "languageId": "ya", "version": 1, "text": bad_code},
                })
                diag1 = lsp.wait_for(lambda m: m.get("method") == "textDocument/publishDiagnostics"
                                     and m["params"]["uri"].lower().replace("/private/var", "/var").replace("/users/", "/Users/") == uri.lower().replace("/private/var", "/var").replace("/users/", "/Users/") and len(m["params"]["diagnostics"]) > 0)
                d0 = diag1["params"]["diagnostics"][0]
                self.assertEqual(d0["code"], "E0301")
                self.assertIn("提示：", d0["message"])
                self.assertEqual(d0["range"]["start"]["line"], 1)
                self.assertEqual(entry.read_text(encoding="utf-8"), disk_content)

                # 2. didChange 修复类型错误并导入兄弟模块 → 诊断清空
                good_code = (
                    "use helper\n"
                    "fn add_one(n: Int) -> Int {\n"
                    "    return n + 1\n"
                    "}\n"
                    "fn main() {\n"
                    '    let word = "你好"\n'
                    "    let 半径 = 2.5\n"
                    "    let value = add_one(41)\n"
                    "    print(helper.twice(value))\n"
                    "    print(word.len())\n"
                    "    print(半径)\n"
                    "}\n"
                )
                lsp.clear()
                lsp.notify("textDocument/didChange", {
                    "textDocument": {"uri": uri, "version": 2},
                    "contentChanges": [{"text": good_code}],
                })
                cleared = lsp.wait_for(lambda m: m.get("method") == "textDocument/publishDiagnostics"
                                       and m["params"]["uri"].lower().replace("/private/var", "/var").replace("/users/", "/Users/") == uri.lower().replace("/private/var", "/var").replace("/users/", "/Users/"))
                self.assertEqual(cleared["params"]["diagnostics"], [])
                self.assertEqual(entry.read_text(encoding="utf-8"), disk_content)

                # 3. 悬停 add_one 调用 → 函数签名；悬停中文字符串变量类型 → Float
                pos_call = _position_of(good_code, "add_one(41)", 2)
                hover_fn = lsp.request("textDocument/hover", {
                    "textDocument": {"uri": uri}, "position": pos_call,
                })
                self.assertIn("fn add_one(n: Int) -> Int", hover_fn["result"]["contents"]["value"])

                pos_cn = _position_of(good_code, "let 半径", 5)
                hover_cn = lsp.request("textDocument/hover", {
                    "textDocument": {"uri": uri}, "position": pos_cn,
                })
                self.assertIn("Float", hover_cn["result"]["contents"]["value"])

                # 4. 跳转定义：本模块 add_one → 第 1 行（0-based）；跨模块 helper.twice → helper.ya 第 0 行
                def_local = lsp.request("textDocument/definition", {
                    "textDocument": {"uri": uri}, "position": pos_call,
                })
                self.assertEqual(def_local["result"]["uri"], uri)
                self.assertEqual(def_local["result"]["range"]["start"]["line"], 1)

                pos_cross = _position_of(good_code, "twice(", 2)
                def_cross = lsp.request("textDocument/definition", {
                    "textDocument": {"uri": uri}, "position": pos_cross,
                })
                self.assertIsNotNone(def_cross["result"])
                self.assertTrue(def_cross["result"]["uri"].endswith("helper.ya"), def_cross["result"])
                self.assertEqual(def_cross["result"]["range"]["start"]["line"], 0)

                # 5. 补全：全局包含关键字/内建函数/当前函数与变量；`word.` 后给字符串成员方法
                comp = lsp.request("textDocument/completion", {
                    "textDocument": {"uri": uri}, "position": {"line": 6, "character": 4},
                })
                labels = {item["label"] for item in comp["result"]}
                self.assertTrue({"fn", "print", "add_one", "word"}.issubset(labels), sorted(labels)[:20])

                # 在 "    word." 一行后补全（把第 6 行替换成 "    word." 再测成员补全）
                member_code = good_code[:good_code.index("    let value")] + "    word.\n}\n"
                lsp.notify("textDocument/didChange", {
                    "textDocument": {"uri": uri, "version": 3},
                    "contentChanges": [{"text": member_code}],
                })
                lsp.wait_for(lambda m: m.get("method") == "textDocument/publishDiagnostics"
                             and m["params"]["uri"].lower().replace("/private/var", "/var").replace("/users/", "/Users/") == uri.lower().replace("/private/var", "/var").replace("/users/", "/Users/"))
                m_lines = member_code.split("\n")
                dot_line = next(i for i, l in enumerate(m_lines) if l.strip() == "word.")
                comp_member = lsp.request("textDocument/completion", {
                    "textDocument": {"uri": uri},
                    "position": {"line": dot_line, "character": len("    word.")},
                })
                m_labels = {item["label"] for item in comp_member["result"]}
                self.assertIn("trim", m_labels)
                self.assertIn("split", m_labels)
                self.assertIn("to_int", m_labels)

            lsp.clear()
            self.assertEqual(lsp.close(), 0)
        finally:
            if lsp.proc.poll() is None:
                lsp.proc.kill()

    def test_multiple_diagnostics_and_quickfix_code_action(self) -> None:
        lsp = LspClient()
        try:
            init = lsp.request("initialize", {
                "processId": os.getpid(), "rootUri": ROOT.as_uri(), "capabilities": {},
            })
            self.assertTrue(init["result"]["capabilities"]["codeActionProvider"])
            with tempfile.TemporaryDirectory() as tmp:
                entry = Path(tmp) / "main.ya"
                entry.write_text("", encoding="utf-8")
                uri = entry.as_uri()
                code = 'fn main() {\n    let x = 1\n    x = 2\n    print(nope)\n}\n'
                lsp.notify("textDocument/didOpen", {
                    "textDocument": {"uri": uri, "languageId": "ya", "version": 1, "text": code},
                })
                msg = lsp.wait_for(lambda m: m.get("method") == "textDocument/publishDiagnostics"
                                   and m["params"]["uri"] == uri and m["params"]["diagnostics"])
                diags = msg["params"]["diagnostics"]
                self.assertEqual({d["code"] for d in diags}, {"E0403", "E0401"}, diags)
                act = lsp.request("textDocument/codeAction", {
                    "textDocument": {"uri": uri},
                    "range": diags[0]["range"] if diags[0]["code"] == "E0403" else {
                        "start": {"line": 2, "character": 4}, "end": {"line": 2, "character": 5},
                    },
                    "context": {"diagnostics": diags},
                })["result"]
                actions = [a for a in act if "var" in a["title"]]
                self.assertEqual(len(actions), 1, act)
                edit = actions[0]["edit"]["changes"][uri][0]
                self.assertEqual(edit["newText"], "var")
                fixed = code[:0] + "fn main() {\n    var x = 1\n    x = 2\n    print(nope)\n}\n"
                lsp.clear()
                lsp.notify("textDocument/didChange", {
                    "textDocument": {"uri": uri, "version": 2},
                    "contentChanges": [{"text": fixed}],
                })
                msg2 = lsp.wait_for(lambda m: m.get("method") == "textDocument/publishDiagnostics"
                                    and m["params"]["uri"] == uri and m["params"]["diagnostics"])
                codes2 = {d["code"] for d in msg2["params"]["diagnostics"]}
                self.assertEqual(codes2, {"E0401"}, msg2)
            self.assertEqual(lsp.close(), 0)
        finally:
            if lsp.proc.poll() is None:
                lsp.proc.kill()


class LspModuleCompletionAndSignatureTest(unittest.TestCase):
    def test_module_completion_signature_help_and_unknown_receiver(self) -> None:
        lsp = LspClient()
        try:
            init = lsp.request("initialize", {
                "processId": os.getpid(), "rootUri": ROOT.as_uri(), "capabilities": {},
            })
            caps = init["result"]["capabilities"]
            self.assertEqual(caps["signatureHelpProvider"]["triggerCharacters"], ["(", ","])
            with tempfile.TemporaryDirectory() as tmp:
                entry = Path(tmp) / "main.ya"
                uri = entry.as_uri()
                good = (
                    "use stdlib.text\n"
                    "fn add2(a: Int, b: Int) -> Int { a + b }\n"
                    "fn main() {\n"
                    "    let 半径 = 2.5\n"
                    '    let ok = text.to_int("12")\n'
                    "    print(add2(1, 2))\n"
                    "}\n"
                )
                lsp.notify("textDocument/didOpen", {
                    "textDocument": {"uri": uri, "languageId": "ya", "version": 1, "text": good},
                })
                lsp.wait_for(lambda m: m.get("method") == "textDocument/publishDiagnostics"
                             and m["params"]["uri"] == uri and m["params"]["diagnostics"] == [])
                broken = good.replace('text.to_int("12")', "text.")
                lsp.notify("textDocument/didChange", {
                    "textDocument": {"uri": uri, "version": 2},
                    "contentChanges": [{"text": broken}],
                })
                line = broken.split("\n").index("    let ok = text.")
                comp = lsp.request("textDocument/completion", {
                    "textDocument": {"uri": uri},
                    "position": {"line": line, "character": len("    let ok = text.")},
                })["result"]
                labels = {i["label"] for i in comp}
                self.assertTrue({"is_digits", "to_int", "join"}.issubset(labels), sorted(labels))
                details = [i.get("detail", "") for i in comp if i["label"] == "to_int"]
                self.assertIn("fn to_int(s: String) -> Result<Int, String>", details[0])

                sig_pos = _position_of(good, "add2(1, 2)", len("add2(1,"))
                sig = lsp.request("textDocument/signatureHelp", {
                    "textDocument": {"uri": uri}, "position": sig_pos,
                })["result"]
                self.assertEqual(sig["activeParameter"], 1, sig)
                self.assertIn("fn add2(a: Int, b: Int) -> Int", sig["signatures"][0]["label"])

                unknown = good.replace('text.to_int("12")', "不存在的变量.")
                lsp.notify("textDocument/didChange", {
                    "textDocument": {"uri": uri, "version": 3},
                    "contentChanges": [{"text": unknown}],
                })
                uline = unknown.split("\n").index("    let ok = 不存在的变量.")
                ucomp = lsp.request("textDocument/completion", {
                    "textDocument": {"uri": uri},
                    "position": {"line": uline, "character": len("    let ok = 不存在的变量.")},
                })["result"]
                self.assertEqual(ucomp, [], ucomp)
            self.assertEqual(lsp.close(), 0)
        finally:
            if lsp.proc.poll() is None:
                lsp.proc.kill()


if __name__ == "__main__":
    unittest.main()
