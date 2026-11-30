# Java 生成测试检错汇总（源码与错误代码对照）

更新日期：2026-11-25。所有项目统一按 `src_file` 和规范化 `method_key` 配对；Flink、Undertow 同时校验了 `instance_id`。

| 项目 | 目标数 | 源码通过/错误失败 | 源码失败/错误通过 | 两边通过 | 两边失败 | 同测试及配置确认检错 |
|---|---:|---:|---:|---:|---:|---:|
| OFDRW | 2 | 1 | 0 | 1 | 0 | 1 |
| Parquet | 3 | 1 | 0 | 2 | 0 | 1 |
| Thymeleaf | 9 | 6 | 0 | 3 | 0 | 5 |
| TwelveMonkeys | 9 | 3 | 0 | 6 | 0 | 3 |
| Flink | 23 | 8 | 0 | 9 | 6 | 8 |
| Undertow | 7 | 2 | 0 | 5 | 0 | 2 |
| **合计** | **53** | **21** | **0** | **26** | **6** | **20** |

“源码通过/错误失败”表示同一目标的源码版本通过、错误版本编译成功但测试失败，是严格确认检错的条件。Flink 的 6 个“两边失败”中，1 个源码和错误版本均编译失败，另外 5 个源码测试本身失败，均不计为检出。Flink buggy 评测另有 9 项未与这套测试目标匹配；Undertow 有 7 项未匹配，不纳入配对目标分母。

注意分母口径：bug 分类报告统计 63 个实际执行的 buggy 目标（原四项目 23 + Flink 33 + Undertow 7）；本文件统计 53 个能与源码评测配对的目标。两者相差的 10 个均为 Flink buggy 评测目标，在源码评测结果中找不到相同 `instance_id`，因此不能用于“源码通过、buggy 失败”的严格对照。另有未匹配到 bug 的源码测试目标也不纳入 53 的配对分母。

严格确认检错的函数：

- Flink（8）：`ParquetSplitReaderUtil.createVectorFromConstant`、`ParquetSplitReaderUtil.createWritableColumnVector`、`ResultPartitionFactory.create`、`JoinDriver.prepare`、`CompactingHashTable.resizeHashTable`、`MutableHashTable.buildTableFromSpilledPartition`、`MetricStore.add`、`OperatorStateRestoreOperation.restore`。
- Undertow（2）：`Http2FrameHeaderParser.handle`、`RewriteHandler.handleRequest`。

## 总体结论

六个项目共 53 个配对目标，严格确认检错 20 个，检错率为 37.74%。其余配对目标中，26 个源码与错误版本测试均通过，6 个两边均失败；没有出现源码失败而错误版本通过的配对。严格确认检错的函数见各项目分类表；Flink（8）：`ParquetSplitReaderUtil.createVectorFromConstant`、`ParquetSplitReaderUtil.createWritableColumnVector`、`ResultPartitionFactory.create`、`JoinDriver.prepare`、`CompactingHashTable.resizeHashTable`、`MutableHashTable.buildTableFromSpilledPartition`、`MetricStore.add`、`OperatorStateRestoreOperation.restore`；Undertow（2）：`Http2FrameHeaderParser.handle`、`RewriteHandler.handleRequest`。

原有四项目中的源码补评备注仍适用：Thymeleaf Spring 5 `renderFragmentInternal` 两边测试及配置不同，需统一后才能严格比较；旧合并文件覆盖率仍对应原 10 个目标，未重新计算。

缺失源码评测已补齐：IndexImage.main 源码 37/37 通过、错误代码失败；PSDImageReader.main 源码 11/11 通过、错误代码通过。

按结果字段检错 11/23（47.83%）；严格要求同一套测试和配置时可确认 10/23（43.48%）。Thymeleaf Spring 5 renderFragmentInternal 两边测试及配置不同，仍需统一后重评。

补跑使用现有生成测试，已核对与 buggy 评测中的测试和配置一致。原目录旧的合并文件覆盖率仍对应原 10 个目标；未重新计算合并文件覆盖率。
