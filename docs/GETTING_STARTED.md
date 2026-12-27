# 芽语言（Ya）半小时入门

> 目标：从零开始，30 分钟写出并运行自己的第一个小程序，再把它发布成浏览器命令行式交互页。
> 编译与开发需要 Python 3.11 及以上；`ya build` 生成的 HTML 发布物无需安装 Python 或芽语言编译器。芽语言源码后缀 `.ya`，UTF-8 编码。

## 第 1 步：装好编译器（3 分钟）

先安装编译器（需要 Python 3.11 及以上）。克隆仓库后在**仓库根目录**执行普通安装，并确认版本：

```bash
python -m pip install .
ya --version
```

看到 `ya 0.9.0` 就成功了（普通安装后，`stdlib` 已随编译器一起装好）。**注意**：本教程与仓库主干同步；`v0.9.0` 已包含此前主干上的全部新特性（后缀 `?`、字面量 `match`、trait/impl、HashMap/HashSet、内建类型 `impl` 等），更早的 `v0.8.0` 及之前的发布包不含它们，装到旧版本请改用当前源码安装。想把当前源码打成 wheel 分发给别人，可执行 `python -m pip wheel . --no-deps -w dist/wheel`，再把生成的 `ya_lang-0.9.0-py3-none-any.whl` 用 `python -m pip install ...` 安装。如果终端找不到 `ya` 命令，把下文所有 `ya` 换成 `python -m ya` 即可。

新建 `hello.ya`：

```ya
fn main() {
    print("你好，世界！")
}
```

运行：

```bash
ya run hello.ya
```

输出 `你好，世界！`。**入口函数固定叫 `main`**，程序从它开始执行。注释用 `#`。

## 第 2 步：变量与类型（5 分钟）

芽语言是**静态强类型**：每个值都有明确类型，且**不做隐式转换**。

| 类型 | 写法 | 例子 |
| ---- | ---- | ---- |
| 整数 | `Int` | `42`、`-7` |
| 小数 | `Float` | `3.14` |
| 布尔 | `Bool` | `true`、`false` |
| 文本 | `String` | `"你好"`，支持 `{表达式}` 插值 |
| 列表 | `List<T>` | `[1, 2, 3]` |

`let` 声明不可变绑定，要改就写 `var`：

```ya
fn main() {
    let name = "小芽"
    var count = 0
    count = count + 1
    print("{name} 今年 {count} 岁")
    print("3.14 的整数部分是 {(3.14).to_int()}")
}
```

把 `3 + 3.14` 写在一起会报错，必须显式写 `3.to_float() + 3.14`。`if` 的条件也必须是 `Bool`，不能写 `if 1`。

## 第 3 步：函数、分支与循环（5 分钟）

函数体**最后一个表达式的值就是返回值**，也可以 `return` 提前返回；参数和返回值必须标类型。

```ya
fn factorial(n: Int) -> Int {
    if n <= 1 {
        1
    } else {
        n * factorial(n - 1)
    }
}

fn main() {
    var total = 0
    for i in 1..=10 {
        total = total + i
    }
    print("1 加到 10 是 {total}，5 的阶乘是 {factorial(5)}")
}
```

- `1..=10` 含两端；`0..10` **不含 10**（半开区间）。
- `for x in 列表` 遍历列表；`while 条件 { ... }` 是条件循环。

## 第 4 步：列表与标准库（5 分钟）

列表用 `[...]` 构造，元素类型必须一致；常用方法有 `.len()`、`.get(i)`、`.push(v)`、`.set(i, v)`（原位替换）、`.remove_at(i)`（移除并返回该元素）、`.contains(v)`。

> **注意「浅不可变」**：`let` 只表示变量名不能重新赋值，不代表它指向的列表被冻结——`let` 绑定的列表照样能 `.push()`；若把列表传给函数，函数里修改列表也会影响你手里的这份列表。想让原数据保持不变时，像 `stdlib.map` 一样返回新列表/新值。记录更新用 `旧记录 with { 字段: 新值 }`，它会返回新记录而不改原记录（例如 `p with { age: 4 }`）。

