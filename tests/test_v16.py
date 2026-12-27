"""P2-4 回归测试：LSP references / prepareRename / rename / documentSymbol / formatting。

同时覆盖 LSP 对 P1/P2 新语法的语义支持：下标、复合赋值、嵌套模式、sort/sort_by、
新的 for 迭代类型、位运算与 **、新内建（join_text/print_err/...）与 stdlib.path。
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from ya.lsp import KEYWORDS, YLanguageServer, uri_to_path  # noqa: E402

HELPER_SRC = """pub type Color =
    | Red
    | Green(shade: Int)

pub type Point = { x: Int, y: Int }

pub trait Show {
    fn show(self) -> String
}

pub impl Show for Color {
    fn show(self) -> String {
        return match self {
            Red => "red"
            Green(shade) => "g" + shade.to_string()
        }
    }
}

pub impl Point {
    fn sum(self) -> Int {
        return self.x + self.y
    }
}

pub fn twice(n: Int) -> Int {
    return n * 2
}

pub fn label(c: Color) -> String {
    return c.show()
}
"""

MAIN_SRC = """use helper

fn paint(c: helper.Color) -> helper.Color {
    return c
}

fn main() {
    let c = helper.Green(2)
    let s = helper.twice(21)
    let p = helper.Point(x: 1, y: 2)
    print(paint(c))
    print(helper.label(c))
    print(s)
    print(p.sum())
    print(p.x)
    let again: helper.Color = helper.Green(3)
    print(paint(again))
    let nums = [3, 1, 2]
    print(nums.sort().len())
}
"""

# P1/P2 新语法：嵌套模式、let 解构、下标、复合赋值、位运算、**、sort/sort_by、
# for 遍历 HashMap/String、新内建与 stdlib.path。
NEW_SYNTAX_SRC = """use stdlib.path

type Inner = | A | B(n: Int)
type Outer = | Wrap(inner: Inner) | Empty

fn pick(o: Outer) -> Int {
    match o {
        Wrap(A) => 1
        Wrap(B(n)) => n
        Empty => 0
    }
}

fn build() -> String {
    let parts = ["a", "b"]
    let joined = join_text(parts, ",")
    var total = 0
    total += 2 ** 3
    total |= 1
    total <<= 2
    let xs = [3, 1, 2]
    let sorted = xs.sort()
    let by = xs.sort_by(fn(a, b) { a - b })
    let first = xs[0]
    var m: HashMap<String, Int> = HashMap()
    var acc = 0
    for k in m {
        acc += 1
    }
    for ch in "hi" {
        acc += 1
    }
    let abs = path.is_absolute("/x")
    print_err(joined)
    print(sorted, by, first, acc, abs, total)
    joined
}

