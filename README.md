# 芽语言（Ya）

[![CI](https://github.com/QianChengYuan/ya-lang/actions/workflows/ci.yml/badge.svg)](https://github.com/QianChengYuan/ya-lang/actions/workflows/ci.yml)

> 一芽初生，终成大树。

芽语言是一门写给中文普通人的**静态强类型**编程语言：源码后缀 `.ya`，语法朴素，报错说人话，让人从第一行代码起就把「类型」这件事想清楚。

**当前状态：v0.6 试种版——打开网页就能直接写并运行芽语言，无需安装。** 在线演练场原型（Pyodide 在浏览器本地运行同一套编译器与求值器）、`site/playground.html` 构建、GitHub Pages 自动发布就绪；线上体验地址：**https://qianchengyuan.github.io/ya-lang/playground.html**。v0.5 的 JavaScript 后端（`.mjs` + 内联 HTML）、`ya new` 项目骨架、`ya build` 发布物与本地依赖雏形继续可用。

## 在线演练场（免安装）

- **线上直接用**：浏览器打开 https://qianchengyuan.github.io/ya-lang/playground.html （首次点「运行」会从 jsDelivr 加载约 10–15MB 的 Python WASM 环境，之后浏览器缓存秒开）。
- **本地预览**（演练场需通过 HTTP 访问，不能直接 `file://` 双击打开）：

  ```bash
  python tools/build_site.py          # 生成 site/，其中包含 site/playground.html
  python -m http.server 8000 -d site  # 浏览器访问 http://localhost:8000/playground.html
  ```

演练场支持示例切换、运行（`Ctrl/Cmd + Enter`）、类型检查、格式化、预填标准输入与「复制分享链接」（代码压缩在 URL hash 中，不经过服务器）。

## 快速开始（开发期）

编译与开发需要 Python 3.11 及以上（原型期的宿主语言）；`ya build` 生成的 `.html` 发布物不需要 Python 或芽语言编译器。在仓库根目录下：

```bash
# bash / Git Bash
PYTHONPATH=src python -m ya run examples/01_hello.ya
PYTHONPATH=src python -m ya run examples/11_wordbook.ya
PYTHONPATH=src python -m ya check examples/05_shapes.ya
PYTHONPATH=src python -m ya fmt --check examples stdlib tests/ya
PYTHONPATH=src python -m ya test
PYTHONPATH=src python -m ya repl            # 交互式 REPL，输入 :help 查看命令
PYTHONPATH=src python -m ya new hello-web   # 生成项目骨架：ya.toml、src/main.ya、tests/ya/
PYTHONPATH=src python -m ya build examples/12_tip_calc.ya  # 生成 dist/12_tip_calc.mjs 与 .html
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
>
> `ya build examples/12_tip_calc.ya` 会在 `dist/` 下生成 `12_tip_calc.mjs` 与 `12_tip_calc.html`：双击 HTML 可在浏览器中直接运行（弹窗会显示对应提示文字并回显输入），或用 `node dist/12_tip_calc.mjs` 在命令行运行（支持逐行交互输入，也可重定向管道输入）。

本地生成并预览文档网站：

```bash
python tools/build_site.py          # 输出到 site/
python -m http.server 8000 -d site  # 浏览器打开 http://localhost:8000
```

## 目录结构

```
ya-lang/
├── docs/                 # 方案、规范、错误码、教程与各阶段范围
│   ├── PLAN.md           # 开发方案
│   ├── SCOPE_v0.2.md     # v0.2 范围与实现笔记
│   ├── SCOPE_v0.3.md     # v0.3 范围与实现笔记
│   ├── SCOPE_v0.4.md     # v0.4 范围与实现笔记
│   ├── SCOPE_v0.5.md     # v0.5 范围与实现笔记
│   ├── GETTING_STARTED.md # 半小时入门教程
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
│   ├── modules.py        # 模块加载与跨模块名字表
│   ├── fmt.py            # 代码格式化器
│   ├── repl.py           # 交互式 REPL（增量编译与求值）
│   ├── js.py             # JavaScript 后端与浏览器 HTML 发布物（v0.5）
│   ├── project.py        # ya.toml 项目配置、ya new 与依赖解析（v0.5）
│   └── playground.py     # 在线演练场运行接口（v0.6）
├── tools/                # 文档网站生成器等开发工具
│   ├── build_site.py     # 生成静态文档网站与在线演练场到 site/
│   └── playground_page.py # 在线演练场自包含页面模板与内嵌数据
├── stdlib/               # 六个用 .ya 写成的标准库模块
├── syntaxes/             # VS Code TextMate 语法规则
├── examples/             # 12 个可直接运行的 .ya 程序（含网页小工具示例）
├── tests/
│   ├── golden/           # 黄金用例，每个特性一组 .ya 文件
│   ├── expected/         # 与用例同名的期望输出或期望错误码
│   ├── test_golden.py    # 黄金用例逐字比对
│   ├── test_smoke.py     # 命令行冒烟测试
│   ├── test_v02.py       # v0.2 错误码与模块补充测试
│   ├── test_v03.py       # v0.3 格式化与标准库测试
│   ├── test_v04.py       # v0.4 REPL 与文档网站测试
│   ├── test_v05.py       # v0.5 JS 后端、HTML 发布物、项目与依赖测试
│   ├── test_v06.py       # v0.6 在线演练场运行接口与自包含页面测试
│   └── ya/               # ya test 运行的 .ya 断言测试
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
| [docs/SCOPE_v0.3.md](docs/SCOPE_v0.3.md) | v0.3 范围与实现笔记 |
| [docs/SCOPE_v0.4.md](docs/SCOPE_v0.4.md) | v0.4 范围与实现笔记 |
| [docs/SCOPE_v0.5.md](docs/SCOPE_v0.5.md) | v0.5 范围与实现笔记（JS 后端、项目配置与依赖） |
| [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md) | 半小时入门教程 |

## 路线图一瞥

| 版本 | 目标 | 一句话验收 |
| ---- | ---- | ---------- |
| v0.0 | 定方向 | 方案定稿、仓库就位、示例与规范初稿 |
| ✅ v0.1 | 破土 | 跑通阶乘与猜数字；类型错误在运行前被中文报错拦下 |
| ✅ v0.2 | 抽芽 | 能用它写出一个 200 行的命令行小程序（单词本） |
| ✅ v0.3 | 展叶 | 标准库、工具链与入门教程齐备，陌生人半小时上手 |
| ✅ v0.4 | 抽枝 | `ya repl` 可增量交互执行，文档三件套可一键生成为静态网站 |
| ✅ v0.5 | 成苗 | 能把 `.ya` 编译成浏览器可直接运行的小工具 |
| v1.0 | 立枝 | 语言规范冻结，10 位以上真实用户 |
| v2.0 | 成树 | 有真实项目用它写成并持续维护 |

完整路线图与验收标准见 [docs/PLAN.md](docs/PLAN.md) 第六节。

## 编辑器高亮

仓库附带 VS Code 扩展清单（`package.json`、`language-configuration.json`、`syntaxes/ya.tmLanguage.json`），安装后即可高亮 `.ya` 文件。

## 许可证

本项目采用 [MIT License](LICENSE) 开源。