# 芽语言程序员视角评审：改进优先级与功能缺失清单

**状态**：基于 v0.9.0 发布源码（2026-12-28）；文中每条结论均对照源码或实际运行验证
**实测环境**：Python 3.13.16（解释器与类型检查器）、Node.js v22.23.2（`ya build` 产物）

> **推进状态（2026-12-28 更新）**：**P0 五项、P1 七项已全部落地，P2 八项已全部落地（位运算 / `**` / 科学计数法字面量；`ya check --json`；文本拼接与 IO 扩展；LSP 引用/重命名/文档符号/格式化；依赖版本范围 + lockfile；内建类型 `impl`；REPL 历史与补全；发版把主干特性纳入 `0.9.0`）**（已修复项在对应小节以「✅ 已落地」标注，复现用例保留作历史记录）。P0 实现与验收见 `CHANGELOG.md`「未发布」、`docs/SPEC.md` §9 的 Float 文本规则 / 正则公共子集 / JSON 嵌套深度上限 / 调用深度上限，以及自动差分测试 `tests/test_v11.py`（10 项）；P1 实现与验收见 `docs/SPEC.md` §9「P1 语言表达力补齐」、`tests/test_v12.py`（18 项双后端回归）与 380 行验收示例 `examples/13_word_freq.ya`（词频统计 + 排序输出，双端逐字一致）；P2-1 见 `docs/SPEC.md` §9「P2 数值运算与字面量补齐」与 `tests/test_v13.py`（13 项双后端回归），P2-3 见 `tests/test_v14.py`（5 项 `ya check --json` 回归），P2-2 见 `docs/SPEC.md` §9「P2 文本拼接与 IO 扩展」与 `tests/test_v15.py`（12 项双后端回归），P2-4 见 `docs/SPEC.md` §9「P2 LSP 重构能力」与 `tests/test_v16.py`（21 项 LSP 回归），P2-5 见 `docs/SPEC.md` §9「P2 依赖版本范围与锁文件」与 `tests/test_v17.py`（14 项版本范围与 lockfile 回归），P2-6 见 `docs/SPEC.md` §9「P2 内建类型 impl」与 `tests/test_v18.py`（21 项），P2-7 见 `docs/SPEC.md` §9「P2 REPL 历史与补全」与 `tests/test_v19.py`（26 项），P2-8 发版把主干特性纳入 `0.9.0`（版本号三处同步、CHANGELOG 转正式段、打 `v0.9.0` 标签并推送）。**P2 八项已全部落地**，P3 尚未开始，排期见第 7 节。

> 本文是「如果有人要拿芽语言写真实程序，会在哪里卡住」的评审记录，用于排期与验收，不改变现有规范口径。
> 对应规范见 [SPEC.md](SPEC.md)，报错规则见 [ERRORS.md](ERRORS.md)，暂缓点子见 [FUTURE.md](../FUTURE.md)。

---

## 0. 结论摘要

