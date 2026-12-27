# v0.5「成苗」阶段范围与实现笔记

**状态**：已完成（2026-12-27）
**验收**：`ya build` 把 `.ya` 编译为独立的 `.mjs` 与可在浏览器直接打开的 `.html`；不安装芽编译器也能打开页面运行小工具；`ya new` 生成项目骨架，`ya run`/`ya check`/`ya build` 支持 `ya.toml` 项目模式与本地依赖雏形；测试全绿。

## 1. 本阶段只做这几件事

1. JavaScript 后端 `src/ya/js.py`：把入口及其全部依赖模块编译为一个独立的 ES Module（`.mjs`），可在 Node 或浏览器中运行
2. `ya build [文件] [-o 输出.mjs]`：产出 `.mjs` 与同名 `.html`；默认输出到 `dist/<包名或文件名>.mjs`（项目模式按 `ya.toml` 的入口与包名）
3. `ya new 项目名`：生成项目骨架 `ya.toml`、`src/main.ya`、`tests/ya/main_test.ya`
4. 项目配置 `ya.toml` 与依赖管理雏形：`ya run`/`ya check`/`ya build` 省略文件时读取当前目录向上最近的 `ya.toml`；`[dependencies]` 支持本地 `{ path = ... }` 与本地芽圃缓存（精确版本）
5. 新增命令行错误码 E0003（项目配置错误）、E0004（依赖解析失败）、E0005（`ya new` 目标不可用）；修复 `ya test` 在非仓库目录运行时的工作目录问题
6. 新增 `examples/12_tip_calc.ya`、`tests/test_v05.py`，版本升到 0.5.0，更新文档、CI 并 git 提交 + tag v0.5.0

**不做**（记入 FUTURE / 后续版本）：内建泛型 `Map<K,V>`、用户自定义泛型与闭包、`?` 提前返回、REPL 历史与补全、在线演练场（需要把前端放到浏览器或提供在线服务）、芽圃远程拉取与语义化版本范围、语言服务器、错误信息截图视觉回归。

## 2. JavaScript 后端语义决定

- **Int 用 `BigInt`**：所有整数运算按 64 位有符号范围检查（E0702），除法与取余向 0 截断，除零报 E0701，与求值器行为一致；Float 用 JS `number`，除零同样报 E0701。
- **名字改写**：所有局部变量与参数改名为 `$v1`、`$v2`，函数改名为 `$f1`、`$f2`，避免中文标识符、JS 保留字、模块同名函数与遮蔽冲突；模块函数通过名称解析阶段绑定的 `Sym` 对象身份解析，不依赖字符串名字。
- **`return` 与块表达式**：`return` 编译为抛出 `__Return` 对象，由函数体捕获，因此表达式中的 `if`/`match`/块可以用箭头函数 IIFE 求值而不破坏提前返回的语义。
- **值表示**：枚举与 `Option`/`Result` 表示为 `{ __e, __t, __v, __f }`，记录表示为 `{ __r, __t, __f }`，列表用数组；`==`/`!=` 调用结构相等函数，与求值器的值相等语义一致。
- **文本按字符（Unicode 码点）处理**：`len`/`at`/`slice`/`find`/比较通过 `Array.from` 按码点计算，与求值器一致；文本插值与 `print` 的显示格式与求值器一致。
- **模块**：被导入模块全部编译进同一份输出，模块私有函数仅通过名字解析可见性约束；入口的 `main` 在生成文件末尾自动调用；构建时若缺少 `main` 或 `main` 带参数，报与运行期相同的 E0401 / E0302。
- **运行时错误**：沿用四段式中文报错，源码片段内嵌在生成文件中；E0701～E0707 与求值器输出一致（测试逐字比对快照）。
- **Node / 浏览器差异**：
  - Node：`print` 写 stdout，运行时错误写 stderr 并把退出码设为 1；`input()` 通过 `fs.readSync` 按字节缓冲逐行读取（不一次性读完整个 stdin），管道边写边处理、交互式终端按回车即返回一行，输入耗尽报 E0704；`read_file`/`write_file` 使用 `node:fs`。
  - 浏览器：`print` 追加到页面 `<pre id="ya-output">`，`input()` 使用 `prompt()`，弹窗文案取自最近一次 `input()` 以来 `print` 的内容（无新输出时为「请输入：」），输入结果回显到 `<pre>`；取消输入视为输入结束（E0704）；`read_file`/`write_file` 返回 `Err("浏览器里不能直接读写本地文件")`。
  - 生成文件用条件动态 `import("node:fs")`，浏览器打开时不会加载 Node 模块；HTML 页面把 JS 内联为 `<script type="module">`，双击（`file://`）即可运行，无需本地服务器。

## 3. 项目、构建与依赖雏形

- `ya.toml` 使用 Python 标准库 `tomllib` 解析，支持 `[package]` 的 `name`（英文包名，`[A-Za-z][A-Za-z0-9_-]*`）、`display`（中文展示名）、`version`（默认 `0.1.0`）、`entry`（默认 `src/main.ya`），以及 `[dependencies]`。
- 依赖写法：
  - `tools = { path = "../tools", version = "0.2.0" }`：相对项目根目录加载本地包，`version` 可省略，写了就精确校验；依赖名必须与对方包 `name` 一致；
  - `tools = "0.1.0"` 或 `tools = { version = "0.1.0" }`：从芽圃目录查找，环境变量 `YA_NURSERY` 指定目录（默认 `~/.ya/nursery/`），接受 `<目录>/<包名>/<版本>/` 或 `<目录>/<包名>/`（版本需精确匹配）。
- 导入约定：项目依赖包 `tools` 的源码位于 `<依赖根>/src/`；`use tools` 加载 `src/tools.ya`，`use tools.extra` 加载 `src/extra.ya`（也兼容 `src/tools/extra.ya`）。模块查找顺序保持「当前模块目录 → 工作目录 → 编译器根目录 → 入口目录 → 项目入口目录 → 依赖包」。
- `ya build` 默认：项目模式输出 `dist/<name>.mjs` 与 `dist/<name>.html`；指定文件模式输出 `dist/<文件名>.mjs` 与同名 `.html`；`-o` 可指定 `.mjs` 路径，`.html` 自动生成在同目录同名位置。
- 发布物格式：`.mjs` 为独立 ES Module，`node dist/xxx.mjs` 可直接运行；`.html` 把同一份 JS 内联进页面，标题取项目 `display` 或文件名。
- 版本匹配只支持精确字符串，不实现语义化版本范围与远程下载；芽圃上传/搜索留待 v1.0。

## 4. 新增错误码

| 码 | 含义 | 触发位置 |
| -- | ---- | -------- |
| E0003 | `ya.toml` 缺失、TOML 不合法或配置字段错误；命令行缺少项目/文件参数 | CLI / `project.py` |
| E0004 | 依赖包找不到、路径下没有 `ya.toml`、依赖名与包名不一致或版本不一致 | `project.py` |
| E0005 | `ya new` 项目名不合法或目标目录已存在 | CLI / `project.py` |

## 5. 收尾清单

- [x] JavaScript 后端（`.mjs`）与浏览器 HTML 发布物
- [x] `ya build`、`ya new`、项目模式 `ya run`/`ya check`，`ya test` 按当前工作目录运行
- [x] `ya.toml`、路径依赖与芽圃目录依赖雏形
- [x] `tests/test_v05.py` 覆盖后端输出/错误逐字比对、HTML 结构、项目与依赖；现有测试全绿
- [x] `examples/12_tip_calc.ya`
- [x] docs/SPEC.md、docs/ERRORS.md、README、CHANGELOG、FUTURE、GETTING_STARTED、PLAN、CI 同步；版本 0.5.0
- [x] git 提交 + tag v0.5.0
