# Luna Java 零覆盖目标重评

从原始评估选出 6 个目标行覆盖为零、以及 2 个因编译失败或超时无覆盖报告而在汇总中按零计入的目标。重评使用原始生成测试及原始评估镜像，目标超时均为 1,200 秒。只在 `IndexImage.main` 的测试启动子 JVM 时添加 JaCoCo agent 参数；测试用例和断言未修改。其他目标的生成测试未修改。记录中保存了完整的实际评估输入、输出及日志；原始结果未改写。

| 目标 | 原始记录 | 重评行 | 重评分支 | 重评结果 |
|---|---|---:|---:|---|
| TwelveMonkeys `IndexImage.main` | 0/168，测试通过 | 142/168 | 107/130 | 6/6 通过；子 JVM 加探针后采集到覆盖 |
| Flink `HadoopFsFactory.create` | 超时，无报告 | 40/54 | 13/20 | 9/9 通过；本次约 96 秒完成 |
| Flink `DataSourceTask.invoke` | 0/78，测试通过 | 0/78 | 0/38 | 2/2 通过；均在 `initInputFormat()` 调用中抛出预期异常，见下文 |
| Flink `RemoveCorrelationForScalarAggregateRule.onMatch` | 0/132，测试通过 | 0/132 | 0/58 | 4/4 通过，仍未记录目标覆盖 |
| Flink `SplitAggregateRule.onMatch` | 0/176，测试错误 | 0/176 | 0/36 | 4 个错误，初始化时缺少 `TestCsvFormatFactory` 服务提供者 |
| Flink `SubQueryRelDecorrelator.decorrelateRel` | 0/79，测试通过 | 0/79 | 0/38 | 2/2 通过，仍未记录目标覆盖 |
| OFDRW `RidingStampPos.getAppearance` | 0/77，测试错误 | 0/77 | 0/44 | 9 个错误，测试夹具中缺少 `OFD.xml` |
| Undertow `ChunkedStreamSourceConduit.read(ByteBuffer)` | 编译失败，无报告 | 无报告 | 无报告 | 测试直接访问私有字段 `closed`，再次编译失败 |

`DataSourceTask.invoke` 测试明确调用 `new DataSourceTask<>(environment).invoke()`；两个用例都断言 `initInputFormat()` 中抛出的异常。源代码中 `invoke` 首个语句是 `initInputFormat()`。因此记录为零并不能证明未调用该方法：异常在语句完成前离开，JaCoCo 的探针可能没有机会记录该路径。这两个测试也没有覆盖后续逻辑。类似的零覆盖报告应结合测试和插桩机制解释。

`IndexImage.main` 重评时，在测试已有的子进程命令中增加 `-javaagent:...=destfile=/results/jacoco.exec,append=true`，使多个顺序运行的子 JVM 与测试 JVM 的数据汇入本次结果。该调整仅用于本次独立重评，并非对所有 Java 子 JVM 的通用评估器修复。见 [重评代码](run.py)、[IndexImage 的输入与结果](TwelveMonkeys/0000_main_85a67ec573.json)、[JaCoCo XML](TwelveMonkeys/individual_xml/0000_main_85a67ec573.xml) 和 [运行日志](TwelveMonkeys/logs/0000_main_85a67ec573.log)。

若仅将这两个覆盖数非零的重评结果分别替换原始汇总对应目标，其他 117 项保持原记录，行覆盖为 **6,969/11,026 = 63.21%**，分支覆盖为 **3,633/6,501 = 55.88%**。这是原始评估和重评混合的敏感性分析，并非原始运行结果；其中 `HadoopFsFactory.create` 的变化来自原始超时任务重跑成功，并非子 JVM 插桩。完整机器记录见 [results.json](results.json)。

复现：`python eval_results/java/agicto_gpt-6-luna_source_only_original/zero_coverage_reevaluation/run.py`；需访问相同 Docker 镜像与 Docker daemon。当前镜像标签未固定为镜像摘要，后续镜像变动可能影响复现。
