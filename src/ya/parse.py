"""阶段 2：语法分析（parser）。

输入：Token 列表（来自 lex.tokenize）
输出：Program（语法树，节点定义见 nodes.py）

v0.2 语法：
    program    := top_item*
    top_item   := ("pub")? fn_decl | ("pub")? type_decl | use_decl
    fn_decl    := "fn" IDENT "(" params? ")" ("->" type)? block
    type_decl  := "type" IDENT "=" enum_body | record_body
    enum_body  := ("|" variant)+
    variant    := IDENT ("(" field ("," field)* ")")?
    record_body:= "{" field ("," field)* "}"
    field      := IDENT ":" type
    use_decl   := "use" IDENT ("." IDENT)*
    type       := IDENT ("<" type ("," type)* ">")? | IDENT "." IDENT
    block      := "{" stmt* "}"
    stmt       := var_decl | assign | return | while | for | expr_stmt
    for        := "for" IDENT "in" (range | expr) block
    range      := expr "..=" expr | expr ".." expr
    match      := "match" expr "{" arm+ "}"
    arm        := pattern "=>" (expr | block)
    pattern    := IDENT ("(" IDENT ("," IDENT)* ")")? | "_"
    表达式优先级（低→高）：or / and / 比较 / 加减 / 乘除 / 一元 / 成员 / 基本
"""

from __future__ import annotations

from . import nodes as N
from .diagnostics import CompileError, Diagnostic, Span
from .lex import Token