- 类型系统与报错体验（无 `null`、默认不可变、穷尽性检查、`?`、四段式中文报错、错误码快照、双后端逐字比对）完成度高于一般 0.x 项目，是这门语言的辨识度所在。
- 短板按影响排序：**① 双后端一致性有实测可见的漏洞且解释器递归会崩 ② 模式匹配与类型推断只有最小版本 ③ 标准库缺高阶集合层 ④ 性能与工具链停在「能跑」**。
- 实测发现的漂移（第 1 节）与现有文档「双后端语义逐字一致」的承诺不符，建议列为 v1.0 前的 P0。
- **✅ P0 已落地**：第 1 节的递归崩溃、Float 文本漂移、正则方言与英文报错、递归标准库深度崩溃均已修复，并补上双后端自动差分测试（`tests/test_v11.py`）。
- **✅ P1 已落地（2026-12-27）**：第 2、3 节列出的表达力短板已补齐——嵌套模式 + guard + 记录解构、下标与复合赋值、`for` 遍历 `String`/`HashMap`/`HashSet`、lambda 参数按期望类型推断（单条 `E0309` 不级联）、显式泛型实参 `id<Int>(3)`、`stdlib.list` 泛型高阶函数与 `xs.sort()/sort_by()`、`stdlib.test` 的泛型断言与 Float 近似比较；验收程序 `examples/13_word_freq.ya`（380 行）无需绕路且在双后端逐字一致，回归见 `tests/test_v12.py`（18 项）。
- **✅ P2-1 已落地（2026-12-27）**：位运算 `& | ^`、移位 `<< >>`、幂 `**`、科学计数法字面量与对应复合赋值已补齐（只用于 `Int` 的位运算与移位、64 位范围检查、移位位数 0～63、`**` 右结合且紧于一元负号、新增 `E0710`/`E0711`/`E0712`），嵌套泛型 `List<List<Int>>` 与 `>>` 词法兼容，回归见 `tests/test_v13.py`（13 项双后端差分）。
- **✅ P2-3 已落地（2026-12-27）**：`ya check --json` 把诊断以单个 JSON 对象打到标准输出（含错误码、位置、提示与关联位置），标准错误保持为空、退出码与文本模式一致，命令行级错误 `E0001`/`E0003` 也走同一结构，回归见 `tests/test_v14.py`（5 项）。
- **✅ P2-2 已落地（2026-12-27）**：内建 `join_text` 一次性拼接文本列表（`stdlib.text.join` / `stdlib.list.join_strings` 改为委托，循环拼接的 O(n²) 消失；「构建器」用 `List<String>` + `push` + 一次 `join` 表达），IO 补 `print_err`（stderr）、`append_file`（追加写）、`env_get`（环境变量）、`exit(code)`（退出码取低 8 位，两端一致），并新增纯芽语言实现的 `stdlib.path`（`join`/`dirname`/`basename`/`extname`/`is_absolute`），回归见 `tests/test_v15.py`（12 项双后端差分）。
- **✅ P2-4 已落地（2026-12-27）**：`ya lsp` 补齐 references、prepareRename + rename、documentSymbol 与 formatting（复用 `ya fmt`，编辑器可「保存即格式化」），并覆盖 P1/P2 新语法（下标与复合赋值、嵌套模式、`sort`/`sort_by` 成员补全、新 `for` 迭代类型、位运算与 `**`、新内建与 `stdlib.path` 的签名/补全/跳转），类型注解位置也支持悬停与跳转定义；回归见 `tests/test_v16.py`（21 项）。
- **✅ P2-5 已落地（2026-12-28）**：`[dependencies]` 支持语义化版本范围（`^1.2.3`、`~1.2`、`>=1.2.0 <2.0.0`、`1.x`、`*`，空格=同时满足、`||`=满足其一；预发布版本默认不满足范围），解析时按「本地芽圃目录 → 本地缓存 → 远程索引」取满足范围的最高版本，纯版本号声明保持旧的精确文本匹配；`ya fetch` 生成/更新 `ya.lock`（版本、来源、索引地址与包内容指纹），锁定版本仍满足声明时各命令直接按锁文件安装，`ya fetch --locked` 只按锁文件安装且不改写（CI 可复现）、`ya fetch --update` 忽略锁定版本重新解析；回归见 `tests/test_v17.py`（14 项）。
- **✅ P2-6 已落地（2026-12-28）**：内建类型可以写 `impl`——`impl Int { ... }` 固有方法与 `impl Show for Int { ... }` 接口实现都支持，覆盖 `Int`/`Float`/`Bool`/`String` 与 `List<T>`/`Option<T>`/`Result<T,E>`/`HashMap<K,V>`/`HashSet<T>`（别名 `Map`/`Set` 归一化），泛型内建类型只接受全泛型形式（`impl<T> List<T>`，按具体类型实参特化报 `E0301`）；内建方法表不可覆盖（同名报 `E0402`），同一类型不允许重名方法，泛型约束 `where T: Show` 对内建类型按 impl 登记判定并在运行时按类型名分派；注册表按编译单元共享（跨模块可见、跨编译单元不泄漏），REPL 增量登记且失败回滚；回归见 `tests/test_v18.py`（21 项，含双后端差分与格式化幂等）。
- **✅ P2-7 已落地（2026-12-28）**：`ya repl` 补上历史记录与 Tab 补全——每次提交（含多行输入与冒号命令）记入会话历史，交互模式落盘到 `~/.ya/repl_history`（环境变量 `YA_REPL_HISTORY` 改路径、设为空串禁用，另有 `ya repl --no-history` / `--history-file`），管道输入只在内存里记、不写文件；`:history` 查看最近 20 条，`:reset` 不清历史。补全按光标前的文本给出候选：行首 `:` 补冒号命令，其余位置补关键字、内建函数与会话里的变量/函数/类型/枚举分支/导入别名，`接收者.` 之后补成员（内建方法表、内建类型 `impl` 登记的方法、用户类型方法与记录字段、枚举分支、导入模块的函数与类型），交互模式下接 readline（Tab 补全 + ↑/↓ 翻历史，没有 readline 时安静跳过）；历史与补全的核心逻辑都是可单测的纯函数，回归见 `tests/test_v19.py`（26 项）。
- **✅ P2-8 已落地（2026-12-28）**：发版把主干特性纳入版本——`src/ya/__init__.py`、`pyproject.toml`、`package.json` 三处版本号同步到 `0.9.0`，`CHANGELOG.md` 的未发布段转为正式版本段 `v0.9 —— 繁叶`，README / SPEC / ERRORS / PLAN / GETTING_STARTED 的版本口径同步（`tools/check_docs.py` 通过），并打 `v0.9.0` 标签推送到 `origin`；`pip install .` 得到的版本与文档描述一致。
- 第 6 节列出**不建议改动**的取舍：无 `null`、无隐式转换、无异常、无运算符重载、无继承、无宏、`Int` 溢出报错。问题不在取舍本身，而在围绕它们的最小完整工具集尚未补齐。

