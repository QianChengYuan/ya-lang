# 更新日志

本文件只记录「每个版本做了什么」，格式参照 Keep a Changelog 的简化版。

## 未发布（v0.1 开发中）

- [ ] 词法分析：关键字、标识符（支持中文）、注释、字面量
- [ ] 语法分析：函数、声明、if/else、表达式
- [ ] 名称解析与基础类型检查
- [ ] 求值器：`print`、整数与文本运算
- [ ] `ya run`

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