_TYPE_NAMES = {"Int", "Float", "Bool", "String", "Void"}
_COMPARE = {"==", "!=", "<", "<=", ">", ">="}
_CONSTRUCTORS = {"Some", "None", "Ok", "Err"}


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
        items: list = []
        while not self.at("EOF"):
            if self.at_kw("use"):
                items.append(self.parse_use())
            elif self.at_kw("pub"):
                self.advance()
                if self.at_kw("fn"):
                    fn = self.parse_fn()
                    fn.pub = True
                    items.append(fn)
                elif self.at_kw("type"):
                    td = self.parse_type()
                    td.pub = True
                    items.append(td)
                elif self.at_kw("trait"):
                    td = self.parse_trait()
                    td.pub = True
                    items.append(td)
                elif self.at_kw("impl"):
                    im = self.parse_impl()
                    im.pub = True
                    items.append(im)
                else:
                    self.error_at(self.cur(), "E0203", "pub 后面只能跟 fn、type、trait 或 impl",
                                  "写成 pub fn 名字(...) { ... }、pub type 名字 = ... 或 pub trait 名字 { ... } 的形式。")
            elif self.at_kw("fn"):
                items.append(self.parse_fn())
            elif self.at_kw("type"):
                items.append(self.parse_type())
            elif self.at_kw("trait"):
                items.append(self.parse_trait())
            elif self.at_kw("impl"):
                items.append(self.parse_impl())
            else:
                self.error_at(self.cur(), "E0203",
                              f"文件最外层只能写函数、type/trait/impl 声明和 use 导入，这里却出现了 {self._describe(self.cur())}",
                              "用 fn 开头定义函数；声明类型用 type，声明接口用 trait，为类型写方法用 impl，导入模块用 use。")
        return N.Program(Span(1, 1, 1), items)

    def parse_repl_program(self) -> N.Program:
        """REPL 模式：顶层除了 fn/type/use，还能直接写语句与表达式。"""
        items: list = []
        while not self.at("EOF"):
            if self.at_kw("use"):
                items.append(self.parse_use())
            elif self.at_kw("pub"):
                self.advance()
                if self.at_kw("fn"):
                    fn = self.parse_fn()
                    fn.pub = True
                    items.append(fn)
                elif self.at_kw("type"):
                    td = self.parse_type()
                    td.pub = True
                    items.append(td)
                elif self.at_kw("trait"):
                    td = self.parse_trait()
                    td.pub = True
                    items.append(td)
                elif self.at_kw("impl"):
                    im = self.parse_impl()
                    im.pub = True
                    items.append(im)
                else:
                    self.error_at(self.cur(), "E0203", "pub 后面只能跟 fn、type、trait 或 impl",
                                  "写成 pub fn 名字(...) { ... }、pub type 名字 = ... 或 pub trait 名字 { ... } 的形式。")
            elif self.at_kw("fn"):
                items.append(self.parse_fn())
            elif self.at_kw("type"):
                items.append(self.parse_type())
            elif self.at_kw("trait"):
                items.append(self.parse_trait())
            elif self.at_kw("impl"):
                items.append(self.parse_impl())
            else:
                stmt = self.parse_stmt()
                if stmt is not None:
                    items.append(stmt)
        return N.Program(Span(1, 1, 1), items)

    def parse_use(self) -> N.UseDecl:
        kw = self.advance()  # use
        first = self._expect_name("模块名")
        path = [first.text]
        spans = [_sp(first)]
        while self.at("."):
            self.advance()
            seg = self._expect_name("模块名")
            path.append(seg.text)
            spans.append(_sp(seg))
        whole = Span(first.line, first.column,
                     spans[-1].column + spans[-1].length - first.column)
        return N.UseDecl(_sp(kw), path, whole)

    def parse_type(self) -> N.TypeDecl:
        kw = self.advance()  # type
        name = self._expect_name("类型名")
        type_params = self._parse_type_params()
        self.expect("=", "等号 =", "类型声明要写成 type 名字 = ... 的形式。")
        variants: list[N.Variant] = []
        fields: list[tuple[str, Span, str, Span]] = []
        if self.at("|"):
            kind = "enum"
            while self.at("|"):
                self.advance()
                vname = self._expect_name("分支名")
                vfields: list[tuple[str, Span, str, Span]] = []
                if self.at("("):
                    self.advance()
                    if not self.at(")"):
                        while True:
                            vfields.append(self._parse_field())
                            if self.at(","):
                                self.advance()
                                continue
                            break
                    self.expect(")", "右括号 )", "分支字段写完后要补上 )。")
                variants.append(N.Variant(_sp(vname), vname.text, _sp(vname), vfields))
        elif self.at("{"):
            kind = "record"
            self.advance()
            if not self.at("}"):
                while True:
                    fields.append(self._parse_field())
                    if self.at(","):
                        self.advance()
                        if self.at("}"):
                            break
                        continue
                    break
            self.expect("}", "右花括号 }", "记录字段写完后要补上 }。")
        else:
            self.error_at(self.cur(), "E0201",
                          "等号后面应该写枚举分支（| 开头）或记录字段（{ } 括起来）",
                          "例如 type Color = | Red | Green，或 type Person = { name: String }。")
            raise AssertionError("unreachable")
        return N.TypeDecl(_sp(kw), name.text, _sp(name), kind, variants, fields,
                          type_params=type_params)

    def _parse_type_params(self) -> list[str]:
        """解析泛型参数列表 <T, U>，没有则返回空列表。"""
        if not self.at("<"):
            return []
        self.advance()
        params: list[str] = []
        while True:
            t = self._expect_name("泛型参数名")
            if t.text in params:
                self.error_at(t, "E0402", f"泛型参数「{t.text}」重复了", "每个泛型参数只写一次。")
            params.append(t.text)
            if self.at(","):
                self.advance()
                if self.at(">"):
                    break
                continue
            break
        self.expect(">", "右尖括号 >", "泛型参数写完后要补上 >，例如 Box<T>。")
        return params

    def _parse_where(self) -> list[tuple[str, str]]:
        """解析可选的 where T: Trait, U: Trait 约束。"""
        constraints: list[tuple[str, str]] = []
        if not (self.cur().kind == "IDENT" and self.cur().text == "where"):
            return constraints
        self.advance()
        while True:
            t = self._expect_name("类型参数名")
            self.expect(":", "冒号 :", "约束写成 T: Trait 的形式。")
            trait = self._expect_name("接口名")
            constraints.append((t.text, trait.text))
            # 支持 T: A + B
            while self.at("+") or self.cur().kind == "IDENT" and self.cur().text == "plus":
                self.advance()
                more = self._expect_name("接口名")
                constraints.append((t.text, more.text))
            if self.at(","):
                self.advance()
                continue
            break
        return constraints

    def parse_trait(self) -> N.TraitDecl:
        kw = self.advance()  # trait
        name = self._expect_name("接口名")
        self.expect("{", "左花括号 {", "接口写成 trait 名字 { fn 方法(...) -> 类型 ... }。")
        methods: list[N.TraitMethod] = []
        while not self.at("}"):
            if self.at("EOF"):
                self.error_at(kw, "E0202", "trait 的 { 没有配对的 }", "在接口方法写完后补上 }。")
            if not self.at_kw("fn"):
                self.error_at(self.cur(), "E0203", "接口里只能写 fn 方法签名",
                              "写成 fn 方法名(self) -> 返回类型；不需要写方法体。")
            fn_tok = self.advance()
            mname = self._expect_name("方法名")
            self.expect("(", "左括号 (", "方法名后面要紧跟 (参数列表)。")
            params: list[N.Param] = []
            if not self.at(")"):
                while True:
                    params.append(self.parse_param(optional_type=True, allow_self=True))
                    if self.at(","):
                        self.advance()
                        continue
                    break
            self.expect(")", "右括号 )", "参数列表写完后要补上 )。")
            ret: str | None = None
            ret_span: Span | None = None
            if self.at("->"):
                self.advance()
                ret, ret_span = self._parse_type()
            self._optional_semicolon()
            methods.append(N.TraitMethod(Span(fn_tok.line, fn_tok.column, 2), mname.text,
                                         _sp(mname), params, ret, ret_span))
        self.advance()  # }
        return N.TraitDecl(_sp(kw), name.text, _sp(name), methods)

    def _parse_type_ref(self) -> tuple[str, Span]:
        """解析 impl 里引用的类型（可带泛型实参）。"""
        return self._parse_type()

    def parse_impl(self) -> N.ImplDecl:
        kw = self.advance()  # impl
        type_params = self._parse_type_params()
        first, first_span = self._parse_type_ref()
        trait_name: str | None = None
        trait_span: Span | None = None
        if self.at_kw("for"):
            self.advance()
            trait_name, trait_span = first, first_span
            type_name, type_span = self._parse_type_ref()
        else:
            type_name, type_span = first, first_span
        self.expect("{", "左花括号 {", "impl 块写成 impl 类型 { fn 方法(...) { ... } }。")
        methods: list[N.FnDecl] = []
        while not self.at("}"):
            if self.at("EOF"):
                self.error_at(kw, "E0202", "impl 的 { 没有配对的 }", "在方法写完后补上 }。")
            if not self.at_kw("fn"):
                self.error_at(self.cur(), "E0203", "impl 里只能写 fn 方法",
                              "写成 fn 方法名(self, ...) { ... }。")
            methods.append(self.parse_fn(allow_pub=False))
        self.advance()  # }
        return N.ImplDecl(_sp(kw), trait_name, trait_span, type_name, type_span,
                          methods, type_params=type_params)

    def _parse_field(self) -> tuple[str, Span, str, Span]:
        fname = self._expect_name("字段名")
        self.expect(":", "冒号 :", "字段要写成 名字: 类型 的形式。")
        ty_text, ty_span = self._parse_type()
        return (fname.text, _sp(fname), ty_text, ty_span)

    def parse_fn(self, allow_pub: bool = True) -> N.FnDecl:
        fn_tok = self.advance()  # fn
        name_tok = self._expect_name("函数名")
        type_params = self._parse_type_params()
        self.expect("(", "左括号 (", "函数名后面要紧跟 (参数列表)。")
        params: list[N.Param] = []
        if not self.at(")"):
            while True:
                params.append(self.parse_param(allow_self=True))
                if self.at(","):
                    self.advance()
                    continue
                break
        self.expect(")", "右括号 )", "参数列表写完后要补上 )。")
        ret: str | None = None
        ret_span: Span | None = None
        if self.at("->"):
            self.advance()
            ret, ret_span = self._parse_type()
        constraints = self._parse_where()
        body = self.parse_block()
        return N.FnDecl(Span(fn_tok.line, fn_tok.column, 2), name_tok.text, _sp(name_tok),
                        params, ret, ret_span, body,
                        type_params=type_params, constraints=constraints)

    def _parse_type(self) -> tuple[str, Span]:
        """解析一个类型名，返回 (规范化文本, 覆盖整个类型的 span)。"""
        t = self.cur()
        if t.kind == "KEYWORD" and t.text == "fn":
            # 函数类型：fn(Int, String) -> Bool
            self.advance()
            self.expect("(", "左括号 (", "函数类型写成 fn(参数类型, ...) -> 返回类型。")
            params: list[str] = []
            if not self.at(")"):
                while True:
                    p, _ = self._parse_type()
                    params.append(p)
                    if self.at(","):
                        self.advance()
                        if self.at(")"):
                            break
                        continue
                    break
            close = self.expect(")", "右括号 )", "函数类型的参数列表要补上 )。")
            ret = "Void"
            end_col = close.column + close.length
            if self.at("->"):
                self.advance()
                ret, ret_span = self._parse_type()
                end_col = ret_span.column + ret_span.length
            return "fn(" + ",".join(params) + ")->" + ret, Span(t.line, t.column, end_col - t.column)
        if t.kind != "IDENT":
            self.error_at(t, "E0201", "这里应该写一个类型名，例如 Int",
                          "可用的类型：Int、Float、Bool、String，以及 List<T>、Option<T>、Result<T,E>、fn(参数类型) -> 返回类型 和自己声明的类型。")
        self.advance()
        text = t.text
        end = _sp(t)
        if self.at("."):
            self.advance()
            seg = self._expect_name("类型名")
            text = text + "." + seg.text
            end = _sp(seg)
        if self.at("<"):
            self.advance()
            args: list[str] = []
            last = end
            while True:
                arg_text, arg_span = self._parse_type()
                args.append(arg_text)
                last = arg_span
                if self.at(","):
                    self.advance()
                    continue
                break
            gt = self.expect(">", "右尖括号 >", "泛型参数写完后要补上 >，例如 Option<Int>。")
            text = text + "<" + ",".join(args) + ">"
            end = Span(t.line, t.column, gt.column + gt.length - t.column)
        return text, end

    def _expect_name(self, what: str) -> Token:
        t = self.cur()
        if t.kind == "IDENT":
            return self.advance()
        if t.kind == "KEYWORD":
            self.error_at(t, "E0204", f"关键字「{t.text}」不能用作{what}",
                          "换一个名字，不要和关键字重名。")
        self.error_at(t, "E0201", f"这里应该写{what}，却遇到了{self._describe(t)}", f"补上{what}。")
        raise AssertionError("unreachable")

    def parse_param(self, optional_type: bool = False, allow_self: bool = False) -> N.Param:
        name = self._expect_name("参数名")
        if allow_self and name.text == "self" and not self.at(":"):
            return N.Param(Span(name.line, name.column, len(name.text)), name.text,
                           _sp(name), "", _sp(name), is_self=True)
        if optional_type and not self.at(":"):
            return N.Param(Span(name.line, name.column, len(name.text)), name.text,
                           _sp(name), "", _sp(name))
        self.expect(":", "冒号 :", "参数要写成 名字: 类型 的形式。")
        ty_text, ty_span = self._parse_type()
        return N.Param(Span(name.line, name.column, len(name.text)), name.text, _sp(name),
                       ty_text, ty_span, is_self=(allow_self and name.text == "self"))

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
        if self.at_kw("break") or self.at_kw("continue"):
            self.advance()
            self._optional_semicolon()
            return N.BreakStmt(_sp(t)) if t.text == "break" else N.ContinueStmt(_sp(t))
        if self.at_kw("while"):
            self.advance()
            cond = self.parse_expr()
            body = self.parse_block()
            return N.WhileStmt(_sp(t), cond, body)
        if self.at_kw("for"):
            return self.parse_for()
        if self.at_kw("fn"):
            # 函数体里可以写局部函数：fn helper(...) { ... }；
            # 不想起名字时写匿名函数表达式 fn(x: Int) -> Int { ... }。
            if self.toks[self.i + 1].kind == "IDENT":
                return self.parse_fn()
            # 匿名函数当作表达式语句
        if self.at_kw("type") or self.at_kw("use") or self.at_kw("pub"):
            self.error_at(t, "E0203", f"「{t.text}」只能写在文件最外层",
                          "把这条声明挪到所有函数外面。")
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
            annotation, annotation_span = self._parse_type()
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
                          "写成 for i in 1..=10 { ... } 或 for x in 列表 { ... } 的形式。")
        self.advance()
        iterable = self.parse_expr()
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
            return N.RangeExpr(Span(op.line, op.column, 3), left, right, inclusive=True)
        if self.at(".."):
            op = self.advance()
            right = self.parse_or()
            return N.RangeExpr(Span(op.line, op.column, 2), left, right, inclusive=False)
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
        """比较运算层级处理 not：not 的优先级低于比较、高于 and/or。"""
        if self.at_kw("not"):
            op = self.advance()
            return N.Unary(_sp(op), "not", self.parse_comparison())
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
        return self.parse_postfix()

    def parse_postfix(self) -> N.Node:
        node = self.parse_primary()
        while (self.at(".") or self.at("?") or self.at("(")
               or (self.cur().kind == "IDENT" and self.cur().text == "with"
                   and self.toks[self.i + 1].kind == "{")):
            if self.at("("):
                args = self.parse_args()
                node = N.CallExpr(node.span, node, args)
                continue
            if self.at("?"):
                q = self.advance()
                node = N.TryExpr(_sp(q), node)
                continue
            if self.cur().kind == "IDENT" and self.cur().text == "with":
                w = self.advance()
                self.expect("{", "左花括号 {", "记录更新写成 记录 with { 字段: 新值, ... }。")
                updates: list[tuple[str, Span, N.Node]] = []
                if not self.at("}"):
                    while True:
                        fname = self._expect_name("字段名")
                        self.expect(":", "冒号 :", "更新字段写成 字段名: 新值。")
                        value = self.parse_expr()
                        updates.append((fname.text, _sp(fname), value))
                        if self.at(","):
                            self.advance()
                            if self.at("}"):
                                break
                            continue
                        break
                close = self.expect("}", "右花括号 }", "记录更新的字段写完后要补上 }。")
                _ = (w, close)
                node = N.RecordUpdate(_sp(w), node, updates)
                continue
            dot = self.advance()
            name = self.cur()
            if name.kind != "IDENT":
                self.error_at(name, "E0201", "点号 . 后面应该写方法名或字段名，例如 fruits.len() 或 p.name",
                              "写成 值.方法名(参数) 或 记录.字段名 的形式。")
            self.advance()
            if self.at("("):
                # 模块限定记录构造：text.Person(name: "小芽", age: 3)
                if (isinstance(node, N.VarRef)
                        and self.i + 2 < len(self.toks)
                        and self.toks[self.i + 1].kind == "IDENT"
                        and self.toks[self.i + 2].kind == ":"):
                    type_text = node.name + "." + name.text
                    node = self._record_lit(name, type_text)
                else:
                    args = self.parse_args()
                    node = N.MethodCall(Span(dot.line, dot.column, 1), node, name.text, _sp(name), args)
            else:
                node = N.FieldAccess(Span(dot.line, dot.column, 1), node, name.text, _sp(name))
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
            return self.parse_match()
        if t.kind == "KEYWORD" and t.text == "fn":
            return self.parse_lambda()
        if t.kind == "KEYWORD" and t.text in _CONSTRUCTORS:
            self.advance()
            args: list[N.Node] = []
            if self.at("("):
                args = self.parse_args()
            elif t.text != "None":
                self.error_at(t, "E0201", f"{t.text} 后面要写一个值，例如 {t.text}(值)",
                              f"写成 {t.text}(...) 的形式；只有 None 可以不带括号。")
            return N.ConstructExpr(_sp(t), t.text, args)
        if t.kind == "[":
            return self.parse_list()
        if t.kind == "IDENT":
            self.advance()
            if self.at("("):
                # 记录构造：名字(字段: 值, ...)
                if (self.i + 2 < len(self.toks)
                        and self.toks[self.i + 1].kind == "IDENT"
                        and self.toks[self.i + 2].kind == ":"):
                    return self._record_lit(t)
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

    def parse_lambda(self) -> N.LambdaExpr:
        """匿名函数表达式：fn(x: Int, y: Int) -> Int { x + y }，参数类型可省略。"""
        kw = self.advance()  # fn
        self.expect("(", "左括号 (", "匿名函数写成 fn(参数: 类型, ...) -> 返回类型 { ... }。")
        params: list[N.Param] = []
        if not self.at(")"):
            while True:
                params.append(self.parse_param(optional_type=True))
                if self.at(","):
                    self.advance()
                    if self.at(")"):
                        break
                    continue
                break
        self.expect(")", "右括号 )", "匿名函数的参数列表写完后要补上 )。")
        ret: str | None = None
        ret_span: Span | None = None
        if self.at("->"):
            self.advance()
            ret, ret_span = self._parse_type()
        body = self.parse_block()
        return N.LambdaExpr(_sp(kw), params, ret, ret_span, body)

    def _record_lit(self, name_tok: Token, type_name: str | None = None) -> N.RecordLit:
        self.expect("(", "左括号 (")
        fields: list[tuple[str, Span, N.Node]] = []
        if not self.at(")"):
            while True:
                fname = self._expect_name("字段名")
                self.expect(":", "冒号 :", "记录构造要写成 类型(字段名: 值, ...) 的形式。")
                value = self.parse_expr()
                fields.append((fname.text, _sp(fname), value))
                if self.at(","):
                    self.advance()
                    continue
                break
        self.expect(")", "右括号 )", "字段写完后要补上 )。")
        text = type_name or name_tok.text
        span = Span(name_tok.line, name_tok.column, len(text))
        return N.RecordLit(span, text, _sp(name_tok), fields)

    def parse_list(self) -> N.ListLit:
        lb = self.advance()  # [
        items: list[N.Node] = []
        if not self.at("]"):
            while True:
                items.append(self.parse_expr())
                if self.at(","):
                    self.advance()
                    if self.at("]"):
                        break
                    continue
                break
        self.expect("]", "右方括号 ]", "列表写完后要补上 ]。")
        return N.ListLit(_sp(lb), items)

    def parse_match(self) -> N.MatchExpr:
        kw = self.advance()  # match
        scrutinee = self.parse_expr()
        self.expect("{", "左花括号 {", "match 的分支要写在 { } 里。")
        arms: list[N.MatchArm] = []
        while not self.at("}"):
            if self.at("EOF"):
                self.error_at(kw, "E0202", "match 的 { 没有配对的 }", "在分支写完后补上 }。")
            arms.append(self.parse_arm())
        self.advance()  # }
        if not arms:
            self.error_at(kw, "E0201", "match 至少要写一个分支",
                          "例如 match x { Some(v) => v  None => 0 }。")
        return N.MatchExpr(_sp(kw), scrutinee, arms)

    def parse_arm(self) -> N.MatchArm:
        t = self.cur()
        bindings: list[N.Param] = []
        literal_value: Any = None
        pattern_kind = "ctor"
        pattern_text = t.text
        pattern_span = _sp(t)

        is_negative_num = (t.kind == "-" and self.toks[self.i + 1].kind in ("INT", "FLOAT"))
        if t.kind in ("INT", "FLOAT", "STRING") or is_negative_num or (
            t.kind == "KEYWORD" and t.text in ("true", "false")
        ):
            pattern_kind = "literal"
            first = self.advance()
            if is_negative_num:
                num = self.advance()
                literal_value = -num.value
                pattern_text = first.text + num.text
                last = num
            else:
                if t.kind == "INT" or t.kind == "FLOAT":
                    literal_value = t.value
                elif t.kind == "STRING":
                    sl = self._string_lit(t)
                    if any(part[0] != "text" for part in sl.parts):
                        self.error_at(t, "E0201", "match 的文本字面量模式里不能写 {…} 插值",
                                      "改成固定的文本字面量，或先把变量算出来放进分支体。")
                    literal_value = "".join(part[1] for part in sl.parts)
                else:
                    literal_value = t.text == "true"
                pattern_text = first.text
                last = first
            pattern_span = Span(first.line, first.column,
                                last.column + last.length - first.column)
            pname = first
        elif t.kind == "IDENT" and t.text == "_":
            pname = self.advance()
        elif (t.kind == "IDENT"
              or (t.kind == "KEYWORD" and t.text in _CONSTRUCTORS)):
            pname = self.advance()
            pattern_text = pname.text
            if self.at("("):
                self.advance()
                if not self.at(")"):
                    while True:
                        b = self._expect_name("绑定名")
                        bindings.append(N.Param(_sp(b), b.text, _sp(b), "", _sp(b)))
                        if self.at(","):
                            self.advance()
                            continue
                        break
                self.expect(")", "右括号 )", "模式里的绑定名写完后要补上 )。")
        else:
            self.error_at(t, "E0201", f"这里应该写一个模式（构造器名、字面量或 _），却遇到了{self._describe(t)}",
                          "例如 Some(v) => ...、\"文本\" => ...、1 => ... 或 _ => ...。")
            raise AssertionError("unreachable")
        self.expect("=>", "箭头 =>", "模式后面要写 =>，再接分支的结果。")
        if self.at("{"):
            body: Any = self.parse_block()
        else:
            body = self.parse_expr()
        self._optional_semicolon()
        return N.MatchArm(pattern_span, pattern_text, pattern_span, bindings, body,
                          pattern_kind=pattern_kind, literal=literal_value)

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


def parse_repl(tokens: list[Token]) -> N.Program:
    """REPL 模式解析：允许顶层直接写 let/var/赋值/表达式等语句。"""
    return _Parser(tokens).parse_repl_program()
