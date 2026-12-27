# 芽语言（Ya）语言规范 · 草案

**状态**：草案 v0.8.0（含当前主干未发布修订，2026-12-27）　**适用版本**：v0.8.0 之后的当前主干源码

> 本规范在 v1.0 之前允许随实现调整；v1.0 时冻结，之后不做破坏性改动。
> 凡标 ⚠️ 的条目为**待定问题**，实现到对应特性前必须给出结论并回填。

---

## 1. 源码文件

- 后缀：`.ya`。
- 编码：UTF-8（无 BOM）；换行：`\n`。这一条由 `.gitattributes` 与 `.editorconfig` 约束，后续由 `ya fmt` 检查。
- 一个 `.ya` 文件即一个模块，文件名（去掉后缀）为默认模块名。
- 程序入口：`main` 函数，所在文件由 `ya.toml` 的 `entry` 指定（默认 `src/main.ya`）；直接运行单个文件时入口取该文件的 `main`。

```ya
# 这是第一个程序
fn main() {
    print("你好，世界")
}
```

## 2. 词法

### 2.1 空白与注释

- 空白：空格、制表符、换行，用于分隔词法单元；缩进不参与语法判定（不像 Python）。
- 注释：`#` 到行尾。注释是给人看的，不影响程序含义。

### 2.2 关键字（26 个）

```
fn      let     var     if      else    match
for     in      while   return  break   continue
type    use     pub     true    false   and
or      not     trait   impl    Some    None
Ok      Err
```

- `main` 是约定的入口函数名，不是关键字。
- 关键字不能作为标识符使用。
- `where`、`self` 是仅在泛型约束/方法接收者位置识别的上下文关键字；`with` 也仅在记录更新语法位置识别。
- 枚举的各分支在源码中用竖线 `|` 分隔。

### 2.3 标识符

- 规则：Unicode 字母或下划线开头，后接 Unicode 字母、数字或下划线。
- 支持中文，且**中英文可以在同一文件、同一表达式里自由混用**。例如 `let 姓名 = "小芽"`、`let price = 5.5`。
- **官方风格约定**：官方示例、标准库、包生态统一使用**英文标识符**；中文标识符是合法能力而非官方风格。字符串内容与报错信息始终为中文。
- `ya fmt` 不改写标识符；后续如有命名检查，只作提示不作错误。

### 2.4 字面量

| 种类 | 写法 | 类型 |
| ---- | ---- | ---- |
| 整数 | `42`、`-7`、`1_000_000`（下划线仅为分隔，不改变值） | `Int` |
| 小数 | `3.14` | `Float` |
| 文本 | `"你好"`，支持 `{表达式}` 插值 | `String` |
| 布尔 | `true`、`false` | `Bool` |
| 列表 | `[1, 2, 3]` | `List<Int>` |

- 文本中的 `{表达式}` 在运行时求值并转成文本插入；字面花括号用 `\{` 与 `\}` 转义（Q7 已定）。
- `None`、`Some`、`Ok`、`Err` 是构造器，不是字面量。

## 3. 类型

### 3.1 基本类型

| 类型 | 说明 |
| ---- | ---- |
| `Int` | 64 位有符号整数；**溢出报运行时错误 E0702**（不回绕，v0.1 已定）。除法与取余向 0 截断，`-7 / 2 == -3`、`-7 % 3 == -1` |
| `Float` | 64 位双精度浮点；转 `Int` 时向 0 截断；不支持取余 `%` |
| `Bool` | `true` / `false` |
| `String` | UTF-8 不可变文本，`len()` **按字符数**计（v0.1 已定）；`+` 只用于文本拼接；v0.3 起支持 `at`、`slice`、`find`、`contains`、`starts_with`、`ends_with`、`replace`、`split`、`trim` |

### 3.2 复合类型