```ya
use stdlib.text
use stdlib.list

fn main() {
    let fruits = ["苹果", "香蕉", "梨"]
    fruits.push("橘子")
    for f in fruits {
        print("我喜欢{f}")
    }
    print("一共 {fruits.len()} 种：{list.join_strings(fruits, "、")}")
    match text.to_int("  -42  ") {
        Ok(n) => print("转成了 {n}")
        Err(reason) => print("转不了：{reason}")
    }
}
```

`use stdlib.text` 导入仓库根目录下的 `stdlib/text.ya`，之后用 `text.函数名` 调用。标准库共十一个模块（v0.3 首批六个，主干新增 `args`/`json`/`regex`/`time`/`path` 五个）：

| 模块 | 用途 |
| ---- | ---- |
| `stdlib.text` | 长度、截取、查找、替换、切分、安全的 `to_int`/`to_float`；`text.join(items, sep)` 一次性拼接文本列表 |
| `stdlib.math` | 绝对值、取整、幂、平方根、随机整数、区间限制 |
| `stdlib.list` | 整数/文本列表求和、最值、查找、删除、反转、拼接 |
| `stdlib.map` | 字符串键到整数值的轻量映射 `StrIntMap`（插入/删除返回新映射） |
| `stdlib.io` | 读写/追加文本文件、读一行输入、写标准错误、读环境变量、退出码 |
| `stdlib.path` | 路径文本处理：`path.join(parts)`、`dirname`、`basename`、`extname`、`is_absolute`（`/` 与 `\` 都算分隔符，返回值统一用 `/`） |
| `stdlib.test` | `assert_eq_int` / `assert_true` / `fail` 等断言 |
| `stdlib.args` | 命令行参数：`args.all()`、`len()`、`get(i)`、`has_flag("--x")`、`value("--name")`；`ya run 文件.ya -- 参数...` 与 Node 产物都会透传参数 |
| `stdlib.json` | JSON 解析与生成：`json.parse(text)` / `json.stringify(value)` 返回 `Result`，`Json` 类型体系可用 `json.null()`、`json.int(1)`、`json.object([...])` 等构造与 `json.get`/`json.at`/`json.as_*` 读取 |
| `stdlib.regex` | 正则匹配、查找、替换、切分：`matches`/`find_all`/`replace`/`split`，失败返回 `Err(原因)`（如非法正则）而不是中止程序 |
| `stdlib.time` | 时间：`time.now()`、`time.now_ms()` 当前时间戳，`time.elapsed_ms(start_ms)` 计算耗时 |

除了模块函数，还有几个直接可用的内建函数（解释器与 `ya build` 产物行为一致）：

| 内建函数 | 用途 |
| -------- | ---- |
| `print(...)` / `print_err(...)` | 打印到标准输出 / 标准错误（参数按空格连接，末尾换行） |
| `join_text(parts: List<String>, sep: String) -> String` | 把文本列表一次性拼好（O(n)）；需要「字符串构建器」时用 `var parts: List<String> = []` 循环 `parts.push(片段)`，最后 `text.join(parts, "")` |
| `read_file(path)` / `write_file(path, text)` / `append_file(path, text)` | 读、覆盖写、追加写，都返回 `Result`，失败给 `Err(原因)` |
| `env_get(name) -> Option<String>` | 读环境变量，没有则 `None` |
| `exit(code: Int)` | 立即结束程序，退出码取低 8 位（`exit(300)` → 44） |

## 第 5 步：枚举、记录与 match（7 分钟）

用 `type` 声明记录（命名字段）和枚举（`|` 分隔分支）：

```ya
type Person = { name: String, age: Int }
type Shape = | Circle(radius: Float) | Rect(width: Float, height: Float)

fn area(s: Shape) -> Float {
    match s {
        Circle(r) => 3.14159 * r * r
        Rect(w, h) => w * h
    }
}