---

## 1. P0：正确性与双后端一致性（实测复现）

### 1.1 解释器递归约 150～200 层直接抛 Python 原生堆栈

```ya
fn down(n: Int) -> Int { if n == 0 { 0 } else { down(n - 1) + 1 } }
fn main() { print(down(200)) }
```

- 实测：`down(100)` 正常输出 `100`；`down(200)` 解释器抛出未捕获的 `RecursionError: maximum recursion depth exceeded`（完整 Python traceback，非四段式中文报错）。
- 同一文件 `ya build` 后由 Node 运行：1000 层以内正常，超过时给出规范 `E0702` 中文报错（「函数调用的层数太深了（超过 1000 层）」）。
- 传导面：任何用 `.ya` 递归实现的标准库都会踩到。实测 `stdlib.json` 的 `json.parse` 解析 400 层嵌套数组直接抛 `RecursionError`。

**要求**：解释器加显式调用深度上限，超出时与 JS 后端统一为四段式中文 `E07xx`（建议同为 1000 层并统一文案）；`json.parse`/`stringify` 等递归下降实现加输入深度上限并返回 `Err`；补双后端回归用例。

**✅ 已落地（2026-12-27）**：解释器新增 `_CallDepthGuard`，上限 1000 层，超出报 `E0708`「函数调用的层数太深了（超过 1000 层）」，JS 后端同步由 `E0702` 改为同码同文案；`stdlib.json` 的 `parse`/`stringify` 加 128 层深度上限，超出返回中文 `Err`；回归见 `tests/test_v11.py` 的 `CallDepthTest` 与 `JsonDepthTest`。下方复现记录保留原样。

### 1.2 Float 转文本两端不一致

| 表达式 | 解释器输出 | JS 产物输出 |
| ------ | ---------- | ----------- |
| `10000000000000000.0` | `1e+16` | `10000000000000000` |
| `0.00000015` | `1.5e-07` | `1.5e-7` |
| `1.0` | `1.0` | `1.0` |
| `0.1 + 0.2` | `0.30000000000000004` | `0.30000000000000004` |

- 根因：解释器直接走 Python `repr(float)`，JS 后端走 `Number.prototype.toString`（见 `src/ya/eval.py` 的 `_to_text` 与 `src/ya/js.py` 的 `__toText`）。
- 影响：`print`、字符串插值、`json.stringify` 生成的文本在两端不同，快照测试只覆盖了小数值所以未暴露。

**要求**：两端共用一个 Float→文本算法（固定尾数位数与指数阈值，或参考 Ryu/ECMAScript 规则在 Python 侧复刻），并用同一组边界值做双后端快照。

**✅ 已落地（2026-12-27）**：两端统一为 Python `repr` 口径的最短往返算法（`eval.py` 的 `format_float` 与 `js.py` 的 `__formatFloat`）：上表第 2 行 JS 产物现输出 `1e+16`、第 3 行输出 `1.5e-07`；另加 `-0.0`/`inf`/`-inf`/`nan`/次正规数/极值规则与 `E0709`（非有限值转 `Int`）；`"文本".to_float()` 两端同一语法。规则见 `docs/SPEC.md` §9「Float 文本规则」，回归见 `tests/test_v11.py` 的 `FloatFormatTest`（含 200 个随机双精度双后端比对与 2000 个对拍 `repr`）。

### 1.3 `stdlib.regex` 是两套方言，且错误文案是英文原文

- 解释器透传 Python `re`，JS 后端透传 `RegExp`（带 `u` 标志）：