fn main() {
    print(pick(Wrap(B(2))))
    print(build())
}
"""


def _position_of(code: str, needle: str, char_offset: int = 1) -> dict:
    pos = code.index(needle) + char_offset
    before = code[:pos]
    line0 = before.count("\n")
    last_nl = before.rfind("\n")
    col_text = code[last_nl + 1:pos]
    return {"line": line0, "character": len(col_text.encode("utf-16-le")) // 2}


def _locs(items: list[dict] | None) -> list[tuple[str, int, int]]:
    """把 references 结果压成 (文件名, 行, 列) 便于断言。"""
    out: list[tuple[str, int, int]] = []
    for item in items or []:
        start = item["range"]["start"]
        out.append((Path(uri_to_path(item["uri"])).name, start["line"], start["character"]))
    return out


class _Server:
    """进程内驱动 YLanguageServer（stdio 主循环调用的就是同一个 handle 入口）。"""

    def __init__(self) -> None:
        self.notifications: list[tuple[str, dict]] = []
        self.server = YLanguageServer(notify=lambda m, p: self.notifications.append((m, p)))
        self._id = 0
        self.caps = self.request("initialize", {
            "processId": os.getpid(), "rootUri": ROOT.as_uri(), "capabilities": {},
        })["result"]

    def request(self, method: str, params: dict) -> dict:
        self._id += 1
        return self.server.handle({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})

    def notify(self, method: str, params: dict) -> None:
        self.server.handle({"jsonrpc": "2.0", "method": method, "params": params})

    def open(self, path: Path, text: str | None = None) -> str:
        if text is None:
            text = path.read_text(encoding="utf-8")
        uri = path.resolve().as_uri()
        self.notify("textDocument/didOpen", {
            "textDocument": {"uri": uri, "languageId": "ya", "version": 1, "text": text},
        })
        return uri

    def diagnostics_counts(self) -> list[int]:
        return [len(p.get("diagnostics", []))
                for m, p in self.notifications if m == "textDocument/publishDiagnostics"]


class _Fixture(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.helper = self.dir / "helper.ya"
        self.helper.write_text(HELPER_SRC, encoding="utf-8", newline="\n")
        self.main = self.dir / "main.ya"
        self.main.write_text(MAIN_SRC, encoding="utf-8", newline="\n")
        self.syntax = self.dir / "syntax.ya"
        self.syntax.write_text(NEW_SYNTAX_SRC, encoding="utf-8", newline="\n")
        self.lsp = _Server()
        self.helper_uri = self.lsp.open(self.helper)
        self.main_uri = self.lsp.open(self.main)
        self.syntax_uri = self.lsp.open(self.syntax)

    # ---- 便捷封装 ----

    def references(self, uri: str, code: str, needle: str, offset: int = 1,
                   include_decl: bool = True) -> list[dict]:
        resp = self.lsp.request("textDocument/references", {
            "textDocument": {"uri": uri},
            "position": _position_of(code, needle, offset),
            "context": {"includeDeclaration": include_decl},
        })
        self.assertNotIn("error", resp, resp)
        return resp["result"] or []

    def prepare_rename(self, uri: str, code: str, needle: str, offset: int = 1):
        resp = self.lsp.request("textDocument/prepareRename", {
            "textDocument": {"uri": uri}, "position": _position_of(code, needle, offset),
        })
        self.assertNotIn("error", resp, resp)
        return resp["result"]

    def rename(self, uri: str, code: str, needle: str, new_name: str, offset: int = 1) -> dict:
        return self.lsp.request("textDocument/rename", {
            "textDocument": {"uri": uri},
            "position": _position_of(code, needle, offset),
            "newName": new_name,
        })

    @staticmethod
    def _change_counts(changes: dict) -> dict[str, int]:
        return {Path(uri_to_path(uri)).name: len(edits) for uri, edits in changes.items()}


class LspCapabilitiesAndSymbolsTest(_Fixture):
    def test_capabilities_declare_new_providers(self) -> None:
        caps = self.lsp.caps["capabilities"]
        self.assertTrue(caps["referencesProvider"])
        self.assertTrue(caps["renameProvider"]["prepareProvider"])
        self.assertTrue(caps["documentSymbolProvider"])
        self.assertTrue(caps["documentFormattingProvider"])
        # 原有能力不能退化
        self.assertTrue(caps["hoverProvider"])
        self.assertTrue(caps["definitionProvider"])
        self.assertTrue(caps["codeActionProvider"])
        self.assertEqual(caps["signatureHelpProvider"]["triggerCharacters"], ["(", ","])
        self.assertEqual(self.lsp.caps["serverInfo"]["version"], "0.9.0")

    def test_keyword_table_covers_trait_and_impl(self) -> None:
        self.assertEqual(len(KEYWORDS), 26)
        for word in ("trait", "impl", "break", "continue"):
            self.assertIn(word, KEYWORDS)

    def test_document_symbol_tree(self) -> None:
        resp = self.lsp.request("textDocument/documentSymbol", {"textDocument": {"uri": self.helper_uri}})
        self.assertNotIn("error", resp, resp)
        symbols = resp["result"]
        by_name = {s["name"]: s for s in symbols}
        self.assertEqual(
            list(by_name),
            ["Color", "Point", "Show", "impl Show for Color", "impl Point", "twice", "label"],
        )
        self.assertEqual(by_name["Color"]["kind"], 13)
        self.assertEqual([c["name"] for c in by_name["Color"]["children"]], ["Red", "Green"])
        self.assertEqual(by_name["Color"]["children"][1]["detail"], "(shade: Int)")
        self.assertEqual(by_name["Point"]["kind"], 23)
        self.assertEqual([c["name"] for c in by_name["Point"]["children"]], ["x", "y"])
        self.assertEqual(by_name["Point"]["children"][0]["kind"], 8)
        self.assertEqual(by_name["Show"]["kind"], 11)
        self.assertEqual([c["name"] for c in by_name["Show"]["children"]], ["show"])
        self.assertEqual(by_name["twice"]["kind"], 12)
        self.assertEqual(by_name["twice"]["detail"], "fn twice(n: Int) -> Int")
        for sym in symbols:
            for child in sym.get("children") or []:
                self.assertLessEqual(sym["range"]["start"]["line"], child["range"]["start"]["line"])
            sel, rng = sym["selectionRange"], sym["range"]
            self.assertLessEqual(
                (rng["start"]["line"], rng["start"]["character"]),
                (sel["start"]["line"], sel["start"]["character"]),
            )
            self.assertLessEqual(
                (sel["end"]["line"], sel["end"]["character"]),
                (rng["end"]["line"], rng["end"]["character"]),
            )

    def test_all_fixtures_compile_without_diagnostics(self) -> None:
        counts = self.lsp.diagnostics_counts()
        self.assertTrue(counts)
        self.assertEqual(set(counts), {0}, self.lsp.notifications)


class LspReferencesTest(_Fixture):
    def test_local_variable_and_parameter(self) -> None:
        local = _locs(self.references(self.main_uri, MAIN_SRC, "let c = ", 5))
        self.assertEqual(local, [("main.ya", 7, 8), ("main.ya", 10, 16), ("main.ya", 11, 23)])
        param = _locs(self.references(self.main_uri, MAIN_SRC, "fn paint(c:", 9))
        self.assertEqual(param, [("main.ya", 2, 9), ("main.ya", 3, 11)])

    def test_cross_module_function_and_constructor(self) -> None:
        twice = _locs(self.references(self.main_uri, MAIN_SRC, "twice(21)", 2))
        self.assertEqual(twice, [("helper.ya", 25, 7), ("main.ya", 8, 19)])
        # 构造器：声明 + 模式 + 两处调用都要算上
        green = _locs(self.references(self.main_uri, MAIN_SRC, "Green(2)", 2))
        self.assertEqual(
            green,
            [("helper.ya", 2, 6), ("helper.ya", 14, 12), ("main.ya", 7, 19), ("main.ya", 15, 37)],
        )

    def test_type_from_annotation_position(self) -> None:
        color = _locs(self.references(self.main_uri, MAIN_SRC, "helper.Color) ->", 8))
        self.assertEqual(
            color,
            [("helper.ya", 0, 9), ("helper.ya", 10, 18), ("helper.ya", 29, 16),
             ("main.ya", 2, 19), ("main.ya", 2, 36), ("main.ya", 15, 22)],
        )

    def test_methods_trait_and_instance_call(self) -> None:
        show = _locs(self.references(self.helper_uri, HELPER_SRC, "fn show(self) -> String", 4))
        self.assertEqual(show, [("helper.ya", 7, 7), ("helper.ya", 11, 7), ("helper.ya", 30, 13)])
        # 实例方法调用没有符号，靠接收者类型定位
        total = _locs(self.references(self.main_uri, MAIN_SRC, "sum()", 1))
        self.assertEqual(total, [("helper.ya", 20, 7), ("main.ya", 13, 12)])

    def test_include_declaration_false_drops_declaration(self) -> None:
        with_decl = _locs(self.references(self.main_uri, MAIN_SRC, "twice(21)", 2))
        without = _locs(self.references(self.main_uri, MAIN_SRC, "twice(21)", 2, include_decl=False))
        self.assertEqual(with_decl, [("helper.ya", 25, 7), ("main.ya", 8, 19)])
        self.assertEqual(without, [("main.ya", 8, 19)])

    def test_unsupported_targets_return_empty(self) -> None:
        self.assertEqual(self.references(self.main_uri, MAIN_SRC, "print(paint", 2), [])
        self.assertEqual(self.references(self.main_uri, MAIN_SRC, "p.x", 2), [])


class LspRenameTest(_Fixture):
    def test_prepare_rename_supported_and_unsupported(self) -> None:
        ann = self.prepare_rename(self.main_uri, MAIN_SRC, "helper.Color) ->", 8)
        self.assertEqual(ann["placeholder"], "Color")
        self.assertEqual(ann["range"]["start"], {"line": 2, "character": 19})
        self.assertEqual(ann["range"]["end"], {"line": 2, "character": 24})
        # 记录字段、self 参数、内建函数都不支持改名
        self.assertIsNone(self.prepare_rename(self.main_uri, MAIN_SRC, "p.x", 2))
        self.assertIsNone(self.prepare_rename(self.helper_uri, HELPER_SRC, "fn sum(self)", 8))
        self.assertIsNone(self.prepare_rename(self.main_uri, MAIN_SRC, "print(paint", 2))

    def test_rename_function_across_files(self) -> None:
        resp = self.rename(self.main_uri, MAIN_SRC, "twice(21)", "double", 2)
        self.assertNotIn("error", resp, resp)
        changes = resp["result"]["changes"]
        self.assertEqual(self._change_counts(changes), {"helper.ya": 1, "main.ya": 1})
        for edits in changes.values():
            for edit in edits:
                self.assertEqual(edit["newText"], "double")

    def test_rename_constructor_type_and_method(self) -> None:
        green = self.rename(self.main_uri, MAIN_SRC, "Green(2)", "Emerald", 2)
        self.assertEqual(self._change_counts(green["result"]["changes"]),
                         {"helper.ya": 2, "main.ya": 2})

        hue = self.rename(self.main_uri, MAIN_SRC, "helper.Color) ->", "Hue", 8)
        self.assertEqual(self._change_counts(hue["result"]["changes"]),
                         {"helper.ya": 3, "main.ya": 3})

        total = self.rename(self.main_uri, MAIN_SRC, "sum()", "total", 1)
        self.assertEqual(self._change_counts(total["result"]["changes"]),
                         {"helper.ya": 1, "main.ya": 1})

        render = self.rename(self.helper_uri, HELPER_SRC, "fn show(self) -> String", "render", 4)
        self.assertEqual(self._change_counts(render["result"]["changes"]), {"helper.ya": 3})

    def test_rename_rejects_keyword_and_invalid_name(self) -> None:
        keyword = self.rename(self.main_uri, MAIN_SRC, "twice(21)", "match", 2)
        self.assertEqual(keyword["error"]["code"], -32602)
        self.assertIn("match", keyword["error"]["message"])
        bad = self.rename(self.main_uri, MAIN_SRC, "twice(21)", "1abc", 2)
        self.assertEqual(bad["error"]["code"], -32602)
        self.assertIn("1abc", bad["error"]["message"])
        reserved = self.rename(self.main_uri, MAIN_SRC, "twice(21)", "self", 2)
        self.assertEqual(reserved["error"]["code"], -32602)

    def test_rename_unsupported_target_returns_null(self) -> None:
        resp = self.rename(self.main_uri, MAIN_SRC, "p.x", "px", 2)
        self.assertNotIn("error", resp, resp)
        self.assertIsNone(resp["result"])


class LspFormattingTest(_Fixture):
    def test_unformatted_already_formatted_and_broken(self) -> None:
        ugly = "fn  main( ){\nlet   x=1\n    print( x )\n}\n"
        ugly_uri = self.lsp.open(self.dir / "ugly.ya", ugly)
        resp = self.lsp.request("textDocument/formatting", {"textDocument": {"uri": ugly_uri}})
        edits = resp["result"]
        self.assertEqual(len(edits), 1)
        self.assertEqual(edits[0]["range"]["start"], {"line": 0, "character": 0})
        self.assertEqual(edits[0]["newText"], "fn main() {\n    let x = 1\n    print(x)\n}\n")

        same = self.lsp.request("textDocument/formatting", {"textDocument": {"uri": self.main_uri}})
        self.assertEqual(same["result"], [])

        broken_uri = self.lsp.open(self.dir / "broken.ya", "fn main( {\n")
        broken = self.lsp.request("textDocument/formatting", {"textDocument": {"uri": broken_uri}})
        self.assertEqual(broken["result"], [])

    def test_formatting_preserves_crlf(self) -> None:
        crlf = "fn  main( ){\r\nlet   x=1\r\n}\r\n"
        uri = self.lsp.open(self.dir / "crlf.ya", crlf)
        resp = self.lsp.request("textDocument/formatting", {"textDocument": {"uri": uri}})
        edits = resp["result"]
        self.assertEqual(len(edits), 1)
        new_text = edits[0]["newText"]
        self.assertIn("\r\n", new_text)
        self.assertNotIn("\n", new_text.replace("\r\n", ""))


class LspNewSyntaxTest(_Fixture):
    def test_references_on_new_syntax(self) -> None:
        # 嵌套模式里的构造器：声明 + 嵌套模式 + 调用
        nested = _locs(self.references(self.syntax_uri, NEW_SYNTAX_SRC, "Wrap(B(n))", 6))
        self.assertEqual(nested, [("syntax.ya", 2, 19), ("syntax.ya", 8, 13), ("syntax.ya", 39, 20)])
        # 复合赋值（+= |= <<=）与 ** 表达式里的变量
        total = _locs(self.references(self.syntax_uri, NEW_SYNTAX_SRC, "var total = 0", 5))
        self.assertEqual(
            total,
            [("syntax.ya", 16, 8), ("syntax.ya", 17, 4), ("syntax.ya", 18, 4),
             ("syntax.ya", 19, 4), ("syntax.ya", 34, 39)],
        )
        # 下标 + sort + sort_by
        xs = _locs(self.references(self.syntax_uri, NEW_SYNTAX_SRC, "let xs = [3", 5))
        self.assertEqual(
            xs,
            [("syntax.ya", 20, 8), ("syntax.ya", 21, 17), ("syntax.ya", 22, 13), ("syntax.ya", 23, 16)],
        )
        # 两个 for（HashMap / String）循环体里的同一个变量
        acc = _locs(self.references(self.syntax_uri, NEW_SYNTAX_SRC, "var acc = 0", 5))
        self.assertEqual(
            acc,
            [("syntax.ya", 25, 8), ("syntax.ya", 27, 8), ("syntax.ya", 30, 8), ("syntax.ya", 34, 29)],
        )

    def test_rename_on_new_syntax(self) -> None:
        resp = self.rename(self.syntax_uri, NEW_SYNTAX_SRC, "Wrap(B(n))", "Bee", 6)
        self.assertNotIn("error", resp, resp)
        self.assertEqual(self._change_counts(resp["result"]["changes"]), {"syntax.ya": 3})

    def test_hover_completion_and_definition_on_new_syntax(self) -> None:
        hover = self.lsp.request("textDocument/hover", {
            "textDocument": {"uri": self.syntax_uri},
            "position": _position_of(NEW_SYNTAX_SRC, "join_text(parts", 3),
        })["result"]
        self.assertIn("join_text(parts: List<String>, sep: String) -> String", hover["contents"]["value"])

        comp = self.lsp.request("textDocument/completion", {
            "textDocument": {"uri": self.syntax_uri},
            "position": _position_of(NEW_SYNTAX_SRC, "xs.sort()", 3),
        })["result"]
        labels = {item["label"] for item in comp}
        self.assertTrue({"sort", "sort_by", "len", "push"}.issubset(labels), sorted(labels))
        detail = {item["label"]: item.get("detail", "") for item in comp}
        self.assertIn("sort_by(cmp:", detail["sort_by"])

        path_comp = self.lsp.request("textDocument/completion", {
            "textDocument": {"uri": self.syntax_uri},
            "position": _position_of(NEW_SYNTAX_SRC, "path.is_absolute", 5),
        })["result"]
        self.assertTrue({"is_absolute", "join", "dirname"}.issubset({i["label"] for i in path_comp}))

        definition = self.lsp.request("textDocument/definition", {
            "textDocument": {"uri": self.syntax_uri},
            "position": _position_of(NEW_SYNTAX_SRC, "path.is_absolute", 7),
        })["result"]
        self.assertTrue(definition["uri"].endswith("path.ya"), definition)
        self.assertTrue(Path(uri_to_path(definition["uri"])).exists())

    def test_annotation_hover_and_definition(self) -> None:
        hover = self.lsp.request("textDocument/hover", {
            "textDocument": {"uri": self.main_uri},
            "position": _position_of(MAIN_SRC, "helper.Color) ->", 8),
        })["result"]
        self.assertIn("type Color", hover["contents"]["value"])
        self.assertEqual(hover["range"]["start"], {"line": 2, "character": 19})

        definition = self.lsp.request("textDocument/definition", {
            "textDocument": {"uri": self.main_uri},
            "position": _position_of(MAIN_SRC, "helper.Color) ->", 8),
        })["result"]
        self.assertTrue(definition["uri"].endswith("helper.ya"), definition)
        self.assertEqual(definition["range"]["start"], {"line": 0, "character": 9})


if __name__ == "__main__":
    unittest.main()
