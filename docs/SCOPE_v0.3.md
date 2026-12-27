# v0.3「展叶」阶段范围与实现笔记

**状态**：已完成（2026-12-27）
**验收**：标准库六个模块可用、错误码 ≥30 且全部配范例（已有 39 个，新增 E0706/E0707）、`ya fmt`、`ya test`、VS Code 高亮，陌生人照入门教程半小时能写出并运行第一个程序。

> 历史阶段记录：本文件描述该阶段的范围与决定；后续版本的实现进展以 CHANGELOG.md、docs/SCOPE_v0.5.md 与当前文档为准。

## 1. 本阶段只做这几件事

1. 内核补强（标准库依赖的最小能力）：String 内建方法（at/slice/find/contains/starts_with/ends_with/replace/split/trim）、内建函数 `read_file`/`write_file`/`random`/`abort`、新增 E0706/E0707；模块加载在「相对当前文件」之外回退 cwd，便于 `use stdlib.text`
2. 把 `stdlib/*.ya` 五个占位文件实现为真实模块，并新增 `stdlib/test.ya`（共六个模块）
3. `ya fmt <文件>`（含 `--check`）与 `ya test [目录]`
4. VS Code TextMate 语法规则（`syntaxes/ya.tmLanguage.json`）
5. 入门教程 `docs/GETTING_STARTED.md` 与 CI 多平台矩阵
6. 版本升到 0.3.0，黄金用例与文档同步，git 提交 + tag v0.3.0

**不做**（记入 FUTURE）：`Map<K,V>` 内建类型、用户自定义泛型函数与约束、一等函数/闭包、`?` 提前返回、`ya repl`、`ya new`/`ya build`、JS 后端、文档网站。

## 2. 语法与语义决定

- String 方法：`at(i)` 取单字符文本（下标越界 E0707）；`slice(a, b)` 半开区间 `[a, b)`；`find(s)` 返回 `Option<Int>`；`split(sep)` 返回 `List<String>`；`replace`/`trim`/`contains`/`starts_with`/`ends_with` 保持纯函数语义。
- `read_file(path) -> Result<String, String>`、`write_file(path, text) -> Result<Bool, String>`：文件不存在或编码错误返回 `Err(原因)`，不抛异常。
- `abort(text) -> Never`：触发运行时错误 E0706「断言失败」，供 `stdlib/test.ya` 使用。
- `random() -> Float`：返回 `[0, 1)` 的随机小数，供 `stdlib/math.ya` 使用。
- 模块解析顺序：当前文件所在目录 → 当前工作目录 → 编译器项目根目录 → 入口文件所在目录；全部找不到才报 E0601。
- `ya fmt`：4 空格缩进按括号深度重排、行尾去空白、运算符两侧空格、空行最多连续一行、LF 换行、文件末尾一个换行；不改动字符串与注释内容；`--check` 只报告差异不写回。
- `ya test`：递归发现 `*_test.ya`，逐个 `ya run` 执行，输出 `通过 N / M`；任一失败退出码 1。

## 3. 新增错误码

| 码 | 含义 |
| -- | ---- |
| E0706 | 断言失败 |
| E0707 | 文本下标越界或分隔符为空 |

## 4. 收尾清单

- [x] 内核补强 + stdlib 六模块 + fmt/test + 高亮 + 教程 + CI
- [x] 测试全绿（含新黄金用例 021+ 与 fmt/test 冒烟）
- [x] docs/SPEC.md、docs/ERRORS.md、CHANGELOG/README/FUTURE 更新；版本 0.3.0
- [x] git 提交 + tag v0.3.0