fn main() {
    let p = Person(name: "小芽", age: 3)
    print("{p.name} 今年 {p.age} 岁，圆面积 {area(Circle(2.0))}")
}
```

- 记录用**命名参数**构造（顺序任意但必须齐全），用 `p.name` 访问字段。
- 枚举分支用**位置参数**构造，无字段分支直接用名字（如 `Red`）。
- `match` 必须覆盖所有分支（漏写报 E0501），或在最后写一个 `_ => ...` 兜底。除了枚举构造器，还能直接对 `String`、`Int`、`Float`、`Bool` 写字面量分支（例如菜单选项 `match choice { "1" => ... "2" => ... _ => ... }`）。

没有 `null`。可能缺失的值用 `Option<T>`（`Some(v)` / `None`），可能失败的操作用 `Result<T, E>`（`Ok(v)` / `Err(e)`）：

```ya
fn divide(a: Int, b: Int) -> Result<Int, String> {
    if b == 0 {
        return Err("除数不能为 0")
    }
    Ok(a / b)
}

fn main() {
    match divide(10, 2) {
        Ok(v) => print("结果是 {v}")
        Err(reason) => print("出错啦：{reason}")
    }
}
```

`None`、`Ok(v)`、`Err(e)` 与空列表 `[]` 需要由期望类型补全，例如 `let x: Option<Int> = None`。

## 第 6 步：检查、格式化与测试（5 分钟）

```bash
ya check hello.ya     # 只做类型检查，不运行
ya check hello.ya --json  # 机器可读：把诊断以单个 JSON 对象打到标准输出（退出码不变）
ya fmt hello.ya       # 统一缩进、空格与换行（省略文件时默认当前目录）
ya fmt --check hello.ya  # 只检查格式，不改文件（不符合时打印差异 diff）
ya test               # 运行 tests/ya/*_test.ya
```

`ya check --json` 输出形如 `{"version": …, "ok": false, "file": "hello.ya", "error_count": 1, "diagnostics": [{"code": "E0301", "severity": "error", "message": …, "hint": …, "path": "hello.ya", "line": 3, "column": 11, "length": 1, "related": []}]}`，标准错误保持为空，适合接进 CI 或编辑器；命令行级错误（找不到文件 `E0001`、没有项目入口 `E0003`）也以同样的诊断结构给出。

出错时是「四段式」中文报错：错误码 + 行列位置 + 代码片段 + 修改建议，例如 `"三" + 1` 会报 E0301 并提示显式转换。查错误码见 [ERRORS.md](ERRORS.md)。

## 第 7 步：自己写模块与测试

把自己写的 `utils.ya` 放在文件旁边，在入口写 `use utils`，就能用 `utils.函数名()` 调用；只有加了 `pub` 的 `fn` 和 `type` 能被外部使用。

给自己的程序写断言有两种方式。推荐**独立测试函数**：文件里不写 `main`，每个 `fn test_名字()`（无参数、不写返回类型）算一个独立用例，`ya test` 会用一个全新解释器逐个运行，前一个断言失败也不会挡住后面的用例，最后统一汇总：

```ya
use stdlib.test

fn test_addition() {
    test.assert_eq_int(2 + 2, 4, "加法")
}