| 模式 | 解释器 | JS 产物 |
| ---- | ------ | ------- |
| `(?P<x>a)` 匹配 `"a"` | `Ok(true)` | `Err`（`unknown extension ?<x at position 1`） |
| `(?<x>a)` 匹配 `"a"` | `Err`（`unknown extension ?<x at position 1`） | `Ok(true)` |

- `Err` 内容是宿主引擎的英文原文（`unknown extension ...`、`Invalid regular expression: ...`），与「报错说人话」不一致。
- 附带问题：Ya 字符串里的 `{...}` 是插值，正则写法 `"\\p{L}+"` 会被当成插值 `{L}` 并报 `E0401 名字「L」还没有声明`，需要写成 `\{L\}`；量词 `{3}` 因以数字开头未触发插值。

**要求**：在文档中明确正则方言归属，或限定一个公共子集并在两端各做一层兼容与中文错误映射；补方言差异回归用例。

**✅ 已落地（2026-12-27）**：限定公共子集（`src/ya/regex_compat.py` 与 `js.py` 的 `__yaRegexPrepare` 镜像实现）：命名分组 `(?P<x>…)` 与 `(?<x>…)` 两种写法两端都接受，命名反向引用 `(?P=x)` 与 `\k<x>` 等价，`$` 两端都只匹配文本末尾；后行断言/原子分组/条件分组/注释/占有量词/`\p{…}`/`\N{…}`/`\A`/`\Z`/内联标志分组与写在中间的标志统一返回中文 `Err`；语法错误统一为「正则表达式无效：写法有误，请检查括号、方括号与转义是否配对」，不再透传英文原文。`{…}` 需写 `\{…\}` 的插值注意保留（已在 `stdlib/regex.ya` 头注释说明）。规则见 `docs/SPEC.md` §9「正则公共子集」，回归见 `tests/test_v11.py` 的 `RegexSubsetTest`（33 个用例两端逐字一致）。

### 1.4 测试策略缺口

现有双后端一致性依赖手写黄金用例与人工对齐快照（黄金用例 24 个、`tests/ya` 少量程序）。上述 1.2、1.3 均未被现有测试捕获。

**要求**：增加自动差分测试——同一批（含随机生成的）程序分别交给解释器与 Node 产物运行，比对 stdout/stderr 与退出码；对递归深度、大输入、嵌套结构加边界与模糊测试。

**✅ 已落地（2026-12-27）**：新增 `tests/test_v11.py`（10 项），提供 `run_both_same` 辅助：同一份源码分别跑解释器与 `ya build` 产物，断言退出码 / stdout / stderr 逐字一致；覆盖调用深度边界（998 成功、999/1500 与局部函数 1200 层 `E0708`）、JSON 127/128/129/2000 层与 stringify 128/129 层、Float 固定用例 + 200 个随机双精度、`format_float` 对拍 2000 个随机双精度、正则公共子集 33 例、3 轮随机 Int/Float/String 表达式程序（每轮 135 条输出）。P1 各项落地时应继续往这里加双后端差分用例。

---

## 2. P1：语言表达力缺口

