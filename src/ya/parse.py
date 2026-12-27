"""阶段 2：语法分析（parser）。

输入：Token 列表（来自 lex.tokenize）
输出：Program（语法树，节点定义见 nodes.py）

v0.1 语法：
    program    := fn_decl*
    fn_decl    := "fn" IDENT "(" params? ")" ("->" IDENT)? block
    params     := param ("," param)*
    param      := IDENT ":" IDENT
    block      := "{" stmt* "}"
    stmt       := var_decl | assign | return | while | for | expr_stmt
    var_decl   := ("let" | "var") IDENT (":" IDENT)? "=" expr
    assign     := IDENT "=" expr
    return     := "return" expr?
    while      := "while" expr block
    for        := "for" IDENT "in" expr block
    if         := "if" expr block ("else" (if | block))?
"""

from __future__ import annotations

from . import nodes as N
from .diagnostics import CompileError, Diagnostic, Span
from .lex import Token

_TYPE_NAMES = {"Int", "Float", "Bool", "String", "Void"}
_COMPARE = {"==", "!=", "<", "<=", ">", ">="}
_BLOCK_START = {"let", "var", "if", "while", "for", "return"}


def _sp(tok: Token) -> Span:
    return Span(tok.line, tok.column, max(1, tok.length))


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.toks = tokens
        self.i = 0

    # ---- 基础 ----

    def cur(self) -> Token:
        return self.toks[self.i]

    def prev(self) -> Token:
        return self.toks[self.i - 1]

    def at(self, kind: str) -> bool:
        return self.cur().kind == kind

    def at_kw(self, word: str) -> bool:
        t = self.cur()
        return t.kind == "KEYWORD" and t.text == word

    def advance(self) -> Token:
        t = self.toks[self.i]
        if t.kind != "EOF":
            self.i += 1
        return t

    def expect(self, kind: str, what: str, hint: str = "") -> Token:
        t = self.cur()
        if t.kind != kind:
            self.error_at(t, "E0202", f"这里应该是{what}，却遇到了{self._describe(t)}",
                          hint or f"在这里补上{what}。")
        return self.advance()

    def error_at(self, tok: Token, code: str, message: str, hint: str = "") -> None:
        raise CompileError([Diagnostic(code, message, _sp(tok), hint)])

    @staticmethod
    def _describe(t: Token) -> str:
        if t.kind == "EOF":
            return "文件末尾"
        return f"「{t.text}」"

    # ---- 顶层 ----

    def parse_program(self) -> N.Program:
        items: list[N.FnDecl] = []
        while not self.at("EOF"):
            if self.at_kw("fn"):
                items.append(self.parse_fn())
            elif self.at_kw("type") or self.at_kw("use") or self.at_kw("pub"):
                self.error_at(self.cur(), "E0205",
                              f"「{self.cur().text}」这项语法在 v0.1 还没有支持",
                              "v0.1 只支持函数；enum、导入与可见性修饰会在 v0.2 推出。")
            else:
                self.error_at(self.cur(), "E0203",
                              f"文件里只能写函数，这里却出现了 {self._describe(self.cur())}",
                              "用 fn 开头定义一个函数，例如 fn main() { }。")
        return N.Program(Span(1, 1, 1), items)

    def parse_fn(self) -> N.FnDecl:
        fn_tok = self.advance()  # fn
        name_tok = self._expect_name("函数名")
        self.expect("(", "左括号 (", "函数名后面要紧跟 (参数列表)。")
        params: list[N.Param] = []
        if not self.at(")"):
            while True:
                params.append(self.parse_param())
                if self.at(","):
                    self.advance()
                    continue
                break
        self.expect(")", "右括号 )", "参数列表写完后要补上 )。")
        ret: str | None = None
        ret_span: Span | None = None
        if self.at("->"):
            self.advance()
            t = self._expect_type("箭头 -> 后面应该写返回类型，例如 Int", "写成 -> Int 这样的形式。")
            ret = t.text
            ret_span = _sp(t)
        body = self.parse_block()
        return N.FnDecl(Span(fn_tok.line, fn_tok.column, 2), name_tok.text, _sp(name_tok), params, ret, ret_span, body)

    def _expect_type(self, missing_msg: str, missing_hint: str) -> Token:
        t = self.cur()
        if t.kind != "IDENT":
            self.error_at(t, "E0201", missing_msg, missing_hint)
        if self.toks[self.i + 1].kind == "<":
            generic = t.text
            self.error_at(t, "E0205", f"泛型类型 {generic}<...> 在 v0.1 还没有支持",
                          "Option、Result、List 这类泛型会在 v0.2 推出；v0.1 可用的类型有：Int、Float、Bool、String、Void。")
        if t.text not in _TYPE_NAMES:
            self.error_at(t, "E0304", f"不认识的类型「{t.text}」",
                          "v0.1 可用的类型有：Int、Float、Bool、String、Void。")
        self.advance()
        return t

    def _expect_name(self, what: str) -> Token:
        t = self.cur()
        if t.kind == "IDENT":
            return self.advance()
        if t.kind == "KEYWORD":
            self.error_at(t, "E0204", f"关键字「{t.text}」不能用作{what}",
                          "换一个名字，不要和关键字重名。")
        self.error_at(t, "E0201", f"这里应该写{what}，却遇到了{self._describe(t)}", f"补上{what}。")
        raise AssertionError("unreachable")

    def parse_param(self) -> N.Param:
        name = self._expect_name("参数名")
        self.expect(":", "冒号 :", "参数要写成 名字: 类型 的形式。")
        t = self._expect_type("冒号后面应该写参数的类型，例如 Int", "写成 n: Int 这样的形式。")
        return N.Param(Span(name.line, name.column, len(name.text)), name.text, _sp(name), t.text, _sp(t))

    # ---- 块与语句 ----

    def parse_block(self) -> N.Block:
        lbrace = self.cur()
        if not self.at("{"):
            self.error_at(lbrace, "E0202", f"这里应该是左花括号 {{，却遇到了{self._describe(lbrace)}",
                          "函数体和 if 的分支都要用 { } 括起来。")
        self.advance()
        items: list = []
        while not self.at("}"):
            if self.at("EOF"):
                self.error_at(lbrace, "E0202", "这个 { 没有配对的 }", "在代码块的末尾补上 }。")
            stmt = self.parse_stmt()
            if stmt is not None:
                items.append(stmt)
        self.advance()  # }
        return N.Block(_sp(lbrace), items)

    def parse_stmt(self):
        t = self.cur()
        if self.at_kw("let") or self.at_kw("var"):
            return self.parse_var_decl()
        if self.at_kw("return"):
            self.advance()
            if self.at("}") or self.at("EOF"):
                return N.ReturnStmt(_sp(t), None)
            return N.ReturnStmt(_sp(t), self.parse_expr())
        if self.at_kw("while"):
            self.advance()
            cond = self.parse_expr()
            body = self.parse_block()
            return N.WhileStmt(_sp(t), cond, body)
        if self.at_kw("for"):
            return self.parse_for()
        if self.at_kw("fn"):
            self.error_at(t, "E0205", "函数里不能再定义函数（v0.1 不支持嵌套函数）",
                          "把内层函数挪到文件最外层。")
        if self.at_kw("match"):
            self.error_at(t, "E0205", "match 匹配在 v0.1 还没有支持",
                          "v0.1 先用 if / else 判断；match 与枚举会在 v0.2 一起推出。")
        if self.at_kw("type") or self.at_kw("use"):
            self.error_at(t, "E0205", f"「{t.text}」这项语法在 v0.1 还没有支持",
                          "enum 与导入会在 v0.2 推出。")
        # 赋值语句： IDENT = expr
        if t.kind == "IDENT" and self.toks[self.i + 1].kind == "=":
            target = self.advance()
            self.advance()  # =
            value = self.parse_expr()
            self._optional_semicolon()
            ref = N.VarRef(_sp(target), target.text)
            return N.Assign(_sp(target), ref, value)
        expr = self.parse_expr()
        self._optional_semicolon()
        return N.ExprStmt(expr.span, expr)

    def _optional_semicolon(self) -> None:
        while self.at(";"):
            self.advance()

    def parse_var_decl(self) -> N.VarDecl:
        kw = self.advance()
        mutable = kw.text == "var"
        name = self._expect_name("变量名")
        annotation = None
        annotation_span = None
        if self.at(":"):
            self.advance()
            t = self._expect_type("冒号后面应该写类型，例如 Int", "写成 let x: Int = 1 这样的形式。")
            annotation = t.text
            annotation_span = _sp(t)
        if not self.at("="):
            self.error_at(self.cur(), "E0201", f"变量 {name.text} 还没有给初始值",
                          "写成 let 名字 = 值 的形式，例如 let count = 3。")
        self.advance()  # =
        if self.at("}") or self.at("EOF"):
            self.error_at(self.prev(), "E0201", "等号 = 后面缺少初始值", "在 = 后面写上一个值。")
        value = self.parse_expr()
        self._optional_semicolon()
        return N.VarDecl(Span(kw.line, kw.column, len(kw.text)), name.text, _sp(name),
                         mutable, annotation, annotation_span, value)

    def parse_for(self) -> N.ForRangeStmt:
        kw = self.advance()  # for
        v = self._expect_name("循环变量名")
        if not self.at_kw("in"):
            self.error_at(self.cur(), "E0202", f"这里应该是 in，却遇到了{self._describe(self.cur())}",
                          "写成 for i in 1..=10 { ... } 的形式。")
        self.advance()
        iterable = self.parse_expr()
        if not isinstance(iterable, N.RangeExpr):
            self.error_at(kw, "E0201", "for 后面要写一个区间，例如 1..=100",
                          "写成 for i in 1..=100 { ... } 的形式。")
        body = self.parse_block()
        var = N.VarDecl(Span(v.line, v.column, len(v.text)), v.text, _sp(v), False, None, None, None)
        return N.ForRangeStmt(_sp(kw), var, iterable, body)

    # ---- 表达式（优先级从低到高） ----

    def parse_expr(self) -> N.Node:
        return self.parse_range()

    def parse_range(self) -> N.Node:
        left = self.parse_or()
        if self.at("..="):
            op = self.advance()
            right = self.parse_or()
            return N.RangeExpr(Span(op.line, op.column, 3), left, right)
        if self.at(".."):
            self.error_at(self.cur(), "E0205", "半开区间 a..b 在 v0.1 还没有支持",
                          "v0.1 只支持闭区间 a..=b（含两端）；写成 0..=n - 1 可以达到同样的效果。")
        return left

    def parse_or(self) -> N.Node:
        node = self.parse_and()
        while self.at_kw("or"):
            op = self.advance()
            right = self.parse_and()
            node = N.Binary(_sp(op), "or", node, right)
        return node

    def parse_and(self) -> N.Node:
        node = self.parse_comparison()
        while self.at_kw("and"):
            op = self.advance()
            right = self.parse_comparison()
            node = N.Binary(_sp(op), "and", node, right)
        return node

    def parse_comparison(self) -> N.Node:
        node = self.parse_additive()
        while self.cur().kind in _COMPARE:
            op = self.advance()
            right = self.parse_additive()
            node = N.Binary(_sp(op), op.text, node, right)
        return node

    def parse_additive(self) -> N.Node:
        node = self.parse_multiplicative()
        while self.cur().kind in ("+", "-"):
            op = self.advance()
            right = self.parse_multiplicative()
            node = N.Binary(_sp(op), op.text, node, right)
        return node

    def parse_multiplicative(self) -> N.Node:
        node = self.parse_unary()
        while self.cur().kind in ("*", "/", "%"):
            op = self.advance()
            right = self.parse_unary()
            node = N.Binary(_sp(op), op.text, node, right)
        return node

    def parse_unary(self) -> N.Node:
        if self.at("-"):
            op = self.advance()
            return N.Unary(_sp(op), "-", self.parse_unary())
        if self.at_kw("not"):
            op = self.advance()
            return N.Unary(_sp(op), "not", self.parse_unary())
        return self.parse_postfix()

    def parse_postfix(self) -> N.Node:
        node = self.parse_primary()
        while self.at("."):
            dot = self.advance()
            name = self.cur()
            if name.kind != "IDENT":
                self.error_at(name, "E0201", "点号 . 后面应该写方法名，例如 fruits.len()",
                              "写成 值.方法名(参数) 的形式。")
            self.advance()
            if not self.at("("):
                self.error_at(self.cur(), "E0201", f"方法名 {name.text} 后面缺少 ( )",
                              f"写成 {name.text}(...) 的形式；v0.1 只支持方法调用。")
            args = self.parse_args()
            node = N.MethodCall(Span(dot.line, dot.column, 1), node, name.text, _sp(name), args)
        return node

    def parse_args(self) -> list[N.Node]:
        self.expect("(", "左括号 (")
        args: list[N.Node] = []
        if not self.at(")"):
            while True:
                args.append(self.parse_expr())
                if self.at(","):
                    self.advance()
                    continue
                break
        self.expect(")", "右括号 )", "参数写完后要补上 )。")
        return args

    def parse_primary(self) -> N.Node:
        t = self.cur()
        if t.kind == "INT":
            self.advance()
            return N.IntLit(_sp(t), t.value)
        if t.kind == "FLOAT":
            self.advance()
            return N.FloatLit(_sp(t), t.value)
        if t.kind == "STRING":
            self.advance()
            return self._string_lit(t)
        if t.kind == "KEYWORD" and t.text in ("true", "false"):
            self.advance()
            return N.BoolLit(_sp(t), t.text == "true")
        if t.kind == "KEYWORD" and t.text == "if":
            return self.parse_if()
        if t.kind == "KEYWORD" and t.text == "match":
            self.error_at(t, "E0205", "match 匹配在 v0.1 还没有支持",
                          "v0.1 先用 if / else 判断；match 与枚举会在 v0.2 一起推出。")
        if t.kind == "KEYWORD" and t.text in ("Some", "None", "Ok", "Err"):
            self.error_at(t, "E0205", f"「{t.text}」这种可选值写法在 v0.1 还没有支持",
                          "Option 与 Result 会在 v0.2 推出；v0.1 可以先用 if / else 处理特殊情况。")
        if t.kind == "[":
            self.error_at(t, "E0205", "列表字面量 [ ... ] 在 v0.1 还没有支持",
                          "v0.1 先用 Int、Float、Bool、String 四种基础类型；列表与遍历会在 v0.2 推出。")
        if t.kind == "IDENT":
            self.advance()
            if self.at("("):
                args = self.parse_args()
                return N.Call(_sp(t), t.text, _sp(t), args)
            return N.VarRef(_sp(t), t.text)
        if t.kind == "(":
            self.advance()
            inner = self.parse_expr()
            self.expect(")", "右括号 )", "补上配对的 )。")
            return inner
        if t.kind == "EOF":
            self.error_at(t, "E0201", "表达式没写完，已经到了文件末尾", "补全这个表达式。")
        if t.kind == "KEYWORD":
            self.error_at(t, "E0203", f"这里不应该出现关键字「{t.text}」", "检查是不是少写了等号或括号。")
        self.error_at(t, "E0201", f"这里应该是一个值或表达式，却遇到了{self._describe(t)}",
                      "可以写数字、文本、变量名或函数调用。")
        raise AssertionError("unreachable")

    def _string_lit(self, tok: Token) -> N.StringLit:
        parts: list[tuple] = []
        for part in tok.value:
            if part[0] == "text":
                parts.append(part)
            else:
                _, sub_tokens, brace_span = part
                sub = _Parser(sub_tokens)
                try:
                    expr = sub.parse_expr()
                    if not sub.at("EOF"):
                        raise CompileError([Diagnostic("E0203", "插值里的表达式有多余的内容", _sp(sub.cur()), "一个 { } 里只写一个表达式。")])
                except CompileError as err:
                    diag = err.diagnostics[0]
                    if diag.span is brace_span or diag.code == "E0203":
                        raise CompileError([Diagnostic(diag.code, diag.message, diag.span, diag.hint)])
                    raise
                parts.append(("expr", expr, brace_span))
        return N.StringLit(_sp(tok), parts)

    def parse_if(self) -> N.IfExpr:
        kw = self.advance()  # if
        cond = self.parse_expr()
        then_block = self.parse_block()
        else_branch = None
        if self.at_kw("else"):
            self.advance()
            if self.at_kw("if"):
                else_branch = self.parse_if()
            else:
                else_branch = self.parse_block()
        return N.IfExpr(_sp(kw), cond, then_block, else_branch)


def parse(tokens: list[Token]) -> N.Program:
    """把 Token 列表解析为语法树。遇到错误抛出 CompileError。"""
    return _Parser(tokens).parse_program()
