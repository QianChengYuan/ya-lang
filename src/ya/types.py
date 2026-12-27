"""类型的规范化字符串表示与工具函数。

v0.2 沿用「canonical 字符串」表示类型：
- 基础类型：Int / Float / Bool / String / Void / Never
- 内建泛型：List<T>、Option<T>、Result<T,E>（内部不含空格，可嵌套）
- 用户类型：本模块内写 Shape；跨模块限定写 text.Shape

这里只做字符串层面的拆解与判断，不做类型检查。
"""

from __future__ import annotations

BUILTIN_SCALARS = frozenset({"Int", "Float", "Bool", "String", "Void", "Never"})
BUILTIN_GENERICS = frozenset({"List", "Option", "Result"})
# 各内建泛型需要的类型参数个数
GENERIC_ARITY = {"List": 1, "Option": 1, "Result": 2}


def split_generic(ty: str) -> tuple[str, list[str]]:
    """把 "Result<Int,List<String>>" 拆成 ("Result", ["Int", "List<String>"])。

    非泛型返回 (ty, [])。按最外层逗号切分，尊重 <> 嵌套。
    """
    if "<" not in ty:
        return ty, []
    base = ty[: ty.index("<")]
    inner = ty[ty.index("<") + 1 : ty.rindex(">")]
    args: list[str] = []
    depth = 0
    cur = ""
    for ch in inner:
        if ch == "<":
            depth += 1
            cur += ch
        elif ch == ">":
            depth -= 1
            cur += ch
        elif ch == "," and depth == 0:
            args.append(cur)
            cur = ""
        else:
            cur += ch
    if cur:
        args.append(cur)
    return base, args


def is_list(ty: str) -> bool:
    return split_generic(ty)[0] == "List"


def is_option(ty: str) -> bool:
    return split_generic(ty)[0] == "Option"


def is_result(ty: str) -> bool:
    return split_generic(ty)[0] == "Result"


def list_elem(ty: str) -> str:
    return split_generic(ty)[1][0]


def make_generic(base: str, args: list[str]) -> str:
    if not args:
        return base
    return base + "<" + ",".join(args) + ">"


def human(ty: str) -> str:
    """报错里展示类型：统一使用 canonical 写法（元组泛型参数之间加空格便于阅读）。"""
    base, args = split_generic(ty)
    if args:
        return f"{base}<{', '.join(human(a) for a in args)}>"
    return ty


def instantiate(partial: str, expected: str) -> str:
    """用期望类型补全 partial 里的 Never 空位（例如 Ok(v) 的 T、Err(v) 的 T）。

    无法补全时原样返回 partial，由调用方报类型不匹配。
    """
    if partial == expected:
        return expected
    pb, pa = split_generic(partial)
    eb, ea = split_generic(expected)
    if pb != eb or len(pa) != len(ea):
        return partial
    filled = [instantiate(a, b) if a == "Never" else a for a, b in zip(pa, ea)]
    return make_generic(pb, filled)