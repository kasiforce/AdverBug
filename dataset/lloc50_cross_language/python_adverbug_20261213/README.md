# Python specification 准备与语义复核

## 当前版本：源码语义复核已完成

全部 154 条已直接对照 projects/ 仓库源码复核，修正 78 条（旧 spec 53 条、新生成 spec 25 条），其余 76 条未发现需修改项。仅修改 specification 字段，函数代码及其他字段保留。12 个定点本地验证通过；本次复核没有调用模型 API，也没有启动 AdverBug。

逐函数记录、源码行号、原始备份和文本差异见 `analysis_artifacts/python_spec_review_20261213/`；当前文件 SHA-256 见 `specification_semantic_review_summary.json`。下方生成校验及 `specification_generation_summary.json` 描述的是复核前的历史状态，其中复用记录未变和哈希不再代表当前修正版。

## 生成阶段历史记录

范围为 lloc50_cross_language/python 的全部 154 个函数，不剔除旧数据集重叠函数。从 loc_ge_100_out_3_loose/python 的 97 条旧 spec 中复用 56 条，其余 98 条现已生成完成。

匹配键为源文件、完整类名（缺失时类名）和函数名，再比较包含装饰器、参数、函数体及文档字符串的 AST。旧数据的首行缩进截断只做规范化；不忽略函数体差异，不按行号或同名方法直接套用。只复制 specification 和 specification_status，保留本次数据集其他字段。旧 spec 的章节和状态已检查；本步骤不代表重新完成源码语义审查。

各项目 *_specification.json 保留全部函数，154 条记录现均有 specification，新增 98 条由 gpt-6-luna 使用 gen_specification.py 的提示词生成，长目标函数保留完整源码。复用来源和旧记录索引见 reused_specifications.csv，项目统计见 reuse_summary.json。

## 本次生成校验

新增 98 条全部成功；原有 56 条复用记录逐字段保持不变；154 条记录的原始数据字段保持不变，七个章节完整且顺序正确。统计和文件 SHA-256 见 `specification_generation_summary.json`。生成前复用记录快照见 `specification_generation_initial.json`。`reuse_summary.json` 的 needs_generation 是生成前的缺口统计，本次缺口已全部补齐。该校验属于记录与结构校验，不代表已逐条进行独立源码语义审查。