| 缺口 | 现状（实测或源码依据） | 影响 | 建议 |
| ---- | ---------------------- | ---- | ---- |
| 模式匹配只有一层「扁平」匹配 ✅ 已落地 | 现状（实测或源码依据）：`match x { Some(Some(v)) => v, _ => 0 }` 报 `E0204` 且提示误导；不支持 guard、记录模式、列表模式、解构 `let`。**现已支持**：嵌套构造器/记录/列表/字面量模式、`if` 守卫、`let Point { x, y } = p` 记录解构；穷尽性按模式矩阵逐层判定，守卫分支不计覆盖；枚举构造器的 `let` 解构与列表解构给出 `E0201` 专门提示（详见 `docs/SPEC.md` §9 与 `tests/test_v12.py`） | 嵌套 `Option<Option<T>>`、`Result<Option<T>>`、JSON 树只能写多层 `match`（已解决） | 已完成：嵌套模式 + guard + `let` 解构 + 专门诊断 |
| 无下标与复合赋值语法糖 ✅ 已落地 | 现状：`xs[0]`、`x += 1` 曾报语法错误。**现已支持**：列表下标读写、字符串下标读、`+= -= *= /= %=`（变量与下标目标，语义等价 `a = a op b`），越界双端统一报 `E0705`/`E0707` | 最高频的语法噪音（已解决） | 已完成：`xs[i]` 与复合赋值 |
| 无元组、无 `Char`/字节类型，`for` 只能遍历区间与 `List` ✅ 迭代协议已落地 | 现状：`for ch in "abc"`、`for kv in map` 曾报错。**现已支持**：`for` 遍历 `String`（逐个字符 `String`）、`HashMap`（按键的插入顺序）、`HashSet`（按元素的插入顺序），与 `List`、区间并列；其余类型仍报 `E0301`。元组与 `Char` 仍未做 | 字符串只能 `s.at(i)` 索引循环（已解决）；遍历集合需先复制键列表（已解决） | 迭代协议已完成；元组与 `Char` 留待后续评估 |
| 数值体系单薄 ✅ 位运算 / `**` / 科学计数法已落地 | 现状：仅 `Int`（64 位，溢出报 `E0702`）与 `Float`（双精度）；曾无位运算 `& | ^ << >>`、无 `**`、无科学计数法字面量（`1e16` 报 `E0103 数字 1 后面不能直接跟字母`）。**现已支持**：位运算与移位（仅 `Int`，移位位数 0～63 否则 `E0712`，结果仍做 64 位检查）、`**`（右结合、紧于一元负号；`Int` 负指数 `E0710`、`Float` 负数非整数次幂 `E0711`、0 的负数次幂 `E0701`）、科学计数法字面量（`1e16`、`1.5e-3`、`2E+10`，写不完整仍报 `E0103`）与复合赋值 `**= &= |= ^= <<= >>=`。无符号/定宽整数、十进制小数类型与 `Float` 格式化宽度/精度控制仍未做 | 哈希、位图、协议解析已可直接写位运算（已解决）；金额计算仍需精度方案 | 位运算/`**`/科学计数法已完成；`Decimal` 与定宽整数单独评估 |
| 类型推断偏弱 ✅ 推断与泛型实参已落地 | 现状：`let f = fn(x) { x * 2 }` 曾报 `E0309` 并级联 `E0302`；不支持显式泛型实参。**现已支持**：lambda 参数按期望函数类型推断（直接传参、`sort_by`/`list.map`、带类型标注的变量等），缺标注时一次列全缺类型参数并只报一条 `E0309`；显式泛型实参 `id<Int>(3)`、`id<List<Int>>([1, 2])`、`list.map<Int, Int>(...)`，非泛型函数写 `<...>` 报 `E0302`、数量不符 `E0309`、未知类型 `E0304`。`None`/`Ok`/`[]` 仍需要上下文类型（设计取舍） | 闭包与泛型一组合就退回全量标注（已解决） | 已完成：lambda 推断与显式泛型实参 |
| trait/泛型只有静态分发 ✅ 内建类型 impl 已落地 | 无 trait 对象、无关联类型；`impl Int { ... }` 曾报 `E0304 未知的类型名「Int」`。**现已支持**：为内建类型写固有 `impl` 与 `impl Trait for`（`Int`/`Float`/`Bool`/`String` 与 `List<T>`/`Option<T>`/`Result<T,E>`/`HashMap<K,V>`/`HashSet<T>`，泛型只接受全泛型形式），内建方法不可覆盖（`E0402`），`where T: Show` 对内建类型按 impl 判定并在运行时按类型名分派；trait 对象与关联类型仍未做 | 内置类型加不了方法、泛型约束覆盖不了标量（已解决） | 已完成：内建类型 `impl`；trait 对象另行评估 |
| 可变性模型是「浅不可变」 | `let xs` 仍可 `push`/`set`/`remove_at`；参数默认不可变但传入的 `List` 可被被调方原地修改；闭包按引用捕获 `var`（实测计数器连续返回 `1 2 3`，两个闭包共享同一 `var`） | 看起来安全、实际共享可变状态，容易写出隐蔽的别名 bug | 至少在 SPEC 与教程显著位置声明；评估只读视图、捕获列表或值捕获选项 |
| 模块能力最小 | 仅 `pub fn` / `pub type`；无 `use ... as`、无选择性导入、无重导出；模块名取路径最后一段，重名报 `E0605` | 中型项目命名与封装手段不足 | `use ... as`、`use a.b.{x, y}`、字段/方法级可见性 |
| 无模块级常量 | 顶层只能写 `fn`/`type`/`use`（SPEC Q10），常量只能包成函数 | 配置表、版本号、常量数据都得写函数调用 | 允许 `pub const NAME: T = ...` |
| 错误处理缺转换与上下文 | `?` 只能传播同一种错误类型 `E`，无错误类型转换（`From`）与自动上下文；`?` 不能用于 `main`；`map_err` 需手写 | 跨模块组合错误类型繁琐 | 允许 `main() -> Result<_, _>` 或提供 `run_main`；评估错误转换 trait |

---