fn test_subtraction() {
    test.assert_eq_int(5 - 3, 2, "减法")
}
```

旧式写法（或名字以 `test_` 开头的辅助函数所在文件）只要保留 `fn main()`，`ya test` 就会按原有「一个文件运行一次 `main`」的方式兼容执行。把这类文件命名为 `xxx_test.ya` 放进 `tests/ya/`（文件名后缀要求是 `_test.ya`，不是必须以 `test_` 开头）即可自动被发现。

## 第 8 步：用 REPL 随手试一试（2 分钟）

不想每次改文件再运行？在仓库根目录启动交互式解释器：

```bash
ya repl
```

```text
ya> let name = "小芽"
ya> "你好，{name}"
"你好，小芽"
ya> fn double(n: Int) -> Int { n * 2 }
ya> double(21)
42
ya> :quit
```

REPL 会记住你定义过的变量、函数、类型和 `use` 导入，函数里也能读写会话顶层的变量。输入出错只打印四段式报错，不会退出会话；多行输入会自动等待续行。输入 `:help` 可以查看 `:vars`、`:history`、`:reset`、`:quit` 等命令。

交互模式下可以按 `Tab` 补全（冒号命令、关键字、内建函数、会话里定义的名字，以及 `名字.` 之后的方法、字段与模块成员），按 `↑`/`↓` 翻历史；输入过的内容会记进 `~/.ya/repl_history`，下次启动还在（`:history` 看最近 20 条）。不想留历史可以用 `ya repl --no-history`，或用环境变量 `YA_REPL_HISTORY` 换路径（设为空串即禁用）。

## 第 9 步：做成项目并发布到浏览器（3 分钟）

一个完整的芽语言项目用 `ya.toml` 描述入口、版本和依赖。用 `ya new` 直接生成骨架：

```bash
ya new hello-web
cd hello-web
ya run      # 运行项目入口 src/main.ya
ya test     # 运行 tests/ya 下的断言测试
ya build    # 生成 dist/hello-web.mjs 与 dist/hello-web.html
```

`ya build` 会把 `.ya` 编译成一个独立的 JavaScript 模块（`.mjs`）和一份 HTML 页面：

- 在命令行里运行：`node dist/hello-web.mjs`
- 在浏览器里运行：双击打开 `dist/hello-web.html`，不需要安装芽语言编译器，也不需要本地服务器

下面这段小费计算器可以直接构建成浏览器交互页面（仓库里完整文件是 `examples/12_tip_calc.ya`）。注意：内置 `.to_float()` 遇到非数字会报运行时错误，稳妥做法是用 `text.to_float` 得到 `Result`，再用后缀 `?` 自动把失败原因提前返回：

```ya
use stdlib.text

type TipResult = { tip: Float, total: Float }

fn calc_tip(amount_text: String, percent_text: String) -> Result<TipResult, String> {
    let amount = text.to_float(amount_text)?
    let percent = text.to_float(percent_text)?
    let tip = amount * percent / 100.0
    Ok(TipResult(tip: tip, total: amount + tip))
}

fn main() {
    print("小费计算器")
    print("请输入消费金额（元）：")
    let amount_text = input()
    print("请输入小费百分比（如 15）：")
    let percent_text = input()
    match calc_tip(amount_text, percent_text) {
        Ok(r) => {
            print("小费：{r.tip.to_string()} 元")
            print("合计：{r.total.to_string()} 元")
        }
        Err(reason) => print("输入有误：{reason}")
    }
}
```

在浏览器里 `input()` 会弹出输入框，`print` 输出到页面上。做项目时还可以在 `ya.toml` 里写依赖：

```toml
[dependencies]
tools = { path = "../tools" }      # 本地包；也可以写成 tools = "0.1.0" 从本地芽圃目录查找
text_tools = "^0.1.0"              # 版本范围：取满足范围的最高版本
```

依赖包 `tools` 把源码放在 `src/` 下，入口项目里写 `use tools`（加载 `src/tools.ya`）或 `use tools.extra`（加载 `src/extra.ya`）。版本可以写精确版本号，也可以写语义化版本范围（`^1.2.0`、`~1.2`、`>=1.2.0 <2.0.0`、`1.x`、`*`，空格=同时满足、`||`=满足其一）；可配合本地芽圃目录或 `[registry].url` 远程拉取、本地缓存与离线 `ya fetch --offline`。`ya fetch` 会把解析结果写进项目根目录的 `ya.lock`，提交它就能让所有人装到同一批版本（`ya fetch --locked` 只按锁文件安装，`ya fetch --update` 重新解析到范围内最新版本）；完整规则见 README「远程依赖与芽圃」与 `docs/SPEC.md` §9。

## 接下来

- 想看完整语言规则：[SPEC.md](SPEC.md)
- 想查所有错误码：[ERRORS.md](ERRORS.md)
- 想看真实项目示例：仓库里的 `examples/11_wordbook.ya`（交互式单词本）和 `examples/12_tip_calc.ya`（浏览器交互小工具）
- 想参与开发：[PLAN.md](PLAN.md)；当前版本的更新与未实现清单见 `CHANGELOG.md`、`FUTURE.md`
- 想离线看文档网站：在仓库根目录运行 `python tools/build_site.py`，再用 `python -m http.server 8000 -d site` 预览
