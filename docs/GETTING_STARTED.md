# 芽语言（Ya）半小时入门

> 目标：从零开始，30 分钟写出并运行自己的第一个小程序，再把它发布成浏览器小工具。
> 编译与开发需要 Python 3.11 及以上；`ya build` 生成的 HTML 发布物无需安装 Python 或芽语言编译器。芽语言源码后缀 `.ya`，UTF-8 编码。

## 第 1 步：装好编译器（3 分钟）

在仓库根目录执行：

```bash
# Windows PowerShell
$env:PYTHONPATH = "src"; python -m ya --version
# bash / Git Bash
PYTHONPATH=src python -m ya --version
```

看到 `ya 0.5.0` 就成功了。也可以执行一次 `pip install -e .`，之后直接用 `ya` 命令。

新建 `hello.ya`：

```ya
fn main() {
    print("你好，世界！")
}
```

运行：

```bash
PYTHONPATH=src python -m ya run hello.ya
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

列表用 `[...]` 构造，元素类型必须一致；`.len()` 取长度，`.get(i)` 取下标元素，`.push(v)` 追加。`let` 不能重新赋值绑定，但列表内容可以 `push`。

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

`use stdlib.text` 导入仓库根目录下的 `stdlib/text.ya`，之后用 `text.函数名` 调用。标准库共六个模块：

| 模块 | 用途 |
| ---- | ---- |
| `stdlib.text` | 长度、截取、查找、替换、切分、安全的 `to_int`/`to_float` |
| `stdlib.math` | 绝对值、取整、幂、平方根、随机整数、区间限制 |
| `stdlib.list` | 整数/文本列表求和、最值、查找、删除、反转、拼接 |
| `stdlib.map` | 字符串键到整数的映射 `IntMap` |
| `stdlib.io` | 读写文本文件、读一行输入 |
| `stdlib.test` | `assert_eq_int` / `assert_true` / `fail` 等断言 |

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
- `match` 必须覆盖所有分支（漏写报 E0501），或在最后写一个 `_ => ...` 兜底。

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
PYTHONPATH=src python -m ya check hello.ya     # 只做类型检查，不运行
PYTHONPATH=src python -m ya fmt hello.ya       # 统一缩进、空格与换行
PYTHONPATH=src python -m ya fmt --check hello.ya  # 只检查格式，不改文件
PYTHONPATH=src python -m ya test               # 运行 tests/ya/*_test.ya
```

出错时是「四段式」中文报错：错误码 + 行列位置 + 代码片段 + 修改建议，例如 `"三" + 1` 会报 E0301 并提示显式转换。查错误码见 [ERRORS.md](ERRORS.md)。

## 第 7 步：自己写模块与测试

把自己写的 `utils.ya` 放在文件旁边，在入口写 `use utils`，就能用 `utils.函数名()` 调用；只有加了 `pub` 的 `fn` 和 `type` 能被外部使用。

给自己的程序写断言：

```ya
use stdlib.test

fn main() {
    test.assert_eq_int(2 + 2, 4, "加法")
    print("断言通过")
}
```

把这类文件命名为 `xxx_test.ya` 放进 `tests/ya/`，`ya test` 就会自动运行它们。

## 第 8 步：用 REPL 随手试一试（2 分钟）

不想每次改文件再运行？在仓库根目录启动交互式解释器：

```bash
PYTHONPATH=src python -m ya repl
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

REPL 会记住你定义过的变量、函数、类型和 `use` 导入，函数里也能读写会话顶层的变量。输入出错只打印四段式报错，不会退出会话；多行输入会自动等待续行。输入 `:help` 可以查看 `:vars`、`:reset`、`:quit` 等命令。

## 第 9 步：做成项目并发布到浏览器（3 分钟）

一个完整的芽语言项目用 `ya.toml` 描述入口、版本和依赖。用 `ya new` 直接生成骨架：

```bash
PYTHONPATH=src python -m ya new hello-web
cd hello-web
PYTHONPATH=../src python -m ya run      # 运行项目入口 src/main.ya
PYTHONPATH=../src python -m ya test     # 运行 tests/ya 下的断言测试
PYTHONPATH=../src python -m ya build    # 生成 dist/hello-web.mjs 与 dist/hello-web.html
```

`ya build` 会把 `.ya` 编译成一个独立的 JavaScript 模块（`.mjs`）和一份 HTML 页面：

- 在命令行里运行：`node dist/hello-web.mjs`
- 在浏览器里运行：双击打开 `dist/hello-web.html`，不需要安装芽语言编译器，也不需要本地服务器

下面这段小费计算器可以直接构建成网页小工具（仓库里完整文件是 `examples/12_tip_calc.ya`）：

```ya
fn main() {
    print("请输入消费金额（元）：")
    let amount = input().to_float()
    print("请输入小费百分比（如 15）：")
    let percent = input().to_int()
    let tip = amount * percent.to_float() / 100.0
    print("小费：{tip.to_string()} 元")
    print("合计：{(amount + tip).to_string()} 元")
}
```

在浏览器里 `input()` 会弹出输入框，`print` 输出到页面上。做项目时还可以在 `ya.toml` 里写依赖：

```toml
[dependencies]
tools = { path = "../tools" }      # 本地包；也可以写成 tools = "0.1.0" 从本地芽圃目录查找
```

依赖包 `tools` 把源码放在 `src/` 下，入口项目里写 `use tools`（加载 `src/tools.ya`）或 `use tools.extra`（加载 `src/extra.ya`）。当前版本只支持精确版本匹配，远程芽圃与版本范围会在后续版本补齐。

## 接下来

- 想看完整语言规则：[SPEC.md](SPEC.md)
- 想查所有错误码：[ERRORS.md](ERRORS.md)
- 想看真实项目示例：仓库里的 `examples/11_wordbook.ya`（交互式单词本）和 `examples/12_tip_calc.ya`（网页小工具）
- 想参与开发：[PLAN.md](PLAN.md)；当前阶段的范围与实现笔记在仓库的 `docs/SCOPE_v0.5.md`
- 想离线看文档网站：在仓库根目录运行 `python tools/build_site.py`，再用 `python -m http.server 8000 -d site` 预览