## 3. P1～P2：标准库与运行时缺失

- **✅ 高阶集合算法已补齐（2026-12-27）**：`stdlib/list.ya` 新增泛型 `map`/`filter`/`reduce`/`for_each`/`any`/`all`/`find`/`find_index`/`count`/`reverse`/`sort_by`，内建列表方法新增 `xs.sort()`（`Int`/`Float`/`String` 升序）与 `xs.sort_by(cmp)`（稳定排序，返回新列表不改原列表）；lambda 参数由期望类型推断，双后端顺序与文案一致。`stdlib/list.ya` 原有的 `sum_int`/`max_int`/`contains_string` 等具体类型函数保留。
- **集合种类少**：`HashMap` 键与 `HashSet` 元素只限 `Int`/`Float`/`Bool`/`String`（记录/枚举做键报 `E0302`）；无有序映射、双端队列、堆；`for` 迭代协议已支持 `String`/`HashMap`/`HashSet`（见 §2），独立的迭代器对象仍无。
- **✅ 字符串拼接已优化（2026-12-27，P2-2）**：新增内建 `join_text(parts, sep)`，`stdlib.text.join` 与 `stdlib.list.join_strings` 改为委托给它（先收集、一次性拼接，整体 O(n)），「构建器」用 `var parts: List<String> = []` + `push` + 一次 `join` 表达；仍无格式化宽度/精度控制，无多行字符串与 raw 字符串。
- **✅ `stdlib.test` 已补常用断言（2026-12-27）**：在原有 `assert_true/assert_false/assert_eq_int/assert_eq_string/assert_eq_bool` 之外新增 `assert_eq_float`、`assert_within(actual, expected, eps, what)`、`assert_almost_eq`（默认误差 1e-6，NaN 一律不通过）、泛型 `assert_some<T>`、`assert_ok<T, E>`、`assert_all<T>`；仍无「任意类型相等」的通用断言（语言暂无通用相等约束）与列表/记录/枚举的专用渲染比较，`ya test` 仍无过滤、无 setup/teardown。
- **`stdlib.time` 只有 `now`/`now_ms`/`elapsed_ms`**：无日期分解、格式化、时区、`sleep`、单调时钟。
- **✅ `stdlib.io` 已补 stderr/追加/环境变量/退出码（2026-12-27，P2-2）**：新增内建 `print_err`、`append_file`、`env_get`、`exit(code)` 与包装 `print_err_line`/`append_text`/`env`/`exit_program`，路径操作由新增的 `stdlib.path`（`join`/`dirname`/`basename`/`extname`/`is_absolute`，纯文本处理、两端一致）提供；仍无按行流式读、目录遍历与文件系统元信息。
- **无网络、进程、命令行选项解析**（`stdlib.args` 仅 `all`/`len`/`get`/`has_flag`/`value`）。
- **`stdlib.json` 是 `.ya` 手写递归下降**：跑在解释器上性能受限，且受 1.1 的递归上限影响。

---

## 4. P2：性能与后端

- 解释器是纯 Python 树遍历。实测同一段「`for i in 1..=1_000_000` 累加」：解释器约 **5.1 s**，`ya build` 后的 Node 产物约 **0.15 s**（约 35 倍差距，含启动与编译时间）。
- JS 后端：无 source map、无死代码消除/内联；`Int` 用 `BigInt` 且每步检查 64 位溢出（正确性换性能，合理但昂贵）；泛型运行时携带类型信息，无单态化（见 FUTURE.md）。
- 产物形态只有单文件 `.mjs` 与内联 `.html` 两种，面向 Node 与浏览器命令行式页面；无 WASM/原生后端。

---

## 5. P2：工具链与工程化

