# Java 未生成 bug 代码函数清单

以 `dataset/lloc50_cross_language/java/*.json` 的正式数据集为基准，仅核对用户指定的成功结果文件；不使用 `.candidates.json`、诊断文件或 `new_vs_loc100` 子集。

“未生成”在本清单中指未出现在提供的成功结果文件中，不能据此区分未运行、运行失败或在其他批次已成功。

匹配键：`src_file` + `full_class_name`（缺失时使用 `class_name`）+ 去除空白的 `method_key`，避免同名函数和重载混淆。成功文件的所有记录均有非空 `buggy_code`。

6 个可核对项目共 126 个函数，匹配成功 35 个，未匹配 91 个；再剔除与 `dataset/loc_ge_100_out_3_loose/java` 重叠的 18 个函数，最终保留 73 个。各项目 JSON 保留剔除重叠后剩余函数的完整原始记录和顺序，可供后续运行；`missing_functions.csv` 是函数索引，`summary.csv` 记录统计和成功结果来源。原数据集与成功结果文件均未修改。

## 范围说明

- 数据集 `java/leaf.json` 对应 `test_results/java/thymeleaf/adver_100/final_results.json`（用户确认的项目别名）。
- `graphhopper`：30 个函数，未提供成功结果文件，无法判断。
- Python 和 JavaScript 没有提供成功结果文件，因此本次未核对。
- Flink 成功结果有 42 条，其中 8 条属于本数据集；Undertow 成功结果有 10 条，其中 4 条属于本数据集。数据集之外的成功记录不会从本数据集额外扣除。

## 重叠剔除

对 `dataset/loc_ge_100_out_3_loose/java` 内全部 JSON 取函数标识并集（包含 specification 文件，重复标识只计一次），使用相同匹配键剔除。仅更新本输出目录，不修改两个输入数据集。`removed_overlap.csv` 记录此次剔除的函数；`summary.csv` 的 `missing_before_overlap_count` 为剔除前数量，`removed_overlap_count` 为重叠数量，`missing_count` 为最终保留数量。

## Specification 生成

73 个最终保留函数已全部生成 specification，输出为六个项目的 `*_specification.json`。直接使用 `gen_specification.py` 的 `TestCodeGenerator`、system_prompt 及函数上下文提示词，模型为 `gpt-6-luna`；可通过 `python scripts/generate_missing_java_specs.py` 续跑。原函数 JSON 保持不变，输出仅增加 specification 相关字段。章节标题统一为现有 spec 的普通文本格式。已验证所有原字段与顺序保留、状态均为 ok、七个章节完整且顺序正确。统计见 `specification_summary.json`，校验及文件摘要见 `specification_validation.json`。结构校验不等于对所有描述进行了人工语义审核。

## 直接源码语义复核

已由当前助手直接阅读 `projects/` 下全部 73 个目标函数及必要辅助实现，未调用模型 API。修订了 14 个函数的 specification：9 个含明确错误、4 个有关键遗漏、1 个数值表述需澄清。其余 59 个未发现明确矛盾。原版备份、修改依据、逐函数覆盖记录及完整前后差异见 `analysis_artifacts/java_spec_review_20261212/`。修订仅更改 specification 字段，已重新校验其他字段、章节顺序与文件摘要。
