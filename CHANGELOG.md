# 更新日志

本文件只记录「每个版本做了什么」，格式参照 Keep a Changelog 的简化版。

## 未发布

（暂无；0.9.0 之后的改动会先记在这里。）

## v0.9 —— 繁叶（2026-12-28）

把此前长期停留在主干的改进纳入正式版本：版本号三处（`src/ya/__init__.py`、`pyproject.toml`、`package.json`）同步到 `0.9.0`，`pip install .` 得到的版本与文档描述一致；`ya --version` 输出 `ya 0.9.0`，`python tools/check_docs.py` 通过。下列条目按 `docs/REVIEW.md` 的 P0 → P1 → P2 顺序排列。

- P2 REPL 历史与补全（按 `docs/REVIEW.md` 第 5、7 节推进，新增 `tests/test_v19.py` 26 项回归）：
  - **提交历史**：每次提交记一条（完整的多行输入算一条、冒号命令也算一条），空白输入与连续重复不记，最多保留 1000 条；交互模式（TTY）下落盘到 `~/.ya/repl_history`（父目录自动创建、先写临时文件再原子替换），环境变量 `YA_REPL_HISTORY` 可改路径、设为空串禁用，`ya repl --no-history` 不读写历史文件、`ya repl --history-file 路径` 指定文件；管道输入只在内存里记、不写文件，拿不到主目录时同样不落盘。历史文件每行一条 JSON 字符串（多行输入也能存一行），手写纯文本行按原样读回，损坏或读不了的文件当作空历史。
  - **冒号命令**：新增 `:history` 查看最近 20 条（带序号）；`:reset` 只清变量/函数/类型/导入，不再影响历史。
  - **Tab 补全**：按光标前的文本返回「要替换的前缀 + 候选」——行首 `:` 补冒号命令；其余位置补关键字、内建函数、会话里的变量/函数/类型、枚举分支与 `use` 导入别名；`接收者.` 之后补成员（变量按类型给内建方法表、内建类型 `impl` 登记的方法含接口实现、用户类型方法与记录字段；类型名后面补枚举分支与方法；导入别名后面补该模块的函数、类型与枚举分支；未知接收者不给候选）。交互模式接 readline（Tab 补全、↑/↓ 翻历史，提交时同步进 readline 历史），没有 readline 时安静跳过。
  - **验收与文档**：`tests/test_v19.py` 26 项（历史文件编码/解码/合并/上限/往返与损坏文件、管道与交互两种模式的历史行为、`:history`/`:reset`/多行输入、`--no-history` 与空路径、命令/名字/成员/模块/枚举/impl 方法/未知接收者的补全与 readline 回调）；全量 unittest 226 项（仅既有缺 `setuptools` 的 wheel 用例失败）、`ya fmt --check`（50 个文件）与 `tools/check_docs.py` 通过；文档同步 `docs/SPEC.md`（§9「P2 REPL 历史与补全」、未实现清单与 REPL 补充规则）、`docs/REVIEW.md`（第 0 节推进状态、第 5 节 REPL 行、第 7 节 P2 行与下一步）、`docs/PLAN.md`（命令表、目录树、§10）、`README.md`（主干说明、目录树）、`docs/GETTING_STARTED.md`（REPL 一节）与 `FUTURE.md`。

- P2 内建类型 `impl`（按 `docs/REVIEW.md` 第 5、7 节推进，新增 `tests/test_v18.py` 21 项回归）：
  - **可写 impl 的内建类型**：`Int`、`Float`、`Bool`、`String`（标量）与 `List<T>`、`Option<T>`、`Result<T,E>`、`HashMap<K,V>`、`HashSet<T>`（泛型；别名 `Map`/`Set` 归一化为 `HashMap`/`HashSet`）；固有方法 `impl Int { ... }` 与接口实现 `impl Show for Int { ... }` 都支持，`Void`/`Never` 报 `E0303`，未知类型名仍报 `E0304`。
  - **泛型只接受全泛型形式**：`impl<T> List<T>`、`impl<T, E> Result<T, E>`、`impl<K, V> HashMap<K, V>`；按具体类型实参特化（`impl List<Int>`、`impl<T> HashMap<T, T>`）与给标量声明类型参数（`impl<T> Int`）报 `E0301`。
  - **方法解析**：内建方法表优先且不可覆盖（impl 里写 `Int.to_string`、`List.push`、`Result.map_err` 等同名方法报 `E0402`），同一内建类型不允许重名方法（同一 `impl` 内、多个 `impl` 块之间、跨模块都算）；调用点先查内建方法表再查 impl 登记的方法，泛型 impl 方法按接收者类型实参代入（实参类型不符报 `E0302`）；`where T: Show` 对内建类型按 impl 登记的接口判定，约束满足时按运行时类型名分派（解释器补 `HashMap`/`HashSet` 的运行时类型名，JS 后端 `__typeName` 已覆盖）。
  - **可见性与隔离**：注册表挂在编译单元（`Session`）上，跨模块可见、不同编译单元互不泄漏；REPL 增量输入共享注册表且单条输入失败时整体回滚；语言服务器的内建类型成员补全补上 impl 登记的方法。
  - **顺带放宽**：在泛型 impl 方法体里对 `HashMap<K, V>` / `HashSet<T>` 调用方法时，键/元素类型是类型参数则不在此处判定可哈希性（构造集合的位置已经校验过）。
  - **格式化器**：`ya fmt` 把 `impl<T>` 的类型参数列表按紧贴渲染（`impl<T> List<T>`），并把泛型列表里的嵌套 `<` 视为泛型开括号，保持幂等。
  - **验收与文档**：`tests/test_v18.py` 21 项（标量与泛型固有 impl、别名、`impl Trait for` 与动态分发、跨模块可见与重名拒绝、覆盖内建方法/特化/`Void`/未知类型/参数类型等诊断、编译单元隔离、REPL 增量与回滚、格式化幂等、LSP 成员补全）双端逐字一致；全量 unittest 200 项（仅既有缺 `setuptools` 的 wheel 用例失败）、`ya fmt --check`（50 个文件）与 `tools/check_docs.py` 通过；文档同步 `docs/SPEC.md`（§9「P2 内建类型 impl」与未实现清单）、`docs/REVIEW.md`（第 0 节推进状态、第 5 节 trait/泛型行、第 7 节 P2 行与下一步）、`docs/PLAN.md`（§10）、`README.md`（主干说明、目录树）、`docs/ERRORS.md`（`E0301`/`E0303`/`E0402` 的新用法）与 `FUTURE.md`。

- P2 依赖版本范围 + lockfile（按 `docs/REVIEW.md` 第 5、7 节推进，新增 `src/ya/versions.py`、`src/ya/lock.py` 与 `tests/test_v17.py` 14 项回归）：
  - **语义化版本范围**：`[dependencies]` 的版本可写 `^1.2.3`（不改动最左侧非零位）、`~1.2.3`/`~1.2`（只允许补丁号变化）、`>=`/`>`/`<=`/`<`/`=`、通配 `1.x`/`1.2.*`/`*`，空格表示「同时满足」、`||` 表示「满足其一」；版本按语义化版本比较，带预发布标识（`1.2.0-beta.1`）的版本低于同版本正式版且默认不满足范围（范围里显式写到同一 `主.次.补丁` 的预发布版本时才参与匹配），构建元数据不参与比较；纯版本号声明保持旧的精确文本匹配（即使不是语义化版本也照旧），写法不合法报 `E0003`。
  - **解析规则**：范围依赖按「本地芽圃目录 → 来源匹配的本地缓存 → 远程索引（配置了索引且非 `--offline`）」在第一个有满足版本的来源里取**最高**满足版本；没有任何版本满足时报 `E0004` 并列出可用版本；路径依赖 `{ path = ..., version = "^1.0.0" }` 只校验本地包版本是否满足范围。
  - **锁文件 `ya.lock`**：`ya fetch` 解析后写入项目根目录（TOML，`version = 1`，应与 `ya.toml` 一起提交），每个依赖记录 `version`、`source`（`path`/`nursery`/`cache`/`remote`），路径依赖另记 `path`，缓存/远程来源另记规范化索引地址 `registry` 与包内容指纹 `sha256`（按相对路径排序计入路径与文件内容，忽略 `.ya_origin`、`__pycache__`、`.pyc`）；版本与指纹都没变的依赖保留原记录，避免不同机器解析来源不同造成锁文件抖动；锁文件不是合法 TOML、格式版本不认识或记录缺字段时报 `E0003`。
  - **锁定语义**：`ya run`/`ya check`/`ya build`/`ya test`/`ya lsp` 在锁定版本仍满足声明时直接按锁文件安装、不重新解析；锁定版本不满足声明、锁文件缺记录或锁定的索引地址与当前配置不一致时按声明重新解析；`ya fetch` 生成/更新锁文件并校验按锁文件安装的依赖内容指纹（不一致报 `E0004`），`ya fetch --locked` 只按锁文件安装且不改写（锁文件缺失、缺记录或版本不满足时报 `E0004`，CI 可复现安装），`ya fetch --update` 忽略锁定版本重新解析到范围内最高版本并更新锁文件，`--locked` 与 `--update` 不能同时使用（`E0003`）。
  - **验收与文档**：`tests/test_v17.py` 14 项（范围取值与比较、预发布与构建元数据、非法写法、锁文件往返与格式校验、内容指纹、范围取最高版本与锁文件钉版本、`--locked`/`--update`/路径依赖范围、旧式精确版本文案兼容、远程索引 + 离线 + 指纹被篡改）；全量 unittest 179 项（仅既有缺 `setuptools` 的 wheel 用例失败）、`ya fmt --check`（50 个文件）与 `tools/check_docs.py` 通过；文档同步 `docs/SPEC.md`（§4.5 依赖规则、§9「P2 依赖版本范围与锁文件」与未实现清单）、`docs/REVIEW.md`（第 0 节推进状态、第 5 节依赖管理行与覆盖度、第 7 节 P2 行与下一步）、`docs/PLAN.md`（仓库结构、命令表、`ya.toml` 示例、生态配套、阶段表、§10）、`docs/GETTING_STARTED.md`、`README.md`（远程依赖与芽圃、主干说明、目录树）。

- P2 LSP 重构能力（按 `docs/REVIEW.md` 第 5、7 节推进，新增 `tests/test_v16.py` 21 项回归）：
  - **查找引用 `textDocument/references`**：覆盖局部变量与参数（按符号身份）、函数、类型（参数/变量/返回类型注解、`impl` 头、记录字面量与记录模式、显式类型实参）、枚举构造器（分支声明 + 调用 + 模式，嵌套模式按外层字段类型解析）与方法（接口声明、实现、按接收者类型的实例调用；接口方法连带实现类型里的同名方法）；`includeDeclaration` 为 `false` 时不返回声明点；记录字段、模块别名、内建函数与 `self` 返回空列表。
  - **重命名 `prepareRename` + `rename`**：`prepareRename` 返回名字范围与占位名，不支持的位置返回 `null`；`rename` 生成可跨 `use` 导入模块的 `WorkspaceEdit.changes`，只采信与编辑器缓冲区文本一致的模块（避免按过期快照改字）；新名字不是合法标识符、是关键字或 `self` 时返回 JSON-RPC `-32602` 中文错误。
  - **文档符号 `textDocument/documentSymbol`**：函数、枚举/记录、接口、`impl` 块、枚举分支与记录字段的层级树，每项含 `range` 与 `selectionRange`，函数与方法带签名 `detail`。
  - **整篇格式化 `textDocument/formatting`**：复用 `ya fmt` 的 `format_source`；文本变化时返回覆盖整篇的单个 `TextEdit`（保留原 CRLF），已符合规范或存在词法/语法错误时返回空数组。
  - **语义支持补齐**：关键字表补 `trait`/`impl`（26 个）；成员方法签名改为从 `check.py` 的方法表派生（`sort`/`sort_by` 等不再与类型检查器脱节）；内建签名与文档补 `panic`/`command_args`/`time_now`/`time_now_ms`/`from_code_point`/`regex_*`/`HashMap`/`HashSet`；`self` 参数签名统一渲染为 `self`；类型注解位置新增悬停与跳转定义；局部符号按会话缓存保持身份一致，跨会话的模块级符号按「声明模块 + 种类 + 名字 + 所属类型」匹配。
  - **验收与文档**：`tests/test_v16.py` 21 项（能力声明与关键字表、文档符号树、局部/跨模块引用、构造器与嵌套模式、类型注解位置、方法、prepareRename/rename 及错误分支、格式化三种情形与 CRLF、新语法引用/重命名/悬停/补全/定义）；全量 unittest 165 项（仅既有缺 `setuptools` 的 wheel 用例失败）、`ya fmt --check`（50 个文件）与 `tools/check_docs.py` 通过；文档同步 `docs/SPEC.md`（§9「P2 LSP 重构能力」与未实现清单）、`docs/REVIEW.md`（第 0 节推进状态、第 5 节 LSP 行与覆盖度、第 7 节 P2 行与下一步）、`docs/PLAN.md`（仓库结构、命令表、阶段表、§10）、`README.md`（主干说明、目录树、语言服务器能力清单）。

- P2 文本拼接与 IO 扩展（按 `docs/REVIEW.md` 第 3、7 节推进，解释器与 JS 后端双端实现，新增 `tests/test_v15.py` 12 项双后端差分回归）：
  - **文本一次性拼接**：新增内建 `join_text(parts: List<String>, sep: String) -> String`（元素按文本渲染后一次拼好，整体 O(n)）；`stdlib.text.join` 与 `stdlib.list.join_strings` 改为直接委托给它，不再在循环里 `out = out + ...`。需要「字符串构建器」时用 `var parts: List<String> = []` 循环 `parts.push(片段)`、最后 `text.join(parts, "")`；不引入新的内建类型。
  - **IO 补齐**：新增内建 `print_err(...)`（与 `print` 同格式但写标准错误）、`append_file(path, content) -> Result<Bool, String>`（追加写，文件不存在时创建，失败给 `Err(原因)`）、`env_get(name) -> Option<String>`（没有该变量为 `None`，浏览器里恒为 `None`）、`exit(code: Int) -> Never`（立即结束程序、后续语句不执行；进程退出码取低 8 位，`exit(300)` → 44、`exit(-1)` → 255，解释器与 Node 产物一致）；`stdlib.io` 新增包装 `print_err_line` / `append_text` / `env` / `exit_program`；解释器新增可选 `err` 输出流，`ya run` / `ya test` / REPL / 演练场都已接好（`ya test` 里调用 `exit` 记为该用例失败，REPL 里调用 `exit` 结束会话并带回退出码）。
  - **路径模块**：新增 `stdlib/path.ya`（纯芽语言实现、只做文本处理、不访问文件系统，两端结果一致）：`/` 与 `\` 都算分隔符、返回值统一用 `/`；提供 `join(parts)`（空片段忽略、遇到绝对路径片段重新开始、不产生重复 `/`）、`dirname`（`a/b/` → `a/b`、无分隔符 → `.`、根目录 → `/` 或 `C:/`）、`basename`、`extname`（含点；无扩展名或以点开头返回空文本）、`is_absolute`。
  - **验收与文档**：`tests/test_v15.py` 12 项（`join_text` 取值与标准库委托、1000 段构建器写法、内建作值与类型/个数诊断、`stdlib.path` 全部取值、`print_err` 只写 stderr、追加写与读回、`env_get`、退出码与低 8 位、`ya test` 中 `exit` 记失败）双端逐字一致；`tests/ya/stdlib_test.ya` 扩到七个模块并新增 `path` 与 `append_text`/`env` 断言；全量 unittest 144 项（仅既有缺 `setuptools` 的 wheel 用例失败）、`ya fmt --check`（50 个文件）通过；文档同步 `docs/SPEC.md`（§5 内建函数表、§7 模块名、§9「P2 文本拼接与 IO 扩展」与未实现清单）、`docs/REVIEW.md`（第 3 节字符串拼接与 `stdlib.io` 行、第 5 节覆盖度、第 7 节 P2 行与下一步）、`docs/PLAN.md`（标准库清单、仓库结构、阶段表、§10）、`docs/GETTING_STARTED.md`（模块表与内建函数表）、`README.md`；`src/ya/lsp.py` 补齐新内建的签名与文档。

- P2 机器可读诊断 `ya check --json`（按 `docs/REVIEW.md` 第 5、7 节推进，新增 `tests/test_v14.py` 5 项回归）：
  - **结构化输出**：`ya check [文件] --json` 把诊断以单个 JSON 对象打到标准输出（`version` / `ok` / `file` / `error_count` / `diagnostics`），每条诊断含 `code`、`severity`、`message`、`hint`、`path`、`line`、`column`、`length` 与 `related`（关联位置）；标准错误保持为空，退出码与文本模式一致（0 / 1）。
  - **命令行级错误统一**：找不到文件 `E0001`、非 UTF-8 `E0002`、没有项目入口或 `ya.toml` 配置问题 `E0003` 也以同样的诊断结构给出（`path` 为空、位置为 0）；入口解析与文件读取改为经由可替换的诊断输出通道（文本 / JSON），文本模式输出与退出码保持不变。
  - **错误码登记补齐**：`E0710`（`Int` 的 `**` 指数为负）、`E0711`（负数非整数次幂）、`E0712`（移位位数越界）补入 `diagnostics.ERROR_CODES`。
  - **验收与文档**：新增 `tests/test_v14.py`（5 项：成功与空诊断、编译错误字段与关联位置、命令行级错误、退出码与文本模式一致且 stderr 为空、项目模式取入口文件）；文档同步 `docs/SPEC.md` §9「P2 机器可读诊断」、`docs/REVIEW.md`（第 5 节 CI 接口、第 7 节 P2 行与下一步、覆盖度 132 项）、`docs/PLAN.md`（命令表）、`docs/GETTING_STARTED.md` 与 `README.md`。
- P2 数值运算与字面量补齐（按 `docs/REVIEW.md` 第 7 节推进，解释器与 JS 后端双端实现，新增 `tests/test_v13.py` 13 项双后端差分回归）：
  - **位运算与移位**：词法新增 `& | ^ << >>`（长符号优先，复合赋值 `&= |= ^= <<= >>=` 同步）；优先级为 `&` 紧于 `^` 紧于 `|`，整体低于加减乘除、高于比较；只接受 `Int`（其他类型或两边不一致报 `E0301`），结果仍做 64 位范围检查（`E0702`），移位位数必须在 0～63（否则新错误码 `E0712`），`>>` 为算术右移；JS 后端新增 `__band/__bor/__bxor/__ishl/__ishr`（BigInt）。
  - **幂运算 `**`**：右结合且比一元负号更紧（`-2 ** 2 == -4`、`2 ** 3 ** 2 == 512`）；`Int ** Int` 走快速幂并逐步做溢出检查（`E0702`），负指数报新错误码 `E0710`；`Float ** Float` 与 `Math.pow` 语义对齐（指数 0 或底数 1.0 得 1.0、底数 0 且指数为负报 `E0701`、负数非整数次幂报新错误码 `E0711`、底数 -1.0 且指数为 `±inf` 得 1.0、溢出得 `inf`/`-inf`），JS 后端新增 `__ipow/__fpow`；复合赋值 `**=` 同步支持。
  - **科学计数法字面量**：`1e16`、`1.5e-3`、`2E+10`、`1_000e2` 均为 `Float`；`e`/`E` 后必须是数字或「符号 + 数字」，写不完整（`1e`、`2e+`）或紧跟其他字母仍报 `E0103`，超出双精度范围（`1e400`）同样报 `E0103`。
  - **嵌套泛型兼容**：新增 `>>` token 后，语法分析在泛型收尾处把 `>>` 就地拆成两个 `>`（`List<List<Int>>`、`HashMap<String, List<Int>>`、`id<List<Int>>([1])`、`List<List<List<Int>>>` 均可用）；`ya fmt` 在泛型深度 ≥2 时按紧贴 `>>` 渲染、否则按位移运算符加空格，`**`/`<<`/`>>`/`&`/`^` 与新复合赋值按二元运算符留空格，格式化保持幂等。
  - **验收与文档**：`tests/test_v13.py` 13 项（位运算取值与优先级、移位越界与溢出、`Int`/`Float` 幂取值与四类运行时错误、字面量写法与误写诊断、复合赋值、嵌套泛型兼容、新运算符格式化幂等与重解析）双端逐字一致；全量 unittest 127 项通过（仅既有缺 `setuptools` 的 wheel 用例失败）、`ya fmt --check`（49 个文件）与 `tools/check_docs.py` 通过；文档同步 `docs/SPEC.md`（§2.4 字面量、§4.2 复合赋值、§5 运算符与优先级、§9「P2 数值运算与字面量补齐」）、`docs/ERRORS.md`（`E0103`/`E0301` 补充与新增 `E0710`/`E0711`/`E0712`）、`docs/REVIEW.md`（第 2 节数值体系行、第 5 节覆盖度、第 7 节 P2 行与下一步）、`docs/PLAN.md`。
- P1 语言表达力补齐（按 `docs/REVIEW.md` 第 7 节推进，解释器与 JS 后端双端实现，新增 `tests/test_v12.py` 18 项双后端差分回归与 380 行验收示例 `examples/13_word_freq.ya`）：
  - **下标与复合赋值**：词法新增 `+= -= *= /= %=`；解析/检查/求值/JS 代码生成支持列表下标读写 `xs[i]` 与字符串只读下标 `s[i]`（嵌套 `matrix[i][j]`；越界分别报 `E0705`/`E0707`，赋字符串下标报 `E0301`，非左值目标报 `E0201`，`let` 变量报 `E0403`）；`a op= b` 等价 `a = a op b`；格式化器适配复合赋值与下标紧贴规则。
  - **`for` 迭代协议**：`for` 新增遍历 `String`（逐个字符 `String`）、`HashMap`（按键的插入顺序）、`HashSet`（按首次插入顺序；解释器新增有序 `YaSet` 替代 Python `set`，与 JS 后端顺序一致），其他类型报 `E0301`。
  - **高阶集合算法与排序**：`stdlib/list.ya` 追加泛型 `map/filter/reduce/for_each/any/all/find/find_index/count/reverse/sort_by`；内建列表方法新增 `xs.sort()`（`Int`/`Float`/`String` 升序，字符串按码点，返回新列表）与 `xs.sort_by(cmp)`（`fn(T, T) -> Int`，稳定排序，返回新列表，不改原列表）；lambda 参数由期望函数类型推断。
  - **lambda 诊断**：缺类型参数一次性列出全部名字并只报一条 `E0309`（hint 给出标注/lambda 位置示例），不再级联 `E0302`；泛型调用中形参含未定类型变量（如 `assert_some(Some(42), ...)`）时，`Some`/`Ok`/`Err` 先按实参推断再统一绑定。
  - **嵌套模式 + guard + `let` 解构**：`match` 支持任意层嵌套构造器/记录/列表/字面量模式、分支守卫 `模式 if 条件 => 体`（条件必须 Bool，守卫分支不计覆盖、绑定不泄漏）与顶层记录解构 `let Point { x, y } = p`（必须不可失败，否则 `E0312`；`let Some(v) = ...` 与 `let [a] = ...` 给出改用 `match` 的 `E0201` 专门提示）；穷尽性改为模式矩阵逐层展开（区分缺构造器与嵌套未覆盖），记录/列表可匹配；格式化器与 JS 代码生成（模式 IIFE、解构 `const t = ...`）同步。
  - **显式泛型实参**：支持 `id<Int>(3)`、`id<List<Int>>([1, 2])`、`empty_list<Int>()` 与 `list.map<Int, Int>(...)`，只在 `<` 能解析为类型列表且 `>` 紧跟 `(` 时生效，否则仍按比较运算解析；数量不符报 `E0309`，非泛型函数/方法/构造器/函数值报 `E0302`，未知类型报 `E0304`；fmt 增加显式泛型实参与泛型名单 `HashMap`/`HashSet` 的紧贴渲染。
  - **`stdlib.test` 断言补充**：新增 `assert_eq_float`、`assert_within`、`assert_almost_eq`（默认误差 1e-6，NaN 不通过）、泛型 `assert_some<T>`、`assert_ok<T, E>`、`assert_all<T>`，失败统一 `abort` 报 `E0706` 且双后端文案一致。
  - **验收与文档**：新增 `examples/13_word_freq.ya`（380 行词频统计 + 排行榜：字符串/HashMap/HashSet 遍历、高阶函数与稳定排序、嵌套模式与守卫、记录解构、显式泛型实参、`stdlib.test` 自检，Py/Node 输出逐字一致）与 `tests/test_v12.py`（18 项：下标/复合赋值与越界、迭代协议、高阶函数与排序、lambda 诊断、模式/守卫/解构及 18 组错误诊断、显式泛型实参、`stdlib.test` 成败文案、验收示例、格式化幂等与重解析）；文档同步 `docs/SPEC.md` §9「P1 语言表达力补齐」、`docs/ERRORS.md`、`docs/REVIEW.md`（P1 标 ✅ 已落地并更新下一步）、`README.md`、`docs/PLAN.md`；旧测试 `test_v02.py`/`test_v09.py` 中「列表不可 match」的旧断言改为匹配函数值（列表/记录现已可 match）。
- P0 正确性与双后端一致性（按 `docs/REVIEW.md` 第 1 节推进，新增 `tests/test_v11.py` 10 项双后端自动差分回归）：
  - **调用深度上限统一**：解释器新增显式调用深度守卫（`_CallDepthGuard`，临时抬高 Python 栈上限并在退出时恢复），`run_program`/`evaluate`/函数调用/闭包调用都计入深度，上限 1000 层；超出时与 JS 后端统一报新错误码 `E0708`「函数调用的层数太深了（超过 1000 层）」四段式中文错误（不再漏出 Python `RecursionError` 堆栈；JS 后端由旧 `E0702` 改为 `E0708` 同文案）。`down(998)` 正常，`down(999)`、`down(1500)` 及局部函数递归 1200 层两端逐字一致。
  - **Float 转文本两端统一**：新增 `format_float`（等价 Python `repr` 的最短往返规则：指数在 [-4, 16) 内用定点并补 `.0`，否则科学计数法且指数至少两位；`inf`/`-inf`/`nan`；`-0.0` 保留符号），JS 后端新增镜像 `__formatFloat` 并在 `__toText`/字符串插值/列表文本/`json.stringify` 统一使用；`"文本".to_float()` 与 `try_to_float()` 改走 `parse_float_text`（与 JS 同一正则：允许首尾空白、符号、小数点、指数，不接受下划线/`inf`/`nan` 文本）；`Float.to_int()` 遇无穷大/NaN 报新错误码 `E0709`（解释器与 JS 后端一致）。
  - **正则公共子集与中文错误**：新增 `src/ya/regex_compat.py` 定义公共子集、统一中文错误常量与面向 Python `re` 的翻译（`(?<name>…)`→`(?P<name>…)`、`\k<name>`→`(?P=name)`、`$`→`\Z`、前置 `(?i)(?m)(?s)` 标志、拒绝后行断言/原子分组/条件分组/注释/占有量词/`\p{…}`/`\N{…}`/`\A`/`\Z`/内联标志分组与写在中间的标志）；JS 后端用镜像的 `__yaRegexPrepare` 做同样校验与翻译；两端引擎语法错误统一为 `正则表达式无效：写法有误，请检查括号、方括号与转义是否配对`，不再透传英文原文。
  - **JSON 嵌套深度上限**：`stdlib/json.ya` 的 `parse` 跟踪深度、`render`/`stringify` 限制输出深度，上限 128 层（数组/对象各计一层）；超出时两端都返回 `Err("JSON 嵌套层数太深（最多支持 128 层）")`，400 层输入不再崩溃。
  - **双后端自动差分测试**：`tests/test_v11.py` 用同一份源码分别跑解释器与 `ya build` 产物并逐字比对退出码/stdout/stderr，覆盖调用深度、JSON 深度（parse 与 stringify）、Float 固定用例与 200 个随机双精度、正则公共子集 33 个用例、3 轮随机 Int/Float/String 表达式程序（每轮 135 条输出）；`format_float` 另用 2000 个随机双精度对拍 Python `repr`。
  - 文档同步：`docs/ERRORS.md` 增补 `E0708`/`E0709`；`docs/SPEC.md` §3.1 与 §9 补 Float 文本规则、正则公共子集、JSON 深度上限、调用深度上限；`docs/REVIEW.md` 第 1 节与排期表标注 P0 已落地；`stdlib/regex.ya` 头注释补充方言说明；README 主干说明与目录树补 `tests/test_v11.py`。
- 语言表达力补齐（解释器、JS 后端、类型检查与 LSP 同步，新增 `tests/test_v10.py` 双后端回归）：
  - **接口与用户自定义泛型**：`trait` 接口声明（方法签名）、`impl Trait for Type` 接口实现与固有 `impl Type` 方法；泛型类型参数 `type Box<T> = { value: T }`、泛型 `impl<T> Box<T>`、泛型函数 `fn wrap<T>(v: T) -> Box<T>` 与 `where T: Show` 约束；调用处自动推断泛型实参；类型未实现接口、缺少 `where` 约束或实参无法推断时给出中文诊断（E0301 / E0309 等）。
  - **函数一等公民与闭包**：函数类型 `fn(Int) -> Int` 可作参数、返回值与变量标注；具名函数可作值（`let f = add`、`let g = make_adder(10)`）；支持 lambda 表达式 `fn(x: Int) -> Int { x * 2 }`、嵌套局部函数与闭包捕获外层变量；带字段枚举构造器也可当函数值（`let mk = Circle`）；非函数值调用（如 `x(2)`）编译期报错。
  - **内建通用集合**：`HashMap<K,V>`（`HashMap()`、`len/is_empty/get/contains_key/insert/remove/keys/values/clear`，`insert/remove` 返回旧值的 `Option<V>`）与 `HashSet<T>`（`len/is_empty/contains/insert/remove/clear`，`insert/remove` 返回 `Bool`）；键/元素类型限 `Int`/`Float`/`Bool`/`String`，不可哈希类型编译期报 E0302；解释器与 JS 生成代码行为一致。
  - **Option / Result 常用方法**：`Option` 增加 `is_some/is_none/unwrap_or/ok_or`，`Result` 增加 `is_ok/is_err/unwrap_or/ok/err/map_err`（`unwrap_or` 的默认值表达式与 `map_err` 转换函数遵循惰性/仅转换 Err 语义，双后端一致）；列表新增 `.try_get(i) -> Option<T>`，字符串新增 `.try_to_int() -> Option<Int>`、`.try_to_float() -> Option<Float>`、`.try_at(i) -> Option<String>`，并新增内建 `from_code_point(n) -> Option<String>`。
- 标准库与错误处理补齐：新增 `stdlib/json.ya`（`Json` 类型体系 `JsonNull/JsonBool/JsonInt/JsonFloat/JsonString/JsonArray/JsonObject`、`parse/stringify` 返回 `Result<_, String>`，以及 `null/bool/int/float/string/array/entry/object/get/at/as_*/is_null`）、`stdlib/regex.ya`（`matches/find_all/replace/split`，非法正则返回 `Err(原因)` 不中止程序）、`stdlib/time.ya`（`now/now_ms/elapsed_ms`）、`stdlib/args.ya`（`all/len/get/has_flag/value`）；`ya run 文件.ya -- 参数...` 在解释器与 Node 产物中透传参数供 `args`/`command_args()` 读取；`evaluate(..., args=[...])` 支持参数。
- 解释器作用域修复：递归函数的局部变量声明改为固定绑定到当前最内层帧（`_Env.declare`），修复递归调用时内层同 Sym 局部变量覆盖外层变量导致 `json.parse` 嵌套对象字段列表成环、打印无限递归的问题；新增 `tests/test_v10.py` 覆盖上述三层能力与嵌套 JSON/正则/时间/参数，旧 `tests/test_v06.py` 的 `stdlibFiles` 断言同步为 10；全量 unittest 86 项通过、`ya fmt --check` 通过。
- 安装与文档：标准库作为 `ya.stdlib` 包数据打进普通 wheel，非编辑安装后跨目录 `use stdlib.*` 可用（含 wheel 隔离安装测试）；README 首屏改为演练场/正式安装优先；教程统一使用 `ya` 命令并同步版本口径；规范、错误码手册、开发方案版本口径同步，新增 `tools/check_docs.py` 与 CI 检查。
- 报错与 LSP 快速修复：类型运算错误标出左右操作数并按 String/数字或 Int/Float 给出对应转换提示；支持语句级错误恢复，一次报告同文件多处独立名称/类型错误并避免坏语句级联崩溃；报错展示前后一行上下文，JS 运行时渲染同步对齐；名称解析失败与类型检查错误合并去重后一次抛出；LSP 增加 `textDocument/codeAction`（不可变赋值 `let` 改 `var`、缺失 `}` 补齐）并去掉同文档重复的清空诊断闪烁。
- LSP 探索体验：`text.` 补全导入模块的公开函数与类型（利用最近成功编译快照与点号占位分析处理未保存的未完成代码）；未知接收者不再错误回退 String 方法；新增 `textDocument/signatureHelp` 参数签名提示，补全前缀按 UTF-16 偏移正确换算，签名中的泛型类型展示空格。
- 高频语言特性（解释器、JS 后端、类型检查与 LSP 同步）：`match` 支持 Int/Float/String/Bool 字面量分支（Bool 可用 true/false 穷尽，其余无 `_` 兜底报 E0501；字面量重复/类型不符分别报 E0502/E0312）；新增关键字 `break`、`continue`（最内层循环生效，支持嵌套在 if/match 表达式块中；循环外报新错误码 E0207）；`not` 优先级降到比较运算之后（`not a < b` 等价 `not (a < b)`）；新增后缀 `?` 提前返回运算符（Result 遇 Err、Option 遇 None 原样提前返回，要求外层函数返回类型匹配）。关键字总数更新为 26 个。官方单词本菜单改用字面量 `match`，小费计算器示例与入门教程改用 `text.to_float` + `?` + `match` 安全处理输入。
- 集合与记录体验：明确文档与规范的「浅不可变绑定」规则（`let` 列表内容仍可原地修改，传函数会共享修改）；`stdlib.map` 误导性的 `IntMap`（实为 String→Int）更名为 `StrIntMap`，注明不可变拷贝语义与线性查找成本；新增上下文关键字 `with` 的记录局部更新 `record with { 字段: 新值, ... }`（返回新记录，不改原记录，不占用保留字名额）；列表新增内建方法 `.set(i, v)`、`.remove_at(i)`（越界报 E0705）与 `.contains(v)`，解释器、JS 后端、类型检查与 LSP 补全同步。
- 格式化器与测试运行器：`ya fmt` 升级为按词法 token 计算行内间距（区分泛型 `<>`/比较、一元/二元 `-`、字符串边界、上下文 `with`），修复旧版 `""{`、`ch <"0"or` 等间距缺陷；支持省略路径默认当前目录，`--check` 打印 unified diff；修正测试辅助的 AST 等价比较排除源码位置 `Span`。`ya test` 支持无 `main` 文件的 `fn test_名字()` 独立用例模式：逐例新建解释器隔离执行、失败后继续、统一汇总失败用例，支持从项目子目录运行并自动定位 `ya.toml` 对应 `tests/ya`；带 `main` 的旧测试文件保持原文件级行为；`ya new` 测试模板改用 `fn test_addition()`。
- 网页定位与演练场部署：`ya build` 生成的 HTML 标题与说明明确标注为「命令行式交互页（不是按钮/表单界面）」，CLI 输出同步区分；演练场新增 Pyodide 加载配置——构建参数 `--pyodide-base`（或环境变量 `YA_PYODIDE_BASE`、Pages Variables 同名变量）指定镜像根地址，`--local-pyodide 目录` 复制官方 npm 解压包到站点 `pyodide/` 实现完全同源离线加载；运行时支持 URL 参数 `?pyodide_base=...` 临时覆盖；加载失败提示附带镜像配置方法。
- 文档总同步：README 增加「当前主干未发布改进」清单、从当前源码安装/自行构建 wheel 指引、更新目录树/LSP/路线图；入门教程明确旧的 `v0.8.0` 发布包不含当时主干的新语法并记录记录更新、字面量 match、独立测试与 token 格式化规则（发版时这些特性已随 `0.9.0` 纳入正式版本）；SPEC 补齐测试文件约定、模块查找顺序与主干新增能力清单；ERRORS 增补多错误恢复、上下文片段与 Code Action 规则；PLAN 同步实际标准库能力、递归下降分层解析、仓库结构、CLI/依赖/LSP/演练场现状；`tools/check_docs.py` 同时校验最新主干说明。

## v0.8 —— 连枝（2026-12-27）

**目标**：落地通往 v1.0 所需的「简化版芽圃」——按精确版本从静态索引拉取远程依赖、本地缓存离线复用、一键打包发布，不需要自建包仓库服务器。

新增：

- 静态芽圃支持（`src/ya/registry.py`，零第三方依赖）：采用纯静态 `index.json`（记录 `packages.<包名>.<版本>.url` 与 `sha256`）+ zip 压缩包（根目录含 `ya.toml` 与 `src/*.ya`），zip `url` 支持相对路径（相对于 `index.json` 地址拼接），可直接托管在 GitHub Pages 等静态服务器上
- 远程依赖解析与缓存（`src/ya/project.py`）：
  - 索引地址来源优先级：依赖内联 `registry` 字段 > 项目 `[registry].url` > 环境变量 `YA_REGISTRY`；未配置索引时保持完全离线（不隐式联网），保留原有本地芽圃目录行为与报错文案
  - 查找顺序：本地 `path` 路径依赖 → 本地芽圃目录（`YA_NURSERY`）→ 来源匹配的本地远程缓存（`$YA_CACHE`，默认 `~/.ya/cache/<包名>/<版本>/`，附 `.ya_origin` 来源标记按索引隔离）→ 从配置的索引下载 zip 并写入缓存
  - 安全与校验：sha256 一致性校验（若索引提供）、解压防 Zip Slip 路径穿越（拒绝 `..`、绝对路径、盘符路径）、先临时目录解压并校验包内 `ya.toml` 的包名与版本一致后再移入正式缓存；错误统一以 `E0004` 中文报错给出原因与可用版本提示
- 新命令行命令：
  - `ya fetch [--offline]`：显式解析并预拉取项目依赖到本地缓存（`--offline` 只使用本地目录与缓存，不联网）
  - `ya pack [--index 目录] [-o 输出目录]`：把当前项目打包为 `dist/pkg/<name>-<version>.zip` 并打印 SHA256；传入 `--index` 时自动把 zip 复制到目标静态芽圃目录并合并更新其中的 `index.json`
- 官方在线示例芽圃：仓库新增 `nursery/packages/`（`text_tools` 与 `num_stats` 两个文本格式源码示例包），`tools/build_site.py` 构建网站时自动打包 zip、生成 `index.json` 与说明页 `site/nursery/index.html`，随 GitHub Pages 发布到 `https://qianchengyuan.github.io/ya-lang/nursery/`
- 测试与文档：新增 `tests/test_v08.py`（本地 HTTP 服务端到端测试远程下载、关服后离线缓存命中复用、sha256 篡改、包名不符、Zip Slip 路径穿越拒绝、未配置 registry 保持离线、`ya pack --index` 与官方芽圃产物使用）；`README`、`SPEC`、`ERRORS`、`PLAN`、`FUTURE` 同步更新；版本号升至 `0.8.0`

## v0.7.1 —— 扩展调试与安装体验修补（2026-12-27）

- `extension.js` 被直接 `node extension.js` 误运行时，不再抛出 `Cannot find module 'vscode'` 堆栈，改为打印中文说明与三种正确启动方式并以退出码 0 结束
- 仓库新增并跟踪 `.vscode/launch.json`（`extensionHost` 配置「运行芽语言扩展」），在 VS Code 打开仓库按 F5 可直接启动加载扩展的调试窗口
- 新增 `.vscodeignore` 与 `.gitignore` 调整（忽略 `*.vsix` 构建产物、放行 `launch.json`）；打包保留 `src/` 与 `stdlib/`，确保未全局安装 `ya` 时回退 `python -m ya lsp` 也能找到编译器和标准库；版本号升至 `0.7.1`

## v0.7 —— 分枝（2026-12-27）

**目标**：让编辑器真正懂芽语言——写代码时就能看到中文错误提示、类型签名与补全，为 v1.0「语言服务器」验收项提前落地核心能力。

新增：

- 语言服务器 `src/ya/lsp.py` 与 `ya lsp` 子命令：纯 Python 标准库实现 JSON-RPC 2.0 over stdio（LSP `Content-Length` 帧协议），不引入任何第三方依赖
  - 实时诊断（`didOpen`/`didChange`/`didSave` 全量同步编译并发布 `textDocument/publishDiagnostics`）：诊断带错误码、四段式中文说明与「提示」修改建议，`range` 按 LSP UTF-16 坐标精确换算；修复后自动清除旧波浪线
  - 悬停提示（`textDocument/hover`）：显示变量/参数类型与可变性、函数完整签名（参数名与返回类型）、枚举构造器与类型定义；支持中文标识符
  - 跳转到定义（`textDocument/definition`）：支持本模块与跨模块（`use` 导入的兄弟文件）的函数、变量与类型声明跳转
  - 自动补全（`textDocument/completion`）：22 个关键字、6 个内建函数、当前文件声明的名字与类型、导入模块名，以及输入 `.` 后按接收者类型给出字符串/列表/数值/布尔成员方法
- `modules.Session` 新增可选 `source_overrides` 参数：允许用内存中未保存的文本替代磁盘文件参与编译（保持原路径与模块相对导入解析不变），**绝不覆盖用户磁盘文件**
- VS Code 扩展升级：`package.json` 增加入口 `extension.js` 与 `onLanguage:ya` 激活事件；`extension.js` 为零 npm 依赖的手写 LSP stdio 客户端，自动优先调 `ya lsp`、未安装全局 `ya` 时回退 `python -m ya lsp` 并注入扩展目录的 `src/` 到 `PYTHONPATH`，同时支持 `ya.serverCommand` 自定义设置
- 测试与文档：新增 `tests/test_v07.py`（端到端启动 `ya lsp` 子进程，覆盖握手、实时报错与修复清零、不覆盖磁盘文件、函数/中文变量悬停、本模块与跨模块跳转、关键字与成员补全、正常退出码 0）；README、PLAN 同步更新；版本号升至 `0.7.0`

## v0.6.3 —— 演练场终端布局重构（2026-12-27）

- 在线演练场改为对称「左代码、右终端」双栏布局：移除原先放在左下角的独立「预填输入」文本框与长篇说明，改为紧贴右侧终端输出区下方的「输入队列」输入栏（输入回车或粘贴多行即拆分为队列项，可逐条删除或一键清空）
- 输入队列优先被 `input()` 顺序消费，队列耗尽后继续弹出浏览器输入框现场补充，队列消费的输入值也会回显在上方终端中（与弹窗输入一致，完整呈现「提示 → 输入 → 结果」过程）；输入提示与报错区统一收拢在右栏
- 修复四段式报错在页面中被折行破坏 `^` 对齐、`Int` 等字样单独掉行的问题：报错文本改为等宽不换行（超宽横向滚动）
- 补充终端状态徽标（加载环境 / 运行中 / 等待输入 / 已完成 / 出错），代码编辑器与右侧区域视觉对齐

## v0.6.2 —— 弹窗取消语义修补（2026-12-27）

- 修复在线演练场输入弹窗点击「取消」时 JS `null` 经 Pyodide 桥接未转为 Python `None`、被当成文本 `"null"` 报 `E0703` 的问题：改用含 NUL 字符的哨兵字符串传递取消意图，Python 侧统一触发 `E0704`「输入已经结束」，与本地求值器语义一致

## v0.6.1 —— 演练场交互输入修补（2026-12-27）

修复与改进：

- 在线演练场示例 12（小费计算器）不再预填 `100/15` 直接出结果：默认留空预填输入框，程序执行到 `input()` 时弹出浏览器输入框现场输入，弹窗自动带上最近 print 的提示文字，输入内容回显到输出记录；点击「取消」视为输入结束报 `E0704`，直接按回车输入空文本与终端行为一致
- `src/ya/playground.py` 的 `run_source` 新增可选 `ask_input(prompt)` 回调；预填输入框仍然可用：优先按行读取预填内容，耗尽后自动转为弹窗询问
- 顺带修复英文区域 Windows（cp1252）在 Git Bash/管道下运行 `ya` 输出中文崩溃的问题（`cli.main` 统一 stdout/stderr 为 UTF-8，CI 增加 `PYTHONUTF8`），以及 macOS 软链接路径断言问题

## v0.6 —— 试种（2026-12-27）

**目标**：让陌生人不用安装 Python 和编译器，打开网页就能运行并改一改芽语言程序。

新增：

- 在线演练场：`tools/build_site.py` 额外生成 `site/playground.html`，文档站顶部导航新增「在线演练场」，首页主按钮直达；部署到 GitHub Pages 后无需任何本地环境即可访问
- 浏览器内直接运行同一套 Python 编译器与求值器：通过 Pyodide（固定版本 `314.0.8`，从 jsDelivr 加载）在 WebAssembly 里执行 `src/ya/`，代码不上传任何服务器；运行结果、四段式编译报错与运行时错误文本与本地 `ya run` 一致
- 新增 `src/ya/playground.py`：`run_source` / `check_source` / `format_code` 接口接收源码字符串与预填 stdin 字符串，返回 JSON 可序列化结果，本地 CPython 与浏览器共用同一份逻辑
- 演练场交互：7 个内置示例（含「看中文报错长什么样」演示与小费计算器自动预填输入）、Tab 缩进、`Ctrl/Cmd + Enter` 运行、类型检查、格式化、预填标准输入框、无后端依赖的压缩 URL hash「复制分享链接」
- 新增 `.github/workflows/pages.yml`：push 到 `main` 时自动构建并发布 `site/` 到 GitHub Pages
- 新增 `tests/test_v06.py`：覆盖运行器与 CLI 逐字一致性、stdin 耗尽 `E0704`、部分输出与报错分离，以及内嵌文件解包到独立空目录后脱离仓库运行；版本号升至 `0.6.0`

## v0.5.1 —— 修补（2026-12-27）

修复与改进：

- Node 端 `input()` 改为 `fs.readSync` 按字节缓冲逐行读取：管道可边写边处理，交互式终端按回车即返回一行，不再因一次性读完 stdin 而阻塞到 EOF（E0704 语义不变）
- 浏览器端 `input()` 的 `prompt()` 文案自动带上最近一次输入以来 `print` 的提示文字，输入内容回显到页面 `<pre id="ya-output">`，页面提示文案同步更新
- 双端测试对齐：`tests/test_v05.py` 新增全部 24 个黄金用例在 JS 后端对 `.out`/`.err` 快照逐字比对、`tests/ya/*_test.ya` 在 Node 下运行并与求值器比对、管道流式逐行输入测试；12 个 `examples/` 示例全部纳入双端比对
- 杂项：同步 VS Code 扩展 `package.json` 版本号至 `0.5.0`，修正 `tests/golden/README.md` 与 `docs/PLAN.md` 中过时的用例清单和类型/泛型表述

## v0.5 —— 成苗（2026-12-27）

**目标**：把程序交付给别人。不装芽语言编译器，也能用浏览器打开由 `.ya` 编译来的小工具；有项目骨架、发布物与依赖雏形。

新增：

- JavaScript 后端 `src/ya/js.py`：把入口与全部依赖模块编译成独立 ES Module（`.mjs`），可直接用 Node 运行，也可内联进 HTML 在浏览器中双击打开
- 后端语义与求值器对齐：Int 用 BigInt 并做 64 位溢出检查，除零、取余、文本转数字失败、下标越界、断言失败等运行时错误沿用同一套 E07xx 错误码与四段式中文报错（测试逐字比对）；列表/枚举/记录的结构相等、文本按 Unicode 码点处理、`and`/`or` 短路、`return` 提前返回均保持一致
- `ya build [文件] [-o 输出.mjs]`：默认生成 `dist/<包名或文件名>.mjs` 与同名 `.html`（HTML 把 JS 内联为 `<script type="module">`，浏览器里 `print` 输出到页面、`input()` 使用 `prompt()`；Node 里 `input()` 读标准输入、`read_file`/`write_file` 用 `node:fs`）
- `ya new 项目名`：生成 `ya.toml`、`src/main.ya`、`tests/ya/main_test.ya`；项目名非法或目录已存在报 E0005
- 项目配置 `ya.toml`（标准库 `tomllib` 解析）：`[package]` 的 `name`/`display`/`version`/`entry`；`ya run`/`ya check`/`ya build` 省略文件时从当前目录向上查找 `ya.toml` 并编译项目入口
- 依赖管理雏形：`[dependencies]` 支持 `{ path = "../包", version = "..." }` 本地路径依赖与本地芽圃目录（环境变量 `YA_NURSERY`，默认 `~/.ya/nursery/`）精确版本依赖；`use 包名` 加载依赖 `src/包名.ya`，`use 包名.模块` 加载 `src/模块.ya`；依赖名/版本不一致或找不到报 E0004
- 新增命令行错误码 E0003「项目配置错误」、E0004「依赖解析失败」、E0005「`ya new` 目标不可用」；`ya test` 改为按当前工作目录运行测试
- 新增 `examples/12_tip_calc.ya`（可构建成浏览器小工具）、`tests/test_v05.py`（JS 后端输出与错误逐字比对、HTML 结构、`ya new`/`ya build`、项目模式与依赖）、`docs/SCOPE_v0.5.md`；CI 与文档同步，版本号升至 0.5.0

已验证：

- `PYTHONPATH=src python -m unittest discover -s tests -v` 全绿（50 项，含 v0.5 后端逐字比对与项目/依赖测试）
- `PYTHONPATH=src python -m ya fmt --check examples stdlib tests/ya` 全绿（19 个文件）；`ya test` 通过 1 / 1；全部 `examples/*.ya` 与 `stdlib/*.ya` 检查通过
- `ya new` → `ya run` / `ya check` / `ya test` / `ya build` → `node dist/<name>.mjs` 全流程通过；HTML 页面包含内联模块脚本并可独立打开
- `python tools/build_site.py` 生成 `site/`（首页 + 4 篇文档 + 样式表）

## v0.4 —— 抽枝（2026-12-27）

**目标**：用起来更顺手，文档拿得出手。在终端里逐行试语言，在浏览器里读三件套。

新增：

- `ya repl` 交互式解释器：增量名称解析、类型检查与求值，跨输入保留变量、函数、类型与 `use` 导入；函数体可读写会话顶层变量
- REPL 单条输入先整体解析、检查，全部通过才执行；编译或运行时错误打印四段式诊断并回滚本次输入，不退出会话
- REPL 支持多行输入（括号未闭合或行尾为运算符/关键字时自动续行）、表达式结果回显（文本带引号）、`:help`/`:h`、`:vars`/`:v`、`:reset`、`:quit`/`:q` 命令；管道输入不打印提示符与欢迎语
- 新增错误码 E0206「return 只能写在函数里」（REPL 顶层触发）；修复 E0601 提示在 Windows 下显示反斜杠路径的问题
- 文档网站生成器 `tools/build_site.py`：零依赖把 `docs/GETTING_STARTED.md`、`SPEC.md`、`ERRORS.md`、`PLAN.md` 生成为静态 HTML，带首页、本页目录、响应式样式与 `.md` 链接改写；默认输出到 `site/`
- 新增 `docs/SCOPE_v0.4.md`、`tests/test_v04.py`（REPL 状态持久化、多行、回滚、导入、命令与站点构建）；CI 增加文档网站构建检查；版本号升至 0.4.0

已验证：

- `PYTHONPATH=src python -m unittest discover -s tests -v` 全绿（含 v0.4 新增测试与黄金用例逐字比对）
- `ya fmt --check examples stdlib tests/ya` 全绿；`ya test` 通过 1 / 1；`examples/*.ya` 与 `stdlib/*.ya` 检查通过
- `python tools/build_site.py` 生成 `site/`（首页 + 4 篇文档 + 样式表），页面链接与表格正确

本文件只记录「每个版本做了什么」，格式参照 Keep a Changelog 的简化版。

## v0.3 —— 展叶（2026-12-27）

**目标**：用起来趁手。标准库、工具链与上手文档齐备，陌生人照教程半小时能写出并运行第一个程序。

新增：

- 文本内建方法：`at`、`slice`、`find`（返回 `Option<Int>`）、`contains`、`starts_with`、`ends_with`、`replace`、`split`、`trim`；文本下标越界与空分隔符报 E0707
- 内建函数：`read_file(path) -> Result<String,String>`、`write_file(path, text) -> Result<Bool,String>`、`random() -> Float`、`abort(text) -> Never`（断言失败报 E0706）；内建函数开始做参数类型检查
- 标准库六个模块全部实现：`stdlib/text.ya`、`math.ya`、`list.ya`、`map.ya`、`io.ya`、`test.ya`（`map` 用记录+列表实现 `IntMap`；通用 `Map<K,V>` 与高阶 `map/filter` 留待后续版本）
- 模块解析回退当前工作目录与编译器根目录，`use stdlib.text` 在任意目录可用
- `ya fmt <文件/目录...>`（`--check` 只检查不写回）：4 空格缩进、运算符与标点空格、行尾去空白、连续空行最多一行、LF 换行；不改动字符串与注释；幂等且保持语法树语义
- `ya test [目录]`：递归发现 `*_test.ya` 并逐个运行，输出中文汇总；新增 `tests/ya/stdlib_test.ya` 覆盖标准库六模块
- VS Code 语法高亮扩展清单（`package.json`、`language-configuration.json`、`syntaxes/ya.tmLanguage.json`）与多平台 CI（Windows / macOS / Ubuntu × Python 3.11 / 3.12）
- 入门教程 `docs/GETTING_STARTED.md`（7 个可运行片段全部验证）、黄金用例 021～024、`tests/test_v03.py`、文档同步与版本 0.3.0；确定开源协议为 MIT（新增 `LICENSE`）

已验证：

- `python3 -m unittest discover -s tests -v` 26 项全绿；黄金用例 24 项逐字比对通过
- `ya fmt --check examples stdlib tests/ya` 全绿；`ya test` 通过 1 / 1；`examples/01`～`07`、`09`～`11` 与全部标准库模块检查通过
## v0.2 —— 抽芽（2026-12-27）

**目标**：表达力够用。能用芽语言写出一个约 200 行的交互式命令行小程序（单词本）。

新增：

- `type` 声明：枚举（`| Circle(radius: Float)`、无字段分支）与记录（`{ name: String, age: Int }`）；枚举分支用位置参数构造，无字段分支直接用名字，记录用命名参数构造并支持 `p.name` 字段访问
- `match` 表达式：穷尽性检查 E0501、重复/不可达分支 E0502、只允许枚举/Option/Result E0503、模式类型不符 E0312；允许最多一个 `_` 通配分支且必须放最后（Q4 落地）；分支体支持表达式或 `{ 块 }`
- 列表：`[...]`、`List<T>`（可嵌套如 `List<Option<Int>>`）、`for x in 列表`、`len()`/`get()`/`push()`；列表元素类型一致 E0310，下标越界运行时 E0705；`let` 绑定不可变但列表内容可追加
- `Option<T>` / `Result<T, E>`：`Some`/`None`/`Ok`/`Err` 构造与 match；`None`、`Ok`、`Err`、空列表由期望类型补全，补不出报 E0309
- 模块：`use a.b`（相对当前文件目录）与 `pub fn`/`pub type`、跨模块类型与构造器调用；E0601～E0605 全部落地，报错可关联到被导入模块的位置；依赖按顺序编译，循环导入拦截
- 半开区间 `a..b`（Q5 落地），与闭区间 `a..=b` 并存；区间仍只能直接写在 `for` 里
- `ya check <文件>`：只跑前端四步（含模块加载），成功输出 `检查通过：<文件名>`
- 新增类型工具 `types.py` 与模块加载器 `modules.py`；canonical 类型支持按 TypeInfo 身份跨模块比较
- 黄金用例 006～020（7 正 8 反）与 `tests/expected/*` 快照、`tests/test_v02.py` 补充测试、check 与单词本冒烟测试；`examples/11_wordbook.ya`（240 行交互式单词本，覆盖增删改查、背单词、统计）
- 文档同步：SPEC 回填 Q4/Q5/Q9 并更新实现范围到 v0.2；ERRORS 登记全部新错误码并配范例；版本号升至 0.2.0

已验证：

- `examples/01`～`07`、`09`、`10`、`11` 全部跑通（`08_guess_number` 需提供输入）；`11_wordbook.ya` 完整交互流程通过
- `ya check examples/11_wordbook.ya` → `检查通过：11_wordbook.ya`
- 单元测试 19 项全部通过，黄金用例 20 项逐字比对通过
## v0.1 —— 破土（2026-12-27）

**目标**：最小可运行。词法、语法、名称解析、基础类型检查、求值器、`print`、`ya run` 全部打通。

新增：

- 词法分析 `lex.py`：22 个关键字、UTF-8 标识符（支持中文）、注释、整数/小数/布尔/文本字面量、文本插值与转义；中文全角标点给出替换提示
- 语法分析 `parse.py`：函数、参数与返回类型、`let`/`var`、赋值、`if`/`else if`/`else`、`while`、`for … in a..=b`、`return`、完整表达式优先级；对 `match`/`type`/`use`/`pub`/列表/泛型等 v0.2 语法报 E0205「尚未支持」并说明计划版本
- 语法树节点 `nodes.py`、名称解析 `resolve.py`（作用域链、遮蔽、重复声明 E0402、未声明名字 E0401 并给拼写建议、不可变赋值 E0403）
- 类型检查 `check.py`：双向检查、禁止隐式转换、条件必须是 Bool、返回类型核对（E0305/E0306/E0301）、调用参数核对（E0302）、内建方法核对（E0308）、区间用途检查（E0307）
- 求值器 `eval.py`：树遍历执行；64 位整数溢出报 E0702、除零报 E0701、文本转数字失败 E0703、输入耗尽 E0704；`and`/`or` 短路；`print` 与 `input()`
- 诊断渲染 `diagnostics.py`：四段式中文报错、按全角宽度对齐 `^^^`、关联位置提示；补登记 E0106，新增命令行错误 E0001/E0002
- 命令行 `cli.py`：`ya run <文件>` 跑通全流程，成功退出码 0、出错 1；其余子命令仍提示计划版本
- 黄金用例 `tests/golden/001~005` 与 `tests/expected/*`（正例输出、E0301、E0401、E0305、E0403 报错快照）与 `tests/test_golden.py` 自动比对
- 文档同步：`docs/SPEC.md` 回填 Q1、Q2、Q3、Q6、Q7、Q8、Q10 并新增「v0.1 实现范围」；`docs/ERRORS.md` 冻结全部 v0.1 错误码

已验证：

- `ya run examples/01_hello.ya` → `你好，世界！`
- `02_factorial`、`03_sum`、`04_even_odd`、`08_guess_number`（重定向输入）、`10_mixed_names` 正常输出
- `05_shapes`、`06_safe_divide`、`07_list_fruit`、`09_option_name` 给出「计划在 v0.2 推出」的明确提示
- 单元测试 9 项全部通过

## v0.0 —— 定方向（2026-12-27）

**目标**：想清楚再动手。仓库就位，规范与示例定稿。

新增：

- 项目骨架：`src/ya/` 七个阶段模块占位、`pyproject.toml`、`.gitignore`、`.gitattributes`、`.editorconfig`
- 命令行骨架：`ya --version`、`ya --help` 可用；`run`、`check`、`build`、`new`、`fmt`、`test`、`repl` 子命令占位并提示计划版本
- 诊断模块：`Span`、`Diagnostic` 数据结构与错误码登记表初稿
- 文档：`docs/PLAN.md`（开发方案）、`docs/SPEC.md`（语言规范草案）、`docs/ERRORS.md`（错误码手册初稿）、`FUTURE.md`（暂缓清单）
- 示例库：`examples/` 下 10 段官方风格（英文标识符）的 `.ya` 程序，作为语言的「想要的样子」
- 标准库目录与模块划分占位：`stdlib/text.ya`、`list.ya`、`map.ya`、`math.ya`、`io.ya`
- 黄金用例目录结构与编号规则：`tests/golden/` + `tests/expected/`
- 冒烟测试：`tests/test_smoke.py`，验证命令行骨架可运行

说明：

- 编译器各阶段均未实现，调用会抛出「尚未实现」。
- 许可证待定。