| 类型 | 写法示例 | 说明 |
| ---- | -------- | ---- |
| 列表 | `List<Int>` | 有序、可增长、元素类型一致 |
| 映射 | `HashMap<String, Int>` | 内建泛型键值对集合；键限 `Int`/`Float`/`Bool`/`String`。`HashMap()` 由期望类型补全类型参数，方法：`len`、`is_empty`、`get`、`contains_key`、`insert`、`remove`、`keys`、`values`、`clear`；`insert`/`remove` 返回旧值的 `Option<V>`。旧 `stdlib/map.ya` 的 `StrIntMap`（String 键 → Int 值）仍保留为不可变轻量映射 |
| 集合 | `HashSet<Int>` | 内建泛型哈希集合；元素限 `Int`/`Float`/`Bool`/`String`。`HashSet()` 由期望类型补全类型参数，方法：`len`、`is_empty`、`contains`、`insert`、`remove`、`clear`；`insert`/`remove` 返回 `Bool` |
| 记录 | `type Person = { name: String, age: Int }` | 有名字段；支持泛型记录 `type Box<T> = { value: T }` |
| 枚举 | `type Shape = \| Circle(radius: Float) \| Rect(width: Float, height: Float)` | 和类型，配合 `match` 使用 |
| 可选 | `Option<T>` | `Some(v)` 或 `None`，取代空值 |
| 结果 | `Result<T, E>` | `Ok(v)` 或 `Err(e)`，取代异常 |

### 3.3 函数类型

- 写法：`fn(Int, Int) -> Int`；函数是一等公民，可作参数、返回值与变量/字段标注。
- 函数值来源：具名函数（`let f = add`）、lambda 表达式（`fn(x: Int) -> Int { x * 2 }`）、嵌套局部函数，以及带字段的枚举构造器（`let mk = Circle`，可当函数调用）。保存函数值的变量可直接加 `(...)` 调用；对非函数值调用（如 `x(2)`）编译期报错。
- 闭包：lambda 与嵌套函数可使用其定义处的外层变量，支持返回捕获环境的函数（如 `make_adder(10)` 返回的函数）；闭包与具名函数在解释器、JS 后端行为一致。
- 函数/lambda 的参数与返回值**必须**写出类型；局部变量类型自动推导。

### 3.4 类型规则

1. **禁止隐式转换**：`Int` 与 `Float` 不能直接混算，须写 `3.to_float()`；`String` 与任何非文本都不能用 `+` 拼接。
2. **条件必须是 `Bool`**：`if`、`while` 的条件位置放整数或文本直接报错（E03xx）。
3. **默认不可变**：`let` 绑定不可重新赋值，`var` 才允许。
4. **穷尽性检查**：对枚举做 `match` 必须覆盖所有分支；对 `Bool` 需覆盖 `true`/`false`；对 `Int`/`Float`/`String` 列出部分字面量后必须用 `_` 兜底（否则 E0501）。允许**最多一个** `_` 通配分支且必须放在最后（Q4 已定）。重复分支报 E0502，不支持的类型（如 List）报 E0503，模式与匹配类型不符报 E0312。
5. **泛型与接口**：内建泛型 `List<T>`、`Option<T>`、`Result<T, E>`、`HashMap<K, V>`、`HashSet<T>` 已实现且可嵌套（如 `List<Option<Int>>`、`HashMap<String, List<Int>>`）；支持用户自定义泛型类型/记录、泛型函数、泛型 `impl<T> ...` 与 `where T: 接口名` 约束；`trait` 声明接口方法签名，`impl Trait for Type` 实现接口、`impl Type` 定义固有方法。调用处由实参与期望类型自动推断泛型实参，缺少接口实现、缺少 `where` 约束或无法推断时报中文诊断（E0301 / E0309 等）；`HashMap`/`HashSet` 的不可哈希键类型（如 `List<Int>`、记录）在检查期报错。接口目前用于实现一致性检查、约束解析与静态方法调用，不作为独立的值类型（无 trait 对象/动态分发）。
6. **没有空值**：不存在 `null` / `nil`；所有可能缺失的值都必须用 `Option<T>` 表示。`None`、`Ok(v)`、`Err(e)` 与空列表 `[]` 缺少类型参数时，必须由期望类型（标注、参数、返回类型、match 上下文）补全，补不出报 E0309。
7. **浅不可变绑定**：`let` 只保证名字不能重新指向另一个值，不深度冻结对象——`let` 绑定的列表内容仍可 `push`、`set`、`remove_at`；把同一个列表传给函数后，函数里的 `.push` 也会改到调用方看到的列表。`String` 与记录字段值本身不可原地改写；`record with { ... }` 会返回一条新记录而不修改原记录。需要函数不改动外部列表时，先复制新列表再处理（`stdlib.map.StrIntMap` 的 insert/remove 即采用返回新映射的语义）。