- **依赖管理**：✅ 版本范围与 lockfile 已落地（2026-12-28）——`[dependencies]` 支持 `^`/`~`/比较符/通配/组合的语义化版本范围，`ya fetch` 生成 `ya.lock`（版本 + 来源 + 索引地址 + 包内容指纹）实现可复现安装，`ya fetch` 另有 `--locked`（只按锁文件安装、不改写）与 `--update`（忽略锁定版本重新解析）；**仍缺少** `ya add/remove/update` 子命令、传递依赖与依赖树冲突处理、私有芽圃鉴权；发布只有 `ya pack`；芽圃为静态 `index.json`，无搜索/上传服务（FUTURE 已记）。
- **LSP**：已支持诊断、hover、definition、completion、signatureHelp、codeAction，以及 2026-12-27 补齐的 references、prepareRename + rename、documentSymbol、formatting（复用 `ya fmt`，编辑器可「保存即格式化」）；**仍缺少** semanticTokens、foldingRange、inlayHints。记录字段、模块别名、内建函数与 `self` 参数不参与改名（`prepareRename` 返回 null）。
- **无调试器**（断点/单步/变量查看/DAP）与覆盖率工具。
- **REPL**：✅ 历史记录与 Tab 补全已落地（2026-12-28）——提交历史落盘 `~/.ya/repl_history`（`YA_REPL_HISTORY` / `--no-history` / `--history-file` 可控）、`:history` 查看、Tab 补全覆盖冒号命令/关键字/内建函数/会话绑定/成员方法（回归见 `tests/test_v19.py` 26 项）；**仍缺少**语法高亮、多行编辑与括号自动配对（FUTURE 已记）。
- **CI 接口**：✅ `ya check --json` 已落地（2026-12-27）——把诊断以单个 JSON 对象打到标准输出（`version`/`ok`/`file`/`error_count`/`diagnostics`，每条诊断含 `code`/`severity`/`message`/`hint`/`path`/`line`/`column`/`length`/`related`），标准错误保持为空、退出码与文本模式一致，命令行级错误 `E0001`/`E0003` 也走同一结构；回归见 `tests/test_v14.py`（5 项）。仍无 `ya test --json`、无 SARIF 输出、无基线对比。
- **发版口径**：✅ 已解决（2026-12-28）——`v0.9.0` 把此前主干的 20 余项新特性（字面量 `match`、`?`、闭包、trait/泛型、HashMap/HashSet、json/regex/time/args 等）与 P0/P1/P2 全部条目纳入正式版本，版本号三处同步、CHANGELOG 未发布段转正式、打 `v0.9.0` 标签并推送；`pip install` 得到的版本与文档描述一致。
- **覆盖度**：全量 226 项 unittest（含 `tests/test_v11.py` 10 项 P0 差分、`tests/test_v12.py` 18 项 P1 差分、`tests/test_v13.py` 13 项 P2-1 差分、`tests/test_v14.py` 5 项 `ya check --json` 回归、`tests/test_v15.py` 12 项 P2-2 差分、`tests/test_v16.py` 21 项 P2-4 LSP 回归、`tests/test_v17.py` 14 项 P2-5 版本范围与 lockfile 回归、`tests/test_v18.py` 21 项 P2-6 内建类型 impl 回归与 `tests/test_v19.py` 26 项 P2-7 REPL 历史与补全回归）+ 黄金快照，较评审时（86 项）有所增厚，但相对约一万多行的编译器与双后端仍偏薄；非编辑安装 wheel 用例依赖本机有 `setuptools`（缺该构建依赖的环境会报 `BackendUnavailable`）。

---

## 6. 不建议改动的设计取舍

以下条目彼此自洽，是这门语言的辨识度所在，评审不建议推翻：

- 没有 `null`/`nil`，缺失值一律 `Option<T>`；
- 禁止隐式数值转换（`Int` 与 `Float` 必须显式 `.to_float()`/`.to_int()`）；
- 条件必须是 `Bool`；
- 用 `Result` + `?` 取代异常；
- 无运算符重载、无类继承、无宏；
- `Int` 溢出报 `E0702` 而非回绕；
- 全中文四段式报错与错误码一经快照即冻结。

---

## 7. 优先级排期建议

