# v0.2「抽芽」阶段范围与实现笔记

**状态**：已完成（2026-12-27）
**验收**：examples/05_shapes、06_safe_divide、07_list_fruit、09_option_name 全部跑通；新增一个约 200 行的交互式命令行小程序（单词本）并正常使用；测试全绿。

> 历史阶段记录：本文件描述该阶段的范围与决定；后续版本的实现进展以 CHANGELOG.md、docs/SCOPE_v0.5.md 与当前文档为准。

## 1. 本阶段只做这几件事

1. `type` 声明：枚举（和类型）与记录
2. `match` 表达式 + 穷尽性检查（E05xx）
3. 列表字面量 `[...]`、`List<T>` 类型、`for x in 列表`、列表方法
4. `Option<T>` / `Result<T, E>`：`Some` / `None` / `Ok` / `Err` 构造与 match
5. 记录字段访问 `p.name`
6. 模块导入 `use a.b` 与可见性 `pub`（E06xx）
7. 半开区间 `a..b`（Q5 落地）
8. `ya check <文件>` 子命令
9. 版本号升到 0.2.0

**不做**（记入 FUTURE）：用户自定义泛型函数、Map、`?` 提前返回运算符、字符串方法扩展、ya fmt/test/repl/new/build。

## 2. 语法决定（实现前定死）

### 2.1 枚举与记录

```ya
type Shape =
    | Circle(radius: Float)
    | Rect(width: Float, height: Float)

type Color = | Red | Green | Blue        # 无字段分支

type Person = { name: String, age: Int }  # 记录
```

- 枚举分支构造用位置参数：`Circle(2.0)`；无字段分支直接用名字：`Red`。
- 记录构造用命名参数，顺序任意但必须齐全：`Person(name: "小芽", age: 3)`。
- 记录字段访问：`p.name`（点号后不是 `(` 就是字段）。
- `pub type` / `pub fn` 对外公开；无 `pub` 模块私有。

### 2.2 match（Q4 结论：允许 `_` 通配）

```ya
match shape {
    Circle(r) => 3.14159 * r * r
    Rect(w, h) => w * h
}
match find_student(id) {
    Some(name) => print("学号 {id} 是 {name}")
    None => print("学号 {id} 查无此人")
}
```

- 分支体是表达式，也可以是 `{ 块 }`（块的值即分支值）。
- `_` 通配分支最多一个，且必须放最后；绑定名是新作用域里的不可变绑定。
- match 只支持枚举类型（含内建 Option/Result）；其他类型报 E0503。
- 穷尽性：覆盖全部构造器或含 `_`，否则 E0501；重复/不可达分支 E0502；
  模式不属于该类型 E0312；各分支体类型必须一致（E0301）。
- match 是表达式，可作值；作语句时值被丢弃。

### 2.3 列表

```ya
let fruits = ["苹果", "香蕉", "梨"]
for fruit in fruits { print(fruit) }
let xs: List<Int> = []          # 空列表必须标注
fruits.len()                    # Int，按元素个数
fruits.get(0)                   # 元素；越界（含负数）运行时报 E0705
fruits.push("橘子")             # Void；追加到末尾
```

- 元素类型必须一致（E0310）；空列表无标注且无期望类型时报 E0309。
- **可变性决定**：`let` 禁止重新赋值绑定，但列表内容仍可 `push`（绑定不可变 ≠ 内容不可变）；String 仍不可变。写入 SPEC。
- 嵌套泛型允许：`List<Option<Int>>`。
- print 显示列表为 `["苹果", "香蕉"]`（文本元素带引号）。

### 2.4 Option / Result

- 内建枚举：`Option<T>` = `Some(T) | None`；`Result<T, E>` = `Ok(T) | Err(E)`。
- `Some(v)` 可独立推导为 `Option<T>`；`None`、`Ok(v)`、`Err(e)` 缺少的类型参数必须由期望类型（标注、返回类型、参数类型、match 上下文）补全，补不出报 E0309。
- print 显示：`Some(3)`、`None`、`Ok(5)`、`Err("除数不能为 0")`。

### 2.5 模块（Q9 结论）

```ya
use utils.text            # 加载 <当前文件目录>/utils/text.ya
text.helper()             # 用「模块名.名字」调用，模块名 = 路径最后一段
let p = text.Person(...)  # 跨模块类型同样限定
```

- 只有 `pub` 的 fn/type 可被外部使用（E0602）；模块里没这个名字 E0604。
- 找不到文件 E0601；循环导入 E0603；两个 use 的最后一段重名 E0605。
- 模块自己的 use 相对它自己的目录解析；模块里的 main 不会被执行。
- 跨模块类型 canonical 名带限定：`text.Person`；同模块内 `Person`。

### 2.6 半开区间

`for i in 0..n` 不含 n；`a..=b` 仍含两端。起点 ≥ 终点时零次。区间仍只能直接写在 for 里（E0307）。

### 2.7 ya check

`ya check <文件>`：只跑前端四步（含模块加载），成功输出 `检查通过：<文件名>`，退出码 0；出错与 run 相同的四段式报错，退出码 1。

## 3. 新错误码（登记顺序即编号）

| 码 | 含义 |
| -- | ---- |
| E0309 | 无法推导类型，需要显式标注 |
| E0310 | 列表元素类型不一致 |
| E0311 | 这个类型上没有这个字段 |
| E0312 | 模式不属于被匹配的枚举类型 |
| E0501 | match 没有覆盖所有情况 |
| E0502 | match 分支重复或不可达 |
| E0503 | match 目前只支持枚举、Option、Result |
| E0601 | 找不到要导入的模块 |
| E0602 | 名字在模块里没有公开 |
| E0603 | 模块循环导入 |
| E0604 | 模块里没有这个名字 |
| E0605 | 导入的模块名冲突 |
| E0705 | 列表下标越界 |

## 4. 实现笔记（v0.1 接口现状，改造时对照）

- 类型表示：v0.1 用字符串 ty。v0.2 沿用 **canonical 字符串**：`Int/Float/Bool/String/Void/Never`、`List<T>`、`Option<T>`、`Result<T,E>`（内部无空格）、用户类型 `Shape` 或 `text.Shape`。新增 `src/ya/types.py` 做解析辅助/显示/拆解。
- `nodes.py`：`Node(span, ty: ClassVar)`；表达式 IntLit/FloatLit/BoolLit/StringLit(parts)/VarRef(name,sym)/Unary/Binary/RangeExpr/Call(name,name_span,args,sym)/MethodCall(receiver,name,name_span,args)/IfExpr(cond,then_block,else_branch)；语句 Block(items)/VarDecl(name,name_span,mutable,annotation,annotation_span,value,sym)/Param(name,name_span,type_name,type_span,sym)/Assign(target,value)/ReturnStmt/WhileStmt/ForRangeStmt(var,iterable,body)/ExprStmt；FnDecl(name,name_span,params,ret,ret_span,body,param_types,sym)；Program(items)。
- v0.2 新节点：TypeDecl(name,name_span,kind,variants,fields,pub,sym)、Variant(name,name_span,fields)、UseDecl(path,path_span)、ListLit(items)、MatchExpr(scrutinee,arms)、MatchArm(pattern_name,pattern_span,bindings,body)、FieldAccess(receiver,name,name_span)、RecordLit(type_name,name_span,fields:[(name,span,expr)])、ConstructExpr(ctor,args)（Some/None/Ok/Err）；RangeExpr 加 inclusive=True；Call 加 qualifier=None；FnDecl/Program 兼容 pub 与混合 items。
- `lex.py`：Token(kind,text,line,column,length,value)；KEYWORDS 22 个已含 match/type/use/pub/Some/None/Ok/Err；_PUNCT 已含 `.. => | [ ]`，**词法基本不用改**。
- `resolve.py`：Sym(name,kind,span,ty,mutable,params,arity,decl)，kind ∈ fn/param/let/var/builtin；BUILTINS={print,input}；_Resolver.scopes 链，globals 含函数；FnDecl.sym 已挂。v0.2 加：类型表、构造器名（kind="ctor"）、模块表（kind="module"）、use 加载回调、match 绑定作用域、RecordLit/FieldAccess/ConstructExpr/ListLit 解析。
- `check.py`：_Checker.type_of(node, expected=None, need_value=True)；METHODS 表按类型名查；fail(code,msg,span,hint,related)。v0.2 加：泛型字符串比较、双向推导（None/Ok/Err/空列表用 expected）、match 穷尽性、记录字段、列表方法（len/get/push）、for-in 列表、限定名。
- `eval.py`：VOID 单例、_Return 异常、env 以 Sym 为键、_Interpreter(out,inp)、_call 深度上限 1000、_to_text。v0.2 加：EnumValue/RecordValue 运行时值（用 dataclass）、ListLit/ConstructExpr/MatchExpr/FieldAccess/RecordLit 求值、push/get/len、for-in 列表、半开区间、E0705。
- `cli.py`：_compile(path,source) 四步；run_file；_PLANNED 表。v0.2：check 子命令实现；模块 loader（基于文件目录，递归，防循环）；版本 0.2.0（__init__.py 与 pyproject.toml 同步）。
- `diagnostics.py`：ERROR_CODES 登记表、Span(line,column,length)、Related(span,label)、Diagnostic(code,message,span,hint,related)、CompileError/RuntimeFault、render 四段式（全角宽度对齐）。
- 测试：`cd ya-lang && PYTHONPATH=src python3 -m unittest discover -s tests -v`；黄金用例 tests/golden/NNN_name.ya + tests/expected/同名 .out 或 .err（逐字比对，LF 换行）；test_golden.py 自动遍历；报错快照生成后必须人工审阅文案。
- git：仓库内身份 ya-dev/ya-dev@localhost 已配置；main 分支；v0.1.0 已提交（80c5639）。**新提交用 commit，不 amend**。
- 环境：Windows + MSYS bash；python3 在 PATH；仓库根 D:\Documents\qwen-agent\mggtikci6i\default\ya-lang。

## 5. 黄金用例计划（先写用例再写实现）

正例：006_enum_match、007_list_loop、008_option_match、009_result_match、010_record_fields、011_module_use（配 golden/utils/helper.ya）、012_half_open_range。
反例：013_non_exhaustive_match(E0501)、014_list_mixed_types(E0310)、015_unknown_field(E0311)、016_missing_module(E0601)、017_private_access(E0602)、018_index_out_of_range(E0705)、019_none_without_annotation(E0309)、020_duplicate_arm(E0502)。
回归：examples/05、06、07、09 必须跑通；新增 examples/11_wordbook.ya（约 200 行交互单词本，验收用）。

## 6. 收尾清单

- [x] 全部实现 + 测试全绿（含新黄金用例与 check 冒烟）
- [x] docs/SPEC.md 回填 Q4/Q5/Q9，更新实现范围到 v0.2
- [x] docs/ERRORS.md 登记新错误码并配范例
- [x] CHANGELOG/README/FUTURE 更新；版本 0.2.0
- [x] git 提交 + tag v0.2.0
- [x] 更新项目记忆