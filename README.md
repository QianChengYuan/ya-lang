# 芽语言（Ya）

[![CI](https://github.com/QianChengYuan/ya-lang/actions/workflows/ci.yml/badge.svg)](https://github.com/QianChengYuan/ya-lang/actions/workflows/ci.yml)

> 一芽初生，终成大树。

芽语言是一门写给中文普通人的**静态强类型**编程语言：源码后缀 `.ya`，语法朴素，报错说人话，让人从第一行代码起就把「类型」这件事想清楚。

**当前状态：v0.8 连枝版——支持按版本拉取远程依赖与打包发布包。** 简化版静态芽圃（`index.json` + zip 包，托管在 GitHub Pages 等静态服务器即可）就绪：新增 `ya fetch`（预拉取依赖并离线缓存）与 `ya pack`（打包并更新索引），`ya run` / `ya check` / `ya build` 可自动拉取未缓存依赖。官方在线芽圃：**https://qianchengyuan.github.io/ya-lang/nursery/**。v0.7 的语言服务器与 VS Code 扩展、v0.6 的[在线演练场](https://qianchengyuan.github.io/ya-lang/playground.html)继续可用。

## 远程依赖与芽圃（v0.8）

在项目的 `ya.toml` 里配置芽圃索引地址与依赖版本：

```toml
[registry]
url = "https://qianchengyuan.github.io/ya-lang/nursery/index.json"

[dependencies]
text_tools = "0.1.0"
num_stats = "0.1.0"
```

在 `src/main.ya` 里导入并使用：

```ya
use text_tools
use num_stats

fn main() {
    print(text_tools.repeat_text("芽", 2))
    print(num_stats.average_int([2, 4, 9]))
}
```

常用命令与规则：

```bash
ya fetch              # 预拉取依赖到本地缓存（默认 ~/.ya/cache），拉过后断网也能跑
ya fetch --offline    # 只用本地路径/本地芽圃目录与缓存，不联网
ya run                # 自动解析并运行（本地缓存已有依赖时直接离线执行）
ya pack               # 把当前项目打包成 zip 到 dist/pkg/ 并打印 sha256
ya pack --index my-nursery  # 把 zip 放入 my-nursery/ 并自动更新其中的 index.json
```

- 索引与下载地址：只在你配置了 `[registry]`、依赖内联 `{ version = "0.1.0", registry = "..." }` 或环境变量 `YA_REGISTRY` 时才访问网络，保持「可预测、不隐式联网」；版本号目前仅支持精确匹配（语义化版本范围留待后续）。
- 发布自己的包：运行 `ya pack --index my-nursery`，把 `my-nursery/` 里的 `index.json` 和 `.zip` 一起放到任意静态服务器（如 GitHub Pages）即可供他人按版本拉取。
- 依赖包源码约定：`src/<包名>.ya` 对应 `use 包名`，`src/extra.ya` 对应 `use 包名.extra`。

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
│   ├── playground.py     # 在线演练场运行接口（v0.6）
│   ├── lsp.py            # 语言服务器（LSP over stdio，v0.7）
│   └── registry.py       # 静态芽圃索引拉取与包打包（v0.8）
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
│   ├── test_v07.py       # v0.7 LSP 端到端协议测试
│   ├── test_v08.py       # v0.8 静态芽圃拉取、缓存与安全校验测试
│   └── ya/               # ya test 运行的 .ya 断言测试
├── nursery/packages/     # 官方在线示例芽圃包源码（text_tools、num_stats，v0.8）
├── extension.js          # VS Code 语言服务器客户端（零 npm 依赖，v0.7）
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
| ✅ v0.6 | 试种 | 浏览器在线演练场免安装直接运行，GitHub Pages 自动发布 |
| ✅ v0.7 | 分枝 | `ya lsp` 语言服务器与 VS Code 智能提示（诊断、悬停、补全、跳转） |
| ✅ v0.8 | 连枝 | 简化版静态芽圃：`ya fetch` 远程拉取与离线缓存、`ya pack` 打包发布、官方 Pages 芽圃 |
| v1.0 | 立枝 | 语言规范冻结，10 位以上真实用户 |
| v2.0 | 成树 | 有真实项目用它写成并持续维护 |

完整路线图与验收标准见 [docs/PLAN.md](docs/PLAN.md) 第六节。

## 编辑器高亮与语言服务器（v0.7）

仓库根目录附带 VS Code 扩展清单（`package.json`、`extension.js`、`language-configuration.json`、`syntaxes/ya.tmLanguage.json`），同时提供**语法高亮与语言服务器**，且不需要 `npm install`（客户端直接通过标准输入输出 LSP 协议与服务器通信）。

支持的语言服务器能力（`ya lsp` 子命令，标准 LSP over stdio）：

- **实时诊断**：边打字边检查类型与语法（编译未保存的缓冲区内容，不覆盖磁盘文件），红波浪线展示错误码、中文说明与「提示：怎么改」；
- **悬停提示**：悬停在变量、参数、函数或类型名上查看类型与函数签名（含中文标识符）；
- **跳转到定义**：支持本文件与 `use` 导入兄弟模块中的函数/类型/变量跳转（F12 / Ctrl+点击）；
- **自动补全**：关键字、内建函数、当前文件声明的名字、已导入模块名，以及输入 `.` 后的字符串/列表等成员方法补全。

> 注意：`extension.js` 是 VS Code 扩展入口模块，**不能直接用 `node extension.js` 运行**（`vscode` 模块只存在于 VS Code 的扩展宿主进程中）。误用 `node` 运行时脚本会打印下面的正确启动指引。

使用方式（任选其一）：

- **安装 `.vsix` 长期使用（最省事，打开任意 `.ya` 自动生效）**：执行 `npx --yes @vscode/vsce package` 生成 `ya-lang-highlight-<版本>.vsix`（约 110 KB），然后执行 `code --install-extension ya-lang-highlight-<版本>.vsix` 安装到本机 VS Code（也可在扩展面板「… → 从 VSIX 安装」）。重启或重开 VS Code 窗口后，日常打开任何 `.ya` 文件即自动启用高亮与语言服务器。
- **一条命令拉起临时体验窗口（无需安装）**：在仓库根目录运行 `code --extensionDevelopmentPath="<本仓库绝对路径>"`，会打开一个已加载本扩展的新 VS Code 窗口。
- **VS Code 按 `F5` 调试开发**：本仓库已附带 `.vscode/launch.json`（配置「运行芽语言扩展」），在 VS Code 中打开仓库根目录直接按 `F5` 即可启动「扩展开发宿主」窗口。
- 以上方式若本机没有全局 `ya` 命令（未 `pip install -e .`），扩展会自动回退 `python -m ya lsp` 并把扩展目录的 `src/` 加入 `PYTHONPATH`（打包已包含 `src/` 与 `stdlib/`，标准库导入不受影响）；也可在 VS Code 设置里用 `ya.serverCommand` 指定启动命令。
- **其他编辑器**（Neovim / Helix 等）：将 `.ya` 文件的语言服务器命令配置为 `ya lsp`（或 `python -m ya lsp` 并设 `PYTHONPATH=src`），走标准 LSP 协议即可接入。

## 许可证

本项目采用 [MIT License](LICENSE) 开源。