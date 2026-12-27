# 芽语言（Ya）

[![CI](https://github.com/QianChengYuan/ya-lang/actions/workflows/ci.yml/badge.svg)](https://github.com/QianChengYuan/ya-lang/actions/workflows/ci.yml)

> 一芽初生，终成大树。

芽语言是一门写给中文普通人的**静态强类型**编程语言：源码后缀 `.ya`，语法朴素，报错说人话，让人从第一行代码起就把「类型」这件事想清楚。

**已发布基线：v0.9 繁叶版（v0.9.0）——把此前主干上的全部改进纳入正式版本：语言表达力补齐、依赖版本范围与 `ya.lock`、内建类型 `impl`、REPL 历史与补全。** 简化版静态芽圃（`index.json` + zip 包，托管在 GitHub Pages 等静态服务器即可）支持 `ya fetch`（预拉取、版本范围解析与离线缓存）和 `ya pack`（打包并更新索引）。官方在线芽圃：**https://qianchengyuan.github.io/ya-lang/nursery/**。v0.7 的 LSP / VS Code 扩展、v0.6 的[在线演练场](https://qianchengyuan.github.io/ya-lang/playground.html)继续可用。

> **v0.9.0 已把此前主干包含未发布改进全部纳入正式版本**（下列各项都在 `0.9.0` 里；主干上 `0.9.0` 之后的新改动仍会以未发布形式先出现在这里，随下一个版本发布）：字面量 `match`（Int/Float/String/Bool）、`break`/`continue`、降低优先级的 `not`、后缀 `?`、记录 `with` 局部更新、列表 `.set/.remove_at/.contains`、普通 wheel 自带 `stdlib`、多错误一次报告与上下文片段、LSP 模块补全/参数签名/`codeAction`、token 格式化器、独立 `test_` 用例运行器，以及演练场 Pyodide 镜像/离线部署。主干还补齐了三层语言能力：**函数值/lambda/闭包与带字段构造器作值**、**`trait` 接口 + 固有/接口 `impl` + 用户自定义泛型（含 `where` 约束）**、**内建 `HashMap<K,V>`/`HashSet<T>` 与 `Option`/`Result` 常用方法**，并新增 `stdlib.json`、`stdlib.regex`、`stdlib.time`、`stdlib.args` 与解释器/JS 双后端参数透传。**P0 一致性修复也已落地**：解释器与 JS 后端统一 1000 层调用深度上限（`E0708`）、Float 转文本与转回统一、`Float.to_int()` 非有限值报 `E0709`、`stdlib.regex` 限定公共子集并统一中文错误、`stdlib.json` 嵌套上限 128 层，并新增双后端自动差分测试 `tests/test_v11.py`。**P1 语言表达力补齐也已落地**：下标 `xs[i]` 与复合赋值 `+= -= *= /= %=`、`for` 遍历 `String`/`HashMap`/`HashSet`、`stdlib.list` 泛型高阶函数 `map/filter/reduce/for_each/any/all/find/find_index/count/reverse/sort_by` 与内建 `xs.sort()/sort_by(cmp)`（稳定排序返回新列表）、lambda 参数按期望类型推断、嵌套模式 + `if` 守卫 + `let` 记录解构、显式泛型实参 `id<Int>(3)`、`stdlib.test` 新增 `assert_eq_float/assert_within/assert_almost_eq/assert_some/assert_ok/assert_all`；验收示例 `examples/13_word_freq.ya`（380 行词频统计 + 排行榜）与 `tests/test_v12.py` 18 项双后端差分回归（详见 `docs/REVIEW.md` 与 `docs/SPEC.md` §9）。**P2 数值运算与字面量补齐也已落地**：位运算 `& | ^`、移位 `<< >>`（仅 `Int`，位数 0～63 否则 `E0712`，结果仍做 64 位检查）、幂运算 `**`（右结合且紧于一元负号；`Int` 负指数 `E0710`、`Float` 负数非整数次幂 `E0711`）、科学计数法字面量 `1e16`/`1.5e-3`/`2E+10`，以及复合赋值 `**= &= |= ^= <<= >>=`；嵌套泛型 `List<List<Int>>`、`id<List<Int>>([1])` 与新的 `>>` 词法兼容，回归见 `tests/test_v13.py` 13 项双后端差分。**`ya check --json` 也已落地**：把诊断以单个 JSON 对象打到标准输出（含错误码、行列位置、提示与关联位置），标准错误保持为空、退出码与文本模式一致，便于接进 CI 与编辑器，回归见 `tests/test_v14.py` 5 项。**文本拼接与 IO 扩展同样已落地**：内建 `join_text(parts, sep)` 一次性拼接文本列表（`stdlib.text.join` / `stdlib.list.join_strings` 改为委托，告别循环 `+=` 的 O(n²)；需要构建器时用 `List<String>` + `push` + 一次 `join`），新增 `print_err`（写标准错误）、`append_file`（追加写）、`env_get`（读环境变量）、`exit(code)`（立即结束，退出码取低 8 位）与纯芽语言实现的 `stdlib.path`（`join`/`dirname`/`basename`/`extname`/`is_absolute`），回归见 `tests/test_v15.py` 12 项双后端差分。**LSP 重构能力同样已落地**：`ya lsp` 新增查找引用、重命名（`prepareRename` + `rename`）、文档符号与整篇格式化（复用 `ya fmt`，可「保存即格式化」），并补齐对下标与复合赋值、嵌套模式、`sort`/`sort_by`、新 `for` 迭代类型、位运算与 `**`、新内建与 `stdlib.path` 的语义支持，回归见 `tests/test_v16.py` 21 项。**依赖版本范围与锁文件同样已落地**：`[dependencies]` 支持语义化版本范围（`^1.2.0`、`~1.2`、`>=1.2.0 <2.0.0`、`1.x`、`*`、`^1.0 || ^2.0`），解析时按「本地芽圃目录 → 本地缓存 → 远程索引」取满足范围的最高版本；`ya fetch` 生成/更新 `ya.lock`（版本、来源、索引地址与包内容指纹）实现可复现安装，并新增 `ya fetch --locked`（只按锁文件安装、不改写，CI 用）与 `ya fetch --update`（忽略锁定版本重新解析），回归见 `tests/test_v17.py` 14 项。**内建类型 `impl` 同样已落地**：`Int`/`Float`/`Bool`/`String` 与 `List<T>`/`Option<T>`/`Result<T,E>`/`HashMap<K,V>`/`HashSet<T>` 都可以写固有 `impl` 与 `impl Trait for`（泛型内建类型只接受 `impl<T> List<T>` 这样的全泛型形式，内建方法不可覆盖、同名方法报 `E0402`），`where T: Show` 对内建类型按 impl 判定并在运行时按类型名分派，注册表按编译单元共享（跨模块可见、跨编译单元不泄漏），回归见 `tests/test_v18.py` 21 项。**REPL 历史与补全同样已落地**：`ya repl` 会记录每次提交（多行输入算一条），交互模式下落盘到 `~/.ya/repl_history`（可用环境变量 `YA_REPL_HISTORY`、`--no-history`、`--history-file` 控制，管道输入不写文件），`:history` 查看最近 20 条；Tab 补全覆盖冒号命令、关键字、内建函数、会话里的变量/函数/类型/枚举分支/导入别名，以及 `接收者.` 之后的成员方法（内建方法表、内建类型 `impl` 登记的方法、用户类型方法与记录字段、导入模块的函数与类型），回归见 `tests/test_v19.py` 26 项。**这些改进已随 `0.9.0` 发布**：从当前源码 `python -m pip install .` 得到的版本号就是 `0.9.0`（旧的 `v0.8.0` 及更早标签不含新语法），完整清单见 `CHANGELOG.md`「v0.9 —— 繁叶」。

## 一分钟上手（免开发配置）

**最快体验**：直接打开[在线演练场](https://qianchengyuan.github.io/ya-lang/playground.html)，改一改示例并按 `Ctrl/Cmd + Enter` 运行，无需安装 Python。

**在本地使用 `ya` 命令**：需要 Python 3.11 及以上（仅运行编译器时需要；`ya build` 生成的 HTML 不需要 Python）。克隆当前仓库后，在仓库根目录执行普通安装或开发安装（两者都会把 `stdlib/` 打进包数据，离开仓库目录也能用）：

```bash
python -m pip install .          # 推荐：普通安装当前源码（含最新语法与标准库）
# 或：python -m pip install -e .  # 开发模式：改源码立即生效
```

如需分发 wheel，可执行 `python -m pip wheel . --no-deps -w dist/wheel`，把生成的 `ya_lang-0.9.0-py3-none-any.whl` 发给他人用 `python -m pip install` 安装。

验证并创建第一个项目：

```bash
ya --version                   # 输出 ya 0.9.0
ya new hello
cd hello
ya run                         # 运行 src/main.ya
ya test                        # 运行 tests/ya/*_test.ya
ya build                       # 生成 dist/hello.mjs 和可双击打开的 dist/hello.html
```

如果终端提示找不到 `ya` 命令（Python 的 `Scripts` 目录未加入 PATH），可以用 `python -m ya` 替代所有 `ya ...` 命令。VS Code 用户可直接安装发布页的 `.vsix`（也可见下文[编辑器章节](#编辑器高亮与语言服务器v07)本地打包）。

## 在线演练场（免安装）

- **线上直接用**：https://qianchengyuan.github.io/ya-lang/playground.html （首次点「运行」会加载 Python WASM 环境，之后浏览器缓存秒开）。
- **本地预览**（演练场需通过 HTTP 访问，不能直接 `file://` 双击打开）：

  ```bash
  python tools/build_site.py          # 生成 site/，其中包含 site/playground.html
  python -m http.server 8000 -d site  # 浏览器访问 http://localhost:8000/playground.html
  ```

演练场支持示例切换、运行（`Ctrl/Cmd + Enter`）、类型检查、格式化、输入队列与「复制分享链接」（代码压缩在 URL hash 中，不经过服务器）。

**Pyodide 镜像与离线部署**（解决默认 jsDelivr 在部分网络下加载慢或失败的问题）：

- 临时切换镜像，不改站点文件：在演练场网址后加 `?pyodide_base=<镜像根目录URL>/`，页面会从该目录加载 `pyodide.js` 及 WASM/标准库资源。
- 构建时指定镜像根 URL：`python tools/build_site.py --pyodide-base https://你的镜像/pyodide/314.0.8`（也可设置环境变量 `YA_PYODIDE_BASE`；GitHub Pages 工作流支持在仓库 Variables 配置同名变量）。
- 完全离线同源部署：先用 `npm pack pyodide@314.0.8` 下载并解压官方 npm 包得到 `package/` 目录（目录内应直接含 `pyodide.js`），再执行：

  ```bash
  python tools/build_site.py --local-pyodide package
  python -m http.server 8000 -d site
  ```

  构建器会把 `package/` 全部内容复制到 `site/pyodide/`，并让演练场直接加载 `./pyodide/` 下的资源。之后通过本地 HTTP 访问即可，除 `localhost` 外断开外网也能运行（WASM 页面需 HTTP 访问，不能用 `file://` 双击打开）。

> **关于 `ya build` 生成的 `.html`**：它是**浏览器里的命令行式交互页**——`print` 输出到页面终端区，`input` 弹出输入框并回显，适合单词本、计算器、问答脚本等；它不是带按钮/输入框表单 DOM 的 GUI 页面。若需要传统按钮表单界面，目前请编译为 Node 命令行程序或结合外部网页壳调用。

## 远程依赖与芽圃（v0.8；v0.9 含版本范围与 `ya.lock`）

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
ya fetch              # 预拉取依赖到本地缓存（默认 ~/.ya/cache），并写入/更新 ya.lock
ya fetch --offline    # 只用本地路径/本地芽圃目录与缓存，不联网
ya fetch --locked     # 只按 ya.lock 安装且不改写锁文件（锁文件缺失或与 ya.toml 不一致时报错，CI 可复现）
ya fetch --update     # 忽略 ya.lock 里锁定的版本，重新解析到范围内最新版本并更新锁文件
ya run                # 自动解析并运行（本地缓存已有依赖时直接离线执行）
ya pack               # 把当前项目打包成 zip 到 dist/pkg/ 并打印 sha256
ya pack --index my-nursery  # 把 zip 放入 my-nursery/ 并自动更新其中的 index.json
```

- 索引与下载地址：只在你配置了 `[registry]`、依赖内联 `{ version = "0.1.0", registry = "..." }` 或环境变量 `YA_REGISTRY` 时才访问网络，保持「可预测、不隐式联网」。
- 版本范围：`[dependencies]` 里可以写 `"0.1.0"`（精确版本，保持旧行为）或语义化版本范围——`"^1.2.0"`、`"~1.2"`、`">=1.2.0 <2.0.0"`、`"1.x"`、`"*"`、`"^1.0 || ^2.0"`（空格=同时满足，`||`=满足其一）；解析时按「本地芽圃目录 → 本地缓存 → 远程索引」取满足范围的最高版本，预发布版本（`1.2.0-beta.1`）默认不满足范围。
- 锁文件 `ya.lock`：由 `ya fetch` 生成，请与 `ya.toml` 一起提交；锁定版本仍满足声明时 `ya run`/`ya check`/`ya build`/`ya test`/`ya lsp` 直接按锁定版本安装，不重新解析；缓存/远程来源还会记录包内容指纹，`ya fetch` 发现内容与锁文件不一致会报错。
- 发布自己的包：运行 `ya pack --index my-nursery`，把 `my-nursery/` 里的 `index.json` 和 `.zip` 一起放到任意静态服务器（如 GitHub Pages）即可供他人按版本拉取。
- 依赖包源码约定：`src/<包名>.ya` 对应 `use 包名`，`src/extra.ya` 对应 `use 包名.extra`。

## 从源码开发

不安装包也可以直接在仓库根目录运行源码：

```bash
# bash / Git Bash
PYTHONPATH=src python -m ya run examples/01_hello.ya
PYTHONPATH=src python -m ya check examples/05_shapes.ya
PYTHONPATH=src python -m ya fmt --check examples stdlib tests/ya
PYTHONPATH=src python -m ya test
PYTHONPATH=src python -m unittest discover -s tests -v

# Windows PowerShell
# $env:PYTHONPATH = "src"; python -m ya run examples/01_hello.ya
```

`ya build examples/12_tip_calc.ya` 会在 `dist/` 下生成 `.mjs` 与 `.html`：双击 HTML 可在浏览器中运行（`print` 输出到页面，`input` 弹窗并回显输入；它适合命令行/问答式小工具，不是按钮表单 GUI），或用 `node dist/12_tip_calc.mjs` 在命令行运行。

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
│   ├── ERRORS.md         # 错误码手册
│   └── REVIEW.md         # 程序员视角评审：改进优先级与功能缺失清单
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
│   ├── repl.py           # 交互式 REPL（增量编译与求值、提交历史与 Tab 补全）
│   ├── js.py             # JavaScript 后端与浏览器 HTML 发布物（v0.5）
│   ├── project.py        # ya.toml 项目配置、ya new 与依赖解析（v0.5；v0.9 含版本范围与 ya.lock）
│   ├── playground.py     # 在线演练场运行接口（v0.6）
│   ├── lsp.py            # 语言服务器（LSP over stdio，v0.7）
│   ├── registry.py       # 静态芽圃索引拉取与包打包（v0.8）
│   ├── versions.py       # 语义化版本与版本范围解析（v0.9）
│   └── lock.py           # 依赖锁定文件 ya.lock 的读写与包内容指纹（v0.9）
├── tools/                # 文档网站生成器与一致性检查工具
│   ├── build_site.py     # 生成静态文档网站与在线演练场到 site/（支持 Pyodide 镜像/本地包）
│   ├── playground_page.py # 在线演练场自包含页面模板与内嵌数据
│   └── check_docs.py     # 检查版本号与文档口径一致性（CI 运行）
├── stdlib/               # 十一个用 .ya 写成的标准库模块（text/list/map/math/io/path/test/args/json/regex/time，同时打包为 ya.stdlib 包数据）
├── syntaxes/             # VS Code TextMate 语法规则
├── examples/             # 13 个可直接运行的 .ya 程序（含单词本、浏览器交互小费示例、词频统计验收示例）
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
│   ├── test_v09.py       # v0.9 新特性与集合/记录更新双后端回归测试
│   ├── test_v10.py       # 函数值/接口泛型/HashMap Hash/Set/Option Result 方法与新标准库回归测试
│   ├── test_v11.py       # P0 双后端自动差分测试：调用深度、JSON 深度、Float 文本、正则公共子集、随机表达式
│   ├── test_v12.py       # P1 双后端差分测试：下标/复合赋值、迭代协议、高阶函数与排序、模式/守卫/解构、显式泛型实参、stdlib.test、验收示例
│   ├── test_v13.py       # P2 双后端差分测试：位运算/移位、幂 **、科学计数法字面量、位运算复合赋值、嵌套泛型兼容、格式化幂等
│   ├── test_v14.py       # P2 回归：ya check --json 机器可读诊断（成功/编译错误/命令行级错误/退出码一致/项目模式）
│   ├── test_v15.py       # P2 双后端差分测试：join_text 拼接、stdlib.path、print_err/append_file/env_get/exit 退出码
│   ├── test_v16.py       # P2 LSP 回归：references、prepareRename/rename、documentSymbol、formatting 与新语法语义支持
│   ├── test_v17.py       # P2 回归：依赖版本范围（^/~/比较符/通配/组合）与 ya.lock 可复现安装、--locked/--update/--offline
│   ├── test_v18.py       # P2 回归：内建类型 impl（标量/泛型固有 impl、impl Trait for、跨模块可见、诊断、编译单元隔离、REPL、LSP 补全）
│   ├── test_v19.py       # P2 回归：REPL 提交历史（落盘/读回/:history/--no-history）与 Tab 补全（命令、名字、成员方法、模块、枚举）
│   └── ya/               # ya test 运行的 .ya 测试（兼容 main 或独立 test_ 函数）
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
| [docs/REVIEW.md](docs/REVIEW.md) | 程序员视角评审：实测缺点、功能缺失清单与 P0～P3 优先级排期 |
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
| ✅ v0.5 | 成苗 | 能把 `.ya` 编译成 Node 可运行的 `.mjs` 与浏览器命令行式交互页 `.html` |
| ✅ v0.6 | 试种 | 浏览器在线演练场免安装直接运行，GitHub Pages 自动发布 |
| ✅ v0.7 | 分枝 | `ya lsp` 语言服务器与 VS Code 智能提示（诊断、悬停、补全、跳转） |
| ✅ v0.8 | 连枝 | 简化版静态芽圃：`ya fetch` 远程拉取与离线缓存、`ya pack` 打包发布、官方 Pages 芽圃 |
| ✅ v0.9 | 繁叶 | 主干特性纳入版本：新用户体验收口 + 语言表达力补齐 + P0/P1/P2 全部条目（位运算与 `**`、`ya check --json`、文本拼接与 IO、LSP 重构、依赖版本范围与 lockfile、内建类型 `impl`、REPL 历史与补全） |
| v1.0 | 立枝 | 语言规范冻结，10 位以上真实用户 |
| v2.0 | 成树 | 有真实项目用它写成并持续维护 |

完整路线图与验收标准见 [docs/PLAN.md](docs/PLAN.md) 第六节。

## 编辑器高亮与语言服务器（v0.7）

仓库根目录附带 VS Code 扩展清单（`package.json`、`extension.js`、`language-configuration.json`、`syntaxes/ya.tmLanguage.json`），同时提供**语法高亮与语言服务器**，且不需要 `npm install`（客户端直接通过标准输入输出 LSP 协议与服务器通信）。

支持的语言服务器能力（`ya lsp` 子命令，标准 LSP over stdio）：

- **实时诊断与快速修复**：边打字边检查类型与语法（编译未保存的缓冲区内容，不覆盖磁盘文件，同一阶段独立错误一起报告），红波浪线展示错误码、中文说明与「提示：怎么改」；部分诊断提供 💡 Code Action（如 `let` 改 `var`、补 `}`）；
- **悬停提示**：悬停在变量、参数、函数或类型名上查看类型与函数签名（含中文标识符）；
- **跳转到定义**：支持本文件与 `use` 导入兄弟模块中的函数/类型/变量跳转（F12 / Ctrl+点击）；
- **自动补全与签名提示**：关键字、内建函数、当前文件声明的名字、已导入模块名，`text.` 等模块成员补全，变量 `.` 后的字符串/列表等成员方法补全，以及函数调用时的参数签名提示（`(` / `,` 触发）；
- **查找引用与重命名**：从声明或任意引用点找出局部变量/参数、函数、类型（含注解与 `impl` 头）、枚举构造器（声明 + 调用 + 嵌套模式）、方法（接口/实现/实例调用）的全部位置，并可跨 `use` 导入的模块一次性改名（`prepareRename` 先给出名字范围；记录字段、模块别名、内建函数与 `self` 不支持改名，新名字非法或撞关键字会返回中文错误）；
- **文档符号**：函数、枚举/记录、接口、`impl` 块、枚举分支与记录字段的大纲树（`range` 为整个声明、`selectionRange` 为名字，函数与方法带签名）；
- **整篇格式化**：复用 `ya fmt` 的格式化器，可在编辑器里「保存即格式化」（保留原 CRLF；词法/语法错误时不动文档，交给诊断提示）。

> 注意：`extension.js` 是 VS Code 扩展入口模块，**不能直接用 `node extension.js` 运行**（`vscode` 模块只存在于 VS Code 的扩展宿主进程中）。误用 `node` 运行时脚本会打印下面的正确启动指引。

使用方式（任选其一）：

- **安装 `.vsix` 长期使用（最省事，打开任意 `.ya` 自动生效）**：执行 `npx --yes @vscode/vsce package` 生成 `ya-lang-highlight-<版本>.vsix`（约 110 KB），然后执行 `code --install-extension ya-lang-highlight-<版本>.vsix` 安装到本机 VS Code（也可在扩展面板「… → 从 VSIX 安装」）。重启或重开 VS Code 窗口后，日常打开任何 `.ya` 文件即自动启用高亮与语言服务器。
- **一条命令拉起临时体验窗口（无需安装）**：在仓库根目录运行 `code --extensionDevelopmentPath="<本仓库绝对路径>"`，会打开一个已加载本扩展的新 VS Code 窗口。
- **VS Code 按 `F5` 调试开发**：本仓库已附带 `.vscode/launch.json`（配置「运行芽语言扩展」），在 VS Code 中打开仓库根目录直接按 `F5` 即可启动「扩展开发宿主」窗口。
- 以上方式若本机没有全局 `ya` 命令（未 `pip install -e .`），扩展会自动回退 `python -m ya lsp` 并把扩展目录的 `src/` 加入 `PYTHONPATH`（打包已包含 `src/` 与 `stdlib/`，标准库导入不受影响）；也可在 VS Code 设置里用 `ya.serverCommand` 指定启动命令。
- **其他编辑器**（Neovim / Helix 等）：将 `.ya` 文件的语言服务器命令配置为 `ya lsp`（或 `python -m ya lsp` 并设 `PYTHONPATH=src`），走标准 LSP 协议即可接入。

## 许可证

本项目采用 [MIT License](LICENSE) 开源。
