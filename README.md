# 芽语言（Ya）

> 一芽初生，终成大树。

芽语言是一门写给中文普通人的**静态强类型**编程语言：源码后缀 `.ya`，语法朴素，报错说人话，让人从第一行代码起就把「类型」这件事想清楚。

**当前状态：v0.2 抽芽版——可以写交互式命令行小程序了。** 已支持枚举与记录、`match`、列表、`Option`/`Result`、`use`/`pub` 模块导入、半开区间与 `ya check`；`examples/11_wordbook.ya` 是一个 240 行的交互式单词本。

## 快速开始（开发期）

需要 Python 3.11 及以上（原型期的宿主语言）。在仓库根目录下：

```bash
# bash / Git Bash
PYTHONPATH=src python -m ya run examples/01_hello.ya
PYTHONPATH=src python -m ya run examples/11_wordbook.ya
PYTHONPATH=src python -m ya check examples/05_shapes.ya
PYTHONPATH=src python -m ya --version
PYTHONPATH=src python -m ya --help

# Windows PowerShell
# $env:PYTHONPATH = "src"; python -m ya run examples/01_hello.ya
```

运行测试：

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

> 后续执行 `pip install -e .` 后，可以直接使用 `ya` 命令（由 `pyproject.toml` 的脚本入口提供）。

## 目录结构

```
ya-lang/
├── docs/                 # 方案、语言规范、错误码手册
│   ├── PLAN.md           # 开发方案
│   ├── SCOPE_v0.2.md     # v0.2 范围与实现笔记
│   ├── SPEC.md           # 语言规范（草案）
│   └── ERRORS.md         # 错误码手册
├── src/ya/               # 编译器本体（Python 原型期）
│   ├── __init__.py
│   ├── __main__.py
│   ├── cli.py            # 命令行入口
│   ├── lex.py            # 词法分析
│   ├── parse.py          # 语法分析
│   ├── resolve.py        # 名称解析
│   ├── check.py          # 类型检查
│   ├── lower.py          # 降级
│   ├── eval.py           # 求值器
│   ├── diagnostics.py    # 错误码与诊断信息
│   ├── types.py          # canonical 类型字符串工具
│   └── modules.py        # 模块加载与跨模块名字表
├── stdlib/               # 用 .ya 写成的标准库模块
├── examples/             # 10 个以上可直接运行的 .ya 程序
├── tests/
│   ├── golden/           # 黄金用例，每个特性一组 .ya 文件
│   ├── expected/         # 与用例同名的期望输出或期望错误码
│   ├── test_smoke.py     # 命令行冒烟测试
│   └── test_v02.py       # v0.2 错误码与模块补充测试
├── pyproject.toml        # 打包与 ya 命令入口
├── CHANGELOG.md          # 更新日志
├── FUTURE.md             # 暂缓清单
└── README.md
```

## 文档

| 文档 | 内容 |
| ---- | ---- |
| [docs/PLAN.md](docs/PLAN.md) | 开发方案：定位、语言设计、编译器架构、路线图、风险 |
| [docs/SPEC.md](docs/SPEC.md) | 语言规范草案：词法、类型、声明、风格约定、待定问题 |
| [docs/ERRORS.md](docs/ERRORS.md) | 错误码手册初稿：四段式报错格式、分段规则、已登记错误码 |
| [FUTURE.md](FUTURE.md) | 暂缓清单：想到但当前阶段不做的点子 |
| [CHANGELOG.md](CHANGELOG.md) | 每个版本做了什么 |
| [docs/SCOPE_v0.2.md](docs/SCOPE_v0.2.md) | v0.2 范围、语法决定与实现笔记 |

## 路线图一瞥

| 版本 | 目标 | 一句话验收 |
| ---- | ---- | ---------- |
| v0.0 | 定方向 | 方案定稿、仓库就位、示例与规范初稿 |
| ✅ v0.1 | 破土 | 跑通阶乘与猜数字；类型错误在运行前被中文报错拦下 |
| ✅ v0.2 | 抽芽 | 能用它写出一个 200 行的命令行小程序（单词本） |
| v0.3 | 展叶 | 陌生人照文档半小时写出第一个程序 |
| v0.5 | 成苗 | 能把 `.ya` 编译成浏览器可直接运行的小工具 |
| v1.0 | 立枝 | 语言规范冻结，10 位以上真实用户 |
| v2.0 | 成树 | 有真实项目用它写成并持续维护 |

完整路线图与验收标准见 [docs/PLAN.md](docs/PLAN.md) 第六节。

## 许可证

待定（计划在 v0.1 前确定）。