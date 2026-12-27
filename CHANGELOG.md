# 更新日志

本文件只记录「每个版本做了什么」，格式参照 Keep a Changelog 的简化版。

## v0.1 —— 破土（2026-12-27）

**目标**：最小可运行。词法、语法、名称解析、基础类型检查、求值器、`print`、`ya run` 全部打通。

新增：

- 词法分析 `lex.py`：22 个关键字、UTF-8 标识符（支持中文）、注释、整数/小数/布尔/文本字面量、文本插值与转义；中文全角标点给出替换提示
- 语法分析 `parse.py`：函数、参数与返回类型、`let`/`var`、赋值、`if`/`else if`/`else`、`while`、`for … in a..=b`、`return`、完整表达式优先级；对 `match`/`type`/`use`/`pub`/列表/泛型等 v0.2 语法报 E0205「尚未支持」并说明计划版本
- 语法树节点 `nodes.py`、名称解析 `resolve.py`（作用域链、遮蔽、重复声明 E0402、未声明名字 E0401 并给拼写建议、不可变赋值 E0403）
- 类型检查 `check.py`：双向检查、禁止隐式转换、条件必须是 Bool、返回类型核对（E0305/E0306/E0301）、调用参数核对（E0302）、内建方法核对（E0308）、区间用途检查（E0307）
- 求值器 `eval.py`：树遍历执行；64 位整数溢出报 E0702、除零报 E0701、文本转数字失败 E0703、输入耗尽 E0704；`and`/`or` 短路；`print` 与 `input()`
- 诊断渲染 `diagnostics.py`：四段式中文报错、按全角宽度对齐 `^^^`、关联位置提示；补登记 E0106，新增命令行错误 E0001/E0002
- 命令行 `cli.py`：`ya run <文件>` 跑通全流程，成功退出码 0、出错 1；其余子命令仍提示计划版本
- 黄金用例 `tests/golden/001~005` 与 `tests/expected/*`（正例输出、E0301、E0401、E0305、E0403 报错快照）与 `tests/test_golden.py` 自动比对
- 文档同步：`docs/SPEC.md` 回填 Q1、Q2、Q3、Q6、Q7、Q8、Q10 并新增「v0.1 实现范围」；`docs/ERRORS.md` 冻结全部 v0.1 错误码

已验证：

- `ya run examples/01_hello.ya` → `你好，世界！`
- `02_factorial`、`03_sum`、`04_even_odd`、`08_guess_number`（重定向输入）、`10_mixed_names` 正常输出
- `05_shapes`、`06_safe_divide`、`07_list_fruit`、`09_option_name` 给出「计划在 v0.2 推出」的明确提示
- 单元测试 9 项全部通过

## v0.0 —— 定方向（2026-12-27）

**目标**：想清楚再动手。仓库就位，规范与示例定稿。

新增：

- 项目骨架：`src/ya/` 七个阶段模块占位、`pyproject.toml`、`.gitignore`、`.gitattributes`、`.editorconfig`
- 命令行骨架：`ya --version`、`ya --help` 可用；`run`、`check`、`build`、`new`、`fmt`、`test`、`repl` 子命令占位并提示计划版本
- 诊断模块：`Span`、`Diagnostic` 数据结构与错误码登记表初稿
- 文档：`docs/PLAN.md`（开发方案）、`docs/SPEC.md`（语言规范草案）、`docs/ERRORS.md`（错误码手册初稿）、`FUTURE.md`（暂缓清单）
- 示例库：`examples/` 下 10 段官方风格（英文标识符）的 `.ya` 程序，作为语言的「想要的样子」
- 标准库目录与模块划分占位：`stdlib/text.ya`、`list.ya`、`map.ya`、`math.ya`、`io.ya`
- 黄金用例目录结构与编号规则：`tests/golden/` + `tests/expected/`
- 冒烟测试：`tests/test_smoke.py`，验证命令行骨架可运行

说明：

- 编译器各阶段均未实现，调用会抛出「尚未实现」。
- 许可证待定。