## 4. 声明与语句

### 4.1 函数

```ya
fn factorial(n: Int) -> Int {
    if n <= 1 {
        1
    } else {
        n * factorial(n - 1)
    }
}
```

- 函数体最后一个表达式的值即返回值；也可用 `return` 提前返回。
- 无返回值的函数**省略 `->`**（v0.1 已定，Q3）；写了 `-> Void` 也可以，效果相同。函数体最后一个表达式的值即返回值；用 `print(...)` 这类不产生值的调用作结尾时，视为没有返回值。
- 函数可递归调用自身（类型签名已写明，递归推断无障碍）。

### 4.2 变量

```ya
let name = "世界"      # 不可变
var total = 0          # 可变
total = total + 1
```

- `let` 声明不可变绑定，重复赋值是编译错误 **E0403**（v0.1 已定，Q8）；函数参数同样不可重新赋值。
- `var` 声明可变绑定。
- 同一作用域内重复声明同名变量：报错 E0402。

### 4.3 分支与匹配

```ya
if n <= 1 { 1 } else { 0 }

match shape {
    Circle(r) => 3.14159 * r * r
    Rect(w, h) => w * h
}
```

- `if` 必须带 `else` 才能作为表达式产生值；不带 `else` 却被当作值使用时，报 **E0301**（v0.1 已定）。
- `match` 分支必须穷尽（见 3.4 第 4 条）；分支体是表达式或 `{ 块 }`，各分支类型必须一致（E0301）。`match` 是表达式，可作值使用，各模式绑定的名字只在该分支内可见。
- 除了枚举/Option/Result 构造器模式，`match` 还支持 `Int`、`Float`、`String`、`Bool` 字面量模式（如 `1 => ...`、`-2 => ...`、`"保存" => ...`、`true => ...`）与 `_` 兜底。Bool 可写 `true`、`false` 两个分支穷尽，也可加 `_`。
- 枚举分支构造用位置参数：`Circle(2.0)`；无字段分支直接用名字：`Red`。记录构造用命名参数，顺序任意但必须齐全：`Person(name: "小芽", age: 3)`；字段访问：`p.name`（E0311）。
- 记录局部更新：`p with { age: p.age + 1 }` 或 `p with { name: "新名", age: 4 }` 返回一条同类型的新记录，原记录不变。可只写要改的字段（字段名须存在、不能重复，值类型须匹配，否则 E0311/E0402/E0301）；`with` 是仅在该语法位置识别的上下文关键字，不是保留字。

### 4.4 循环

```ya
for i in 1..=100 { ... }   # 闭区间 1 到 100
for item in items { ... }  # 遍历列表
while cond { ... }
```

- `1..=100` 为闭区间（含两端）；`0..100` 为半开区间（不含 100，Q5 已定）。起点 ≥ 终点时循环体一次都不执行。区间只能直接写在 `for` 里（E0307）。
- `for x in 列表` 遍历列表元素；列表元素类型必须一致（E0310）。列表方法：`len()` 返回元素个数；`get(i)` 取元素；`push(v)` 原地追加；`set(i, v)` 原地替换第 i 个元素；`remove_at(i)` 原地移除并返回被移除的元素；`contains(v)` 返回是否包含该元素（Bool）。`get`/`set`/`remove_at` 下标越界均报运行时 E0705。
- `for` 与 `while` 只能作语句使用，不产生值；循环体内可用 `break` 跳出当前最内层循环、用 `continue` 进入下一次迭代（写在 `if`/`match` 块内同样有效），在循环外写报 E0207。

### 4.5 模块与可见性

```ya
use utils.text           # 引入模块
pub fn helper() -> Int { 1 }   # 对外公开
fn internal() -> Int { 2 }     # 模块私有
```

- `use a.b` 按第 9 节的顺序查找 `a/b.ya`，模块名取路径最后一段（`b`），用 `b.名字` 访问模块里的函数、类型与枚举构造器（Q9 已定）。
- `pub` 可修饰 `fn` 与 `type`；没有 `pub` 的声明仅本模块可见（E0602）。找不到模块 E0601、循环导入 E0603、模块里没有这个名字 E0604、同一文件里模块名冲突 E0605。
- 模块里的 `use` 相对该模块自己的目录解析；被导入模块里的 `main` 不会被执行。
- 项目依赖（v0.5 起）：`ya.toml` 的 `[dependencies]` 支持 `{ path = "../包目录" }` 与本地芽圃目录（`YA_NURSERY`，默认 `~/.ya/nursery/`）的精确版本；依赖包 `tools` 的源码在 `<依赖根>/src/`，`use tools` 加载 `src/tools.ya`，`use tools.extra` 加载 `src/extra.ya`。依赖名必须与对方包 `name` 一致，声明了 `version` 时精确匹配。`use stdlib.*` 在随编译器分发的标准库目录（包数据 `ya.stdlib`）中查找；其余模块的查找顺序为：当前文件所在目录 → 当前工作目录 → 编译器项目根目录（兼容源码运行）→ 入口目录 → 项目入口目录 → 依赖包。
- 静态芽圃远程依赖（v0.8 起）：配置 `[registry] url = "..."`（或依赖内联 `{ version = "0.1.0", registry = "..." }`、环境变量 `YA_REGISTRY`）指向静态 `index.json` 后，本地目录找不到的版本会从索引下载 zip 并校验 sha256 后存入本地缓存（`YA_CACHE`，默认 `~/.ya/cache`，按索引来源隔离，支持离线复用）。未配置索引时不联网。`ya fetch [--offline]` 预拉取依赖，`ya pack [--index 目录]` 打包并更新索引；版本号仅精确匹配，不支持语义化版本范围。

### 4.6 接口、实现与泛型声明

```ya
trait Show { fn show(self) -> String }

type Person = { name: String, age: Int }
impl Show for Person {
    fn show(self) -> String { "{self.name}:{self.age}" }
}
impl Person {
    fn greet(self, prefix: String) -> String { prefix + self.name }
}

type Box<T> = { value: T }
impl<T> Box<T> {
    fn get(self) -> T { self.value }
}

fn wrap<T>(v: T) -> Box<T> { Box(value: v) }
fn describe<T>(v: T) -> String where T: Show { v.show() }
```

- `trait` 体里只写方法签名（每个方法第一个参数为 `self`）；`impl Trait for Type` 必须为该接口声明的每个方法提供实现，且参数/返回类型与接口签名一致，否则检查期报错。
- 固有 `impl Type { ... }` 为类型添加方法；方法体与函数一样可用 `self` 访问接收者。接口方法与固有方法均用 `值.方法(参数...)` 调用。
- 泛型类型参数写在 `type`/`impl`/`fn` 名之后（`type Box<T>`、`impl<T> Box<T>`、`fn wrap<T>`），泛型记录构造时推断或按字段期望类型检查；函数返回值、参数与 `where` 约束中的类型参数在调用处用实参类型替换。
- 约束写法 `where T: Show` 表示只能用实现了 `Show` 的类型调用该泛型函数；不满足约束（如实参类型未 `impl Show`，或泛型函数体内对未约束的类型参数调用接口方法）时检查期报错（E0301）。
- 目前不支持在调用处显式写泛型实参（如 `wrap<Int>`），也不支持接口作为值类型；这些留待后续版本评估。

## 5. 表达式与运算符

| 类别 | 符号 | 说明 |
| ---- | ---- | ---- |
| 算术 | `+` `-` `*` `/` `%` | `Int` 与 `Int` 得 `Int`；`Float` 与 `Float` 得 `Float`；`+` 也用于 `String + String` 拼接 |
| 比较 | `==` `!=` `<` `<=` `>` `>=` | 结果 `Bool`；比较两边的类型必须一致 |
| 逻辑 | `and` `or` `not` | 仅用于 `Bool`；**`and`/`or` 短路**（v0.1 已定，Q6）：左边已能决定结果时不再计算右边 |
| 区间 | `a..=b`、`a..b` | 仅用于 `Int`，出现在 `for` 中；前者含终点，后者不含 |
| 成员 | `value.method()`、`record.field` | 方法调用与记录字段访问；列表方法 `len/get/push/set/remove_at/contains`，文本方法 `at/slice/find/contains/starts_with/ends_with/replace/split/trim` |
| 构造 | `Some(v)`、`None`、`Ok(v)`、`Err(e)`、`Ctor(...)`、`Type(字段: 值, ...)`、`[a, b]` | 枚举、记录与列表构造 |
| 内建函数 | `print`、`input`、`read_file`、`write_file`、`random`、`abort` | v0.3 起文件读写返回 `Result`，`abort` 触发 E0706 |

- 优先级（从高到低）：成员调用与后缀 `?` → 一元 `-` → `*` `/` `%` → `+` `-` → 比较与 `not` → `and` → `or`。
- `not` 的优先级低于比较运算：`not a < b` 与 `not (a < b)` 等价（`not` 只能作用于 Bool，比较表达式算出 Bool 后由它取反）。
- **后缀 `?`（v0.9 新特性）**：用于返回 `Result<T, E>` 或 `Option<T>` 的函数中。`Result` 遇到 `Ok(v)` 得到 `v`、遇到 `Err(e)` 立即从当前函数返回该 `Err`；`Option` 遇到 `Some(v)` 得到 `v`、遇到 `None` 立即返回 `None`。要求当前函数的外层返回类型与 `?` 左侧一致（`Result` 的错误类型参数 E 也必须一致，否则报 E0301）；在 `main` 这类无返回值函数或顶层 REPL 中写 `?` 报 E0301。

## 6. 报错

**四段式**：错误码 + 位置 + 人话描述 + 修改建议。格式与错误码分段见 [ERRORS.md](ERRORS.md)。

## 7. 风格约定（非强制，但官方代码遵守）

1. 官方示例、标准库、包生态用英文标识符；字符串和注释用中文。
2. 缩进 4 个空格；行尾不留空白；文件末尾留一个空行。
3. 类型名用大驼峰 `Shape`、`Person`；函数与变量用小写蛇形 `factorial`、`to_float`。
4. 标准库模块名为英文小写：`text`、`list`、`map`、`math`、`io`、`test`。

## 8. 待定问题清单（实现前必须回填）

| 编号 | 问题 | 结论 | 最晚决定时间 |
| ---- | ---- | ---- | ------------ |
| Q1 | `Int` 溢出的行为 | ✅ 报错 E0702，不回绕 | v0.1 求值器实现前 |
| Q2 | 字符串长度按字符还是字节 | ✅ `len()` 按字符数 | v0.1 `text` 模块实现前 |
| Q3 | 无返回值函数是否省略 `->` | ✅ 省略 `->` 表示无返回值；写 `-> Void` 也可 | v0.1 语法分析前 |
| Q4 | `match` 是否允许 `_` 通配 | ✅ 允许最多一个 `_`，必须放最后 | v0.2 穷尽性检查前 |
| Q5 | 是否同时提供半开区间 `..` | ✅ 提供 `a..b`（不含终点），与 `a..=b` 并存 | v0.2 `for` 展开前 |
| Q6 | `and`/`or` 是否短路 | ✅ 短路 | v0.1 求值器实现前 |
| Q7 | 文本中字面花括号的转义写法 | ✅ `\{` 与 `\}` | v0.1 字符串插值实现前 |
| Q8 | 对不可变变量赋值的错误码编号 | ✅ E0403 | v0.1 类型检查前 |
| Q9 | 方法调用语法 `x.m()` 与模块函数的统一规则 | ✅ `值.方法()` 调方法；导入模块后用 `模块名.名字` 调模块函数/构造器/类型 | v0.2 标准库开发前 |
| Q10 | 是否允许顶层语句（不在函数内写代码） | ✅ 不允许；顶层只能写 `fn`、`type` 和 `use`，语句要放进函数（报 E0203） | v0.1 语法分析前 |
| Q11 | REPL 里能否直接写语句 | ✅ 仅 `ya repl` 允许顶层 `let`/`var`/赋值/表达式；源文件仍按 Q10 | v0.4 REPL 实现前 |

## 9. 当前实现范围（v0.8.0 及当前主干）

**已实现**：

- v0.1～v0.3 全部特性：函数、基础类型、`let`/`var`、分支与循环、`type` 枚举/记录、`match`、列表、`Option`/`Result`、`use`/`pub` 模块、半开区间、`ya run`/`ya check`/`ya fmt`/`ya test`、标准库六个模块、VS Code 语法高亮与入门教程。
- v0.4 新增：`ya repl` 交互式解释器（增量名称解析/类型检查/求值、跨输入保留变量/函数/类型/导入、多行输入、出错回滚、`:help`/`:vars`/`:reset`/`:quit` 命令）；文档网站生成器 `tools/build_site.py`（零依赖生成首页与入门教程/语言规范/错误码手册/开发方案静态站点）；新错误码 E0206（`return` 只能写在函数里，仅在 REPL 顶层触发）。
- v0.5 新增：JavaScript 后端（`ya build [文件] [-o 输出.mjs]` 生成独立 `.mjs` 与内联脚本的 `.html`，可在 Node 与浏览器运行，整数用 BigInt 做 64 位检查，运行时错误与求值器保持四段式中文输出一致）；`ya new 项目名` 生成 `ya.toml`、`src/main.ya`、`tests/ya/main_test.ya`；`ya run`/`ya check`/`ya build` 省略文件时读取当前目录向上最近的 `ya.toml` 项目入口；`[dependencies]` 路径依赖与本地芽圃目录精确版本依赖雏形；新命令行错误码 E0003/E0004/E0005；`ya test` 改为按当前工作目录运行测试。
- v0.6 新增：基于 Pyodide 的在线演练场、`ya build` 产物与求值器逐字对齐、`input()` 弹窗交互。
- v0.7 新增：`ya lsp` 语言服务器与 VS Code 扩展（实时诊断、悬停、补全、定义跳转）。
- v0.8 新增：`ya.toml` 静态芽圃远程拉取与 sha256/离线缓存校验、`ya fetch`、`ya pack`、官方 Pages 示例芽圃。
- **当前主干未发布新增**：标准库作为 `ya.stdlib` 包数据随 wheel 分发（非编辑安装后可直接 `use stdlib.*`）；字面量 `match`、`break`/`continue`、`not` 低于比较、`?` 后缀提前返回；记录 `with` 更新、列表 `.set/.remove_at/.contains`；`stdlib.map` 的 `IntMap` 更名为 `StrIntMap`；多错误恢复与上下文报错、解释器/JS 运行时渲染一致；LSP 模块补全、签名帮助与快速修复；token 级 `ya fmt`；支持独立 `test_` 函数的 `ya test`；演练场 Pyodide 镜像与离线包部署。
- **当前主干三层能力补齐**：① 函数值/lambda/闭包与带字段枚举构造器作值；② `trait` 接口 + `impl Trait for Type`/固有 `impl`/泛型 `impl<T>` + 用户自定义泛型类型/函数与 `where` 约束；③ 内建通用 `HashMap<K,V>`/`HashSet<T>`（允许的键/元素类型限 `Int`/`Float`/`Bool`/`String`，解释器与 JS 后端 HashMap 采用哈希键、HashSet 采用哈希值）、`Option` 的 `is_some/is_none/unwrap_or/ok_or`、`Result` 的 `is_ok/is_err/unwrap_or/ok/err/map_err`、列表 `.try_get`、字符串 `.try_to_int/.try_to_float/.try_at`、内建 `from_code_point`；标准库新增 `stdlib.json`（`Json` 类型体系 + `parse/stringify` 等，错误用 `Result`）、`stdlib.regex`（非法正则返回 `Err`）、`stdlib.time`、`stdlib.args`（命令行参数，`ya run -- 参数...` 透传）与 `command_args`；修复递归函数内层 `var` 声明覆盖外层同名局部变量的作用域问题（`_Env.declare`）。新增 `tests/test_v10.py` 8 项回归；全量 86 项 unittest 通过。

**未实现（计划后续版本）**：接口动态分发（trait 对象）与调用处显式泛型实参、通用高阶集合算法 `map/filter/sort` 的标准库补充、REPL 历史与补全、芽圃语义化版本范围与 Web 上传/搜索平台（其余已实现：静态芽圃远程拉取、在线演练场、语言服务器、字面量 `match`、`break`/`continue`、后缀 `?`、函数值/闭包、trait/impl/用户自定义泛型、HashMap/HashSet、json/regex/time/args 标准库）。

**测试文件约定**：`ya test` 发现名为 `*_test.ya` 的文件后——① 文件含 `fn main()` 时，按旧模式整文件运行一次 `main`（文件中其他以 `test_` 开头的辅助函数不会被单独拆开）；② 文件不含 `main` 时，按源码顺序发现并逐个运行无参数、省略返回类型的 `fn test_名字()`，每个用例使用新的解释器实例隔离执行，失败不阻断后续用例，最后打印 `测试通过：通过数 / 总数` 并列出未通过用例。默认在 `ya.toml` 所属项目根目录的 `tests/ya/` 下查找（无项目则查当前目录下 `tests/ya`），也可显式传入目录或单个文件路径。`ya fmt` 支持省略路径（默认当前目录）与 `--check` 差异输出。

**REPL 补充规则**：REPL 顶层语句仅存在于交互环境（源文件顶层仍按 Q10 报 E0203）。单条输入先整体解析、检查，全部通过才顺序执行；任何错误都回滚本次输入的变量、函数、类型、导入与环境。表达式语句回显结果（文本带双引号）；无返回值语句不输出。管道输入（非 TTY）不打印欢迎语与提示符。`use` 在 REPL 中按与源文件相同的顺序查找模块并增量编译。

**作用域规则**：内层代码块可以 `let` 同名变量遮蔽外层（允许）；同一作用域内重复声明报 E0402；变量不能与函数名、构造器名、内建名重名。循环变量与 `match` 模式绑定在其分支/循环体内可见，结束后不可见。REPL 顶层 `let`/`var` 属于会话全局作用域，函数体可读取顶层变量并给顶层 `var` 赋值。

**类型规则补充**：

- `==` / `!=` 两边类型必须相同；`<` `<=` `>` `>=` 只用于 `Int`、`Float`、`String`（按字符编码顺序比较）；
- `Float` 不支持 `%`；方法调用只能写成 `值.方法名()`，不支持把方法当值；
- `Int.to_float()` 之外不存在隐式转换；
- 类型用 canonical 名比较：本模块内写 `Shape`，跨模块写 `text.Shape`，指向同一类型定义的两种写法视为同一类型；
- 模块解析顺序（见 4.5 节）：当前文件所在目录 → 当前工作目录 → 随编译器分发的标准库目录（`use stdlib.*`）→ 编译器所在项目根目录 → 入口目录 → 项目入口目录 → 依赖包，全部找不到才报 E0601。