| 优先级 | 内容 | 验收口径 |
| ------ | ---- | -------- |
| **P0** | ✅ **已全部落地（2026-12-27）**：1. 调用深度上限 1000 层 + 统一中文 `E0708`；2. `stdlib.json` `parse`/`stringify` 128 层深度上限返回中文 `Err`；3. Float→文本与文本→Float 两端统一 + `E0709`；4. regex 公共子集与中文错误统一；5. `tests/test_v11.py` 双后端自动差分测试（10 项） | 已验收：复现用例不再出现 Python/JS 原生堆栈或英文错误；边界与随机程序两端退出码/stdout/stderr 逐字一致 |
| **P1** | ✅ **已全部落地（2026-12-27）**：1. `stdlib/list.ya` 泛型高阶函数 `map/filter/reduce/for_each/any/all/find/find_index/count/reverse/sort_by` + 内建 `xs.sort()`/`xs.sort_by(cmp)`（稳定）；2. 迭代协议：`for` 支持 `String`/`HashMap`/`HashSet`（有序，双端一致）；3. lambda 参数按期望类型推断，缺标注一次列全并只报一条 `E0309`（不再级联 `E0302`）；4. 下标 `xs[i]`/`s[i]` 与复合赋值 `+= -= *= /= %=`（含越界双端一致）；5. 嵌套模式（构造器/记录/列表/字面量）+ `if` 守卫 + `let` 记录解构，穷尽性按模式矩阵逐层检查，守卫不计覆盖；6. 显式泛型实参 `id<Int>(3)`、`list.map<Int, Int>(...)` 及误用诊断（`E0302`/`E0309`/`E0304`）；7. `stdlib.test` 补 `assert_eq_float/assert_within/assert_almost_eq/assert_some/assert_ok/assert_all` | 已验收：`examples/13_word_freq.ya`（380 行词频统计 + 排序输出，含 HashMap/HashSet/字符串遍历、高阶函数与排序、嵌套模式与守卫、记录解构、显式泛型实参、stdlib.test 自检）解释器与 Node 产物退出码/stdout/stderr 逐字一致；`tests/test_v12.py` 18 项双后端差分回归通过 |
| **P2** | ✅ **位运算、`**`、科学计数法字面量已落地（2026-12-27）**（含 `**= &= |= ^= <<= >>=` 与 `E0710`/`E0711`/`E0712`，回归见 `tests/test_v13.py` 13 项）；✅ **`ya check --json` 已落地（2026-12-27）**（机器可读诊断，回归见 `tests/test_v14.py` 5 项）；✅ **文本拼接与 IO 扩展已落地（2026-12-27）**（内建 `join_text` 一次性拼接 + `print_err`/`append_file`/`env_get`/`exit` + 新增 `stdlib.path`，回归见 `tests/test_v15.py` 12 项）；✅ **LSP 重构能力已落地（2026-12-27）**（references / prepareRename + rename / documentSymbol / formatting，并补齐对 P1/P2 新语法的语义支持，回归见 `tests/test_v16.py` 21 项）；✅ **依赖版本范围 + lockfile 已落地（2026-12-28）**（语义化版本范围解析 + `ya.lock` 可复现安装 + `ya fetch --locked/--update/--offline`，回归见 `tests/test_v17.py` 14 项）；✅ **内建类型 `impl` 已落地（2026-12-28）**（标量与泛型内建类型的固有 `impl` 与 `impl Trait for`，内建方法不可覆盖、编译单元内共享，回归见 `tests/test_v18.py` 21 项）；✅ **REPL 历史与补全已落地（2026-12-28）**（提交历史落盘与 `:history`、Tab 补全覆盖命令/名字/成员方法，回归见 `tests/test_v19.py` 26 项）；✅ **发版纳入主干特性已落地（2026-12-28）**（`0.9.0` 三处版本号同步、CHANGELOG 转正式段、打 `v0.9.0` 标签并推送）；**P2 已全部落地** | 编辑器内可完成「改名、找引用、保存即格式化」；依赖可声明版本范围并可复现安装、内建类型可扩展方法与接口、REPL 可翻历史与 Tab 补全、安装版本与文档一致（已验收） |
| **P3** | 调试器（DAP）、字节码或单态化、trait 对象、`Decimal`、模块 `as`/选择性导入/重导出、模块级常量 | 按真实用户反馈逐项评估 |

**下一步建议**：P2 八项（位运算与字面量、`ya check --json`、文本拼接与 IO、LSP 重构、依赖版本范围 + lockfile、内建类型 `impl`、REPL 历史与补全、发版 `0.9.0`）已全部验收，接下来进入 P3 评估与 v1.0 冻结准备（先发 `v1.0-rc.1` 观察一个月），验收仍沿用双后端差分测试（`run_both_same`）逐项加回归。

---

## 附：本次评审的复现方式

均在仓库根目录以当前主干源码运行（Windows PowerShell）：

```powershell
$env:PYTHONPATH = "src"; $env:PYTHONUTF8 = "1"
python -m ya run  <探针.ya>                     # 解释器
python -m ya build <探针.ya> -o probe.mjs
node probe.mjs                                   # JS 后端产物
```

探针覆盖：递归深度 100/200/1500 层的 `down(n)`；`10000000000000000.0`、`0.00000015` 等 Float 打印；`regex.matches("(?P<x>a)", "a")` 与 `(?<x>a)` 双向对照；`json.parse` 400 层嵌套数组；闭包计数器；`xs[0]`、`x += 1`、`1e16`、`for ch in "abc"`、`for kv in map`、`fn(x) -> Int` lambda、`id<Int>(3)`、`impl Int`、`xs.sort()`；以及 1..=1_000_000 累加循环的双后端耗时对比。