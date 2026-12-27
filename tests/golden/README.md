# 黄金用例

规则：**先写用例，再写实现。** 用例没写完的功能不算开工，用例没通过的提交不算完成。

## 命名规则

- 文件名：`<三位编号>_<英文小写下划线主题>.ya`，例如 `001_factorial.ya`。
- 编号从 001 开始顺序递增，不复用、不删除（废弃就保留文件并在注释里写明）。
- 每个特性至少三个用例：能通过的正例、应当报错的反例、边界情况。

## 配套文件

与用例同名的期望输出放在 `../expected/`：

| 用例类型 | 期望文件 | 内容 |
| -------- | -------- | ---- |
| 正例（应当跑通） | `<同名>.out` | 程序的标准输出，逐字比对 |
| 反例（应当报错） | `<同名>.err` | 期望的完整报错文本（含错误码） |

## 现有用例一览（001～024）

正例与 `../expected/` 下同名 `.out` 逐字比对标准输出；反例与同名 `.err` 逐字比对完整报错文本。

| 编号 | 文件 | 类型 | 期望结果 |
| ---- | ---- | ---- | -------- |
| 001 | `001_factorial.ya` | 正例 | `.out` |
| 002 | `002_string_plus_int.ya` | 反例 | `.err`（E0301） |
| 003 | `003_undefined_name.ya` | 反例 | `.err`（E0401） |
| 004 | `004_missing_return.ya` | 反例 | `.err`（E0305） |
| 005 | `005_immutable_assign.ya` | 反例 | `.err`（E0403） |
| 006 | `006_enum_match.ya` | 正例 | `.out` |
| 007 | `007_list_loop.ya` | 正例 | `.out` |
| 008 | `008_option_match.ya` | 正例 | `.out` |
| 009 | `009_result_match.ya` | 正例 | `.out` |
| 010 | `010_record_fields.ya` | 正例 | `.out` |
| 011 | `011_module_use.ya` | 正例 | `.out` |
| 012 | `012_half_open_range.ya` | 正例 | `.out` |
| 013 | `013_non_exhaustive_match.ya` | 反例 | `.err`（E0501） |
| 014 | `014_list_mixed_types.ya` | 反例 | `.err`（E0310） |
| 015 | `015_unknown_field.ya` | 反例 | `.err`（E0311） |
| 016 | `016_missing_module.ya` | 反例 | `.err`（E0601） |
| 017 | `017_private_access.ya` | 反例 | `.err`（E0602） |
| 018 | `018_index_out_of_range.ya` | 反例 | `.err`（E0705） |
| 019 | `019_none_without_annotation.ya` | 反例 | `.err`（E0309） |
| 020 | `020_duplicate_arm.ya` | 反例 | `.err`（E0502） |
| 021 | `021_string_methods.ya` | 正例 | `.out` |
| 022 | `022_stdlib_modules.ya` | 正例 | `.out` |
| 023 | `023_string_index_out_of_range.ya` | 反例 | `.err`（E0707） |
| 024 | `024_assert_failed.ya` | 反例 | `.err`（E0706） |

> 注：跨模块用例（如 `011_module_use`）的辅助模块放在 `utils/` 子目录中，不单独编号。
