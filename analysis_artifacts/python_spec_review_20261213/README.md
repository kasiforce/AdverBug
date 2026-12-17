# Python specification 源码语义复核

范围：`dataset/lloc50_cross_language/python_adverbug_20261213/` 的全部 154 条记录。

本次由当前会话直接阅读 `projects/` 对应仓库中的目标函数，对照 spec 的参数、返回值、分支条件、异常、状态修改以及相关装饰器和辅助函数进行复核。没有调用模型 API，也没有委派其他代理进行复核。原始生成阶段使用模型的事实仍保留在生成记录中，与本次复核分开记录。

| 项目 | 复核 | 修正 | 未发现需修改项 |
| --- | ---: | ---: | ---: |
| darts | 16 | 5 | 11 |
| dowhy | 14 | 8 | 6 |
| jc | 30 | 14 | 16 |
| plotly | 17 | 9 | 8 |
| scikit | 30 | 23 | 7 |
| sktime | 25 | 13 | 12 |
| sqlglot | 11 | 4 | 7 |
| textual | 11 | 2 | 9 |
| 合计 | 154 | 78 | 76 |

修正数按函数记录去重计算，包含确定的语义错误、影响测试预期的边界遗漏，以及旧版本中参数说明残缺的补全。78 条中，53 条来源于复用的旧 spec，25 条来源于此次新生成的 spec；并不表示每条都存在同等严重的问题。

## 代表性修正

- `classification_report`：显式传入 `labels` 后，名称数量不匹配只警告；没有传 `labels` 才抛出异常。还移除了“labels 必须是已出现标签子集”的错误限制。
- `gradient_hessian`：Hessian 警告按样本权重计算比例；触发后提前返回，Hessian 未完成计算，且输出缓冲区会被写入。
- jc 流式解析器：对外输出经过 `add_jc_meta` 装饰器转换，错误记录是字典，并非内部异常元组。Linux `stat` 是多行合成一条文件记录。
- Textual `parse_rule_set`：生成器内部未捕获的 `StopIteration` 会转换成 `RuntimeError`，不能写成直接逸出。
- SQLGlot `to_node`：命中缓存返回同一节点，集合操作也可能复用 upstream；不能保证总是新建节点。负索引和缺失名称的异常条件也已分别限定。
- Darts `predict`：无协变量模型不要求提供或保存协变量；预测起点受 output_chunk_shift 影响。
- sktime `TinyTimeMixerForPrediction.forward`：`return_dict=False` 返回保留 None 的固定十项元组；light_mode、预测通道和 loss 条件分别说明。
- `.ts` / `.tsf` 读取器：修正未使用的 y_dtype、无标签文件返回值、default_tsf 字面量和可选元数据。

修正以当前实现为依据。例如 jc 的异常八进制转义行为保留在 spec 中，并未借此修改仓库实现。

## 可追溯产物

- `review.json`：154 条逐函数记录，含真实源码路径和行号、复用/新增来源、是否修正、问题依据、当前 spec 校验和，以及 12 个验证结果。索引从 0 开始。
- `specification_changes.diff`：所有修改前后的 spec 文本差异。
- `original_specifications/`：复核前八份完整 spec 文件备份。
- `apply_corrections.py`：从备份重建本次修正版，仅改 specification 字段；无网络/API 调用。
- `verify_review.py`：检查字段、章节、状态、源码 AST 一致性，并运行针对争议行为的本地验证。
- 数据目录中的 `specification_semantic_review_summary.json`：当前文件 SHA-256 和汇总。

数据目录中的 `specification_generation_summary.json` 是生成完成时的历史快照，其中“复用记录未变化”和文件哈希描述的是复核前状态。当前版本应以 semantic_review 汇总为准。

## 验证及边界

执行：`python analysis_artifacts/python_spec_review_20261213/verify_review.py`。

154 条记录的非 specification 字段保持不变，specification_status 全部为 ok，七个章节完整且顺序一致。目标函数与仓库的执行 AST 全部一致；比较仅忽略文档字符串，避免提取时的 docstring 缩进格式差异造成误判。

12 个定点验证通过，包括 jc 的八进制、rsync 文件类型、流式错误字典、stat 多行记录、ls 边界、URL 错误、无分区磁盘记录，以及 Textual 生成器、SQLGlot 缓存、分类报告名称检查。后三类使用真实函数体并显式提供最小依赖桩，验证控制流，不冒充完整项目运行。

这是源码语义复核和定点验证，不是形式化证明，也未运行八个项目的完整测试集。本次没有启动 Python AdverBug。
