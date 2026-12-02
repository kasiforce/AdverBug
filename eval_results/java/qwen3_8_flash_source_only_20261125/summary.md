# Qwen 3.8 Flash Java 源代码测试评估汇总

本报告对应 `original/` 中的 119 个 Java 目标，输入为源代码。逐项证据见 `original/<项目>/evaluated_results.json` 及同目录的 `logs/`；原始分组分析见 [failure_analysis_zh.md](failure_analysis_zh.md)。下表按原始评估结果统计，后续单独重评不覆盖原始记录。

| 原始结果 | 目标数 |
|---|---:|
| 测试通过 | 92 |
| 测试已启动但未通过 | 12 |
| 生成测试编译失败 | 7 |
| 未留下可评估测试 | 7 |
| 评估构建超时 | 1 |
| **合计** | **119** |

## 整体实验指标

下表的任务比率均以数据集的 **119 个目标**为分母。执行率按“测试已实际运行，且没有非断言类运行时错误”统计；只有断言失败的目标仍计入执行成功。原始评估有 104 个目标进入测试执行，其中 6 个目标的测试报告包含运行时 `errors`，因此按此口径执行成功为 98 个。

| 指标 | 原始评估 | 比率 |
|---|---:|---:|
| 生成了可评估测试 | 112 / 119 | 94.12% |
| 测试编译通过 | 104 / 119 | 87.39% |
| 测试执行成功（允许断言失败） | 98 / 119 | 82.35% |
| 测试全部通过 | 92 / 119 | 77.31% |

函数级覆盖率采用**行数/分支数加权汇总**：分子为目标函数被覆盖的行或分支之和，分母为目标函数可覆盖的行或分支之和。没有测试文件、编译失败或评估超时的目标覆盖数按 **0** 计入。原始评估直接给出 104 个函数的分母；另外 14 个从同项目保存的 JaCoCo XML 方法计数补齐。最后一个 `RocksDBKeyedStateBackendBuilder.build` 的分母由后续 gpt-6-luna 在**同一 Flink 镜像、同一目标函数**的 [JaCoCo XML](../agicto_gpt-6-luna_source_only_original/original/flink/individual_xml/0033_build_12c9e392ed.xml) 补齐，为 91 行、16 分支。Qwen 对该目标的覆盖数仍按 0 计；没有借用 gpt-6-luna 的覆盖数。下表使用 **119/119 个目标的完整分母**，可与 gpt-6-luna 报告直接比较。

| 覆盖率 | 已覆盖 / 可覆盖 | 全部目标口径 |
|---|---:|---:|
| 目标函数行覆盖率 | 9,045 / 11,026 | 82.03% |
| 目标函数分支覆盖率 | 5,291 / 6,501 | 81.39% |

`RocksDBKeyedStateBackendBuilder.build` 在 Qwen 原始运行中因生成测试未处理 `BackendBuildingException`，于 `testCompile` 阶段失败，故没有本次运行的 JaCoCo XML。旧版汇总只包含 118 个目标的已知分母（10,935 行、6,485 分支）；上表已把缺少的 91 行、16 分支计入。覆盖率不以“有报告的函数数”或“通过的测试数”为分母。

### 各项目结果

下表的“执行”沿用上面的严格口径；行、分支列均为“已覆盖/可覆盖”，分母覆盖全部目标。

| 项目 | 目标 | 编译 | 执行 | 全通过 | 函数行 | 函数分支 |
|---|---:|---:|---:|---:|---:|---:|
| TwelveMonkeys | 12 | 10 | 9 | 8 | 987/1,250 | 627/848 |
| flink | 57 | 46 | 42 | 40 | 3,330/4,817 | 1,603/2,272 |
| leaf | 9 | 8 | 8 | 8 | 843/921 | 499/576 |
| llmgen_java_netbeans_claude_code_gui | 7 | 7 | 7 | 7 | 476/491 | 324/348 |
| llmgen_java_resforge | 5 | 5 | 5 | 5 | 717/718 | 500/540 |
| ofdrw | 8 | 8 | 8 | 8 | 820/828 | 512/541 |
| parquet | 3 | 2 | 2 | 2 | 136/201 | 58/92 |
| undertow | 18 | 18 | 17 | 14 | 1,736/1,800 | 1,168/1,284 |

## 每个任务的平均用时与花费

“生成用时”取最终生成结果中的 `mini_swe_agent.time_seconds`，“评估用时”取 `original/` 中的 `evaluation.duration_seconds`，均按**每个函数任务**取算术平均，包含未生成测试或未通过评估的目标；不是整个批次的墙钟时间。单独的 `add_opens` 重评不计入评估用时。Qwen 生成结果的 `model_cost` 均为 0，故费用按最终结果所引用轨迹中每次 API 响应的 `usage` 重新估算：**普通输入 ¥0.8/百万 tokens，缓存命中输入 ¥0.1/百万 tokens，输出 ¥2.7/百万 tokens**。`prompt_tokens_details.cached_tokens` 从输入总量中单独计价；轨迹是普通 Chat 调用，未使用 Batch 或显式缓存创建计价。

| 项目 | 任务数 | 平均生成用时（秒） | 平均评估用时（秒） | 平均 API 花费（元/任务） | 可见用量估算花费合计（元） |
|---|---:|---:|---:|---:|---:|
| TwelveMonkeys | 12 | 1,022.5 | 23.9 | 0.5808 | 6.9699 |
| flink | 57 | 1,034.3 | 136.8 | 0.7863 | 44.8170 |
| leaf | 9 | 805.4 | 40.8 | 0.7799 | 7.0188 |
| llmgen_java_netbeans_claude_code_gui | 7 | 715.5 | 44.0 | 0.5306 | 3.7145 |
| llmgen_java_resforge | 5 | 778.0 | 22.0 | 0.7217 | 3.6087 |
| ofdrw | 8 | 622.7 | 25.9 | 0.4348 | 3.4784 |
| parquet | 3 | 866.2 | 27.4 | 0.3669 | 1.1007 |
| undertow | 18 | 787.5 | 47.5 | 0.4569 | 8.2246 |
| **全部任务** | **119** | **917.0** | **84.1** | **0.6633** | **78.9326** |

可见的 7,957 次 API 响应共报告输入 **494,040,511 tokens**，其中缓存命中 **479,520,768**、普通输入 **14,519,743**；输出 **7,172,126 tokens**。按上述单价计算的 API 费用合计为 **¥78.9326**，平均每任务 **¥0.6633**。任务元数据共计 7,964 次 API 调用，比可见 `usage` 记录多 7 次；本表未推测这 7 次的用量。断点续跑前未保存在最终轨迹中的尝试，以及评估阶段的 Docker 资源费用，也未计入。这些数字是**按给定单价和可见用量计算的估算值**，不是供应商账单。

## 未通过目标的逐项归因

“待核实”表示日志只能证明测试预期与当前实现不一致，不能据此证明源代码有错误；需要结合项目约定或独立参考测试判定。相同方法名用类名区分。

| 项目与目标 | 阶段 | 日志所示直接原因 | 归因 |
|---|---|---|---|
| TwelveMonkeys `BMPImageReader.read` | 执行 | 8 条像素、区域、尺寸或异常行为断言失败 | 待核实测试预期；尚无源代码缺陷证据 |
| TwelveMonkeys `PCXImageReader.read` | 无测试 | Agent 达到时间上限，未留下可评估测试 | 生成过程未完成 |
| TwelveMonkeys `TIFFImageReader.getRawImageType` | 执行 | 组件数、预乘透明度断言失败，另有一条测试错误 | 待核实测试预期及测试错误；尚无源代码缺陷证据 |
| TwelveMonkeys `VP8Frame.decode` | 无测试 | Agent 达到时间上限 | 生成过程未完成 |
| Flink `ParquetSplitReaderUtil.createWritableColumnVector` | 编译 | 生成测试缺少 `Type` 等类型引用 | 生成测试代码问题 |
| Flink `DefaultDispatcherResourceManagerComponentFactory.create` | 执行 | Mockito 为不允许抛出 checked `FlinkException` 的 mock 方法配置该异常；另有 `leaderElection.close()` 交互断言失败 | 前者为生成测试代码问题；后者预期待核实 |
| Flink `BatchTask.invoke` | 编译 | 生成测试无法解析 `ExecutionVertexID` | 生成测试代码问题 |
| Flink `DataSourceTask.invoke` | 无测试 | Agent 达到时间上限 | 生成过程未完成 |
| Flink `CompactingHashTable.resizeHashTable` | 执行 | 两条计数断言分别期望 16、0，实际为 10、1 | 待核实测试预期；尚无源代码缺陷证据 |
| Flink `TaskExecutor.submitTask` | 无测试 | Agent 达到交互上限 | 生成过程未完成 |
| Flink `StreamTaskStateInitializerImpl.streamOperatorStateContext` | 执行 | 测试期望不注册文件合并恢复，实际调用了注册方法 | 待核实测试预期；尚无源代码缺陷证据 |
| Flink `StreamMultipleInputProcessorFactory.create` | 编译 | 生成测试无法解析 `WatermarkStatus` 等类型 | 生成测试代码问题 |
| Flink `StreamTwoInputProcessorFactory.create` | 编译 | 生成测试无法解析 `MailboxExecutor`、`MailOptions` 等类型 | 生成测试代码问题 |
| Flink `RocksDBKeyedStateBackendBuilder.build` | 编译 | 生成测试未处理 checked `BackendBuildingException` | 生成测试代码问题 |
| Flink `SqlToRelConverter.convertFrom` | 无测试 | Agent 达到时间上限 | 生成过程未完成 |
| Flink `Blackboard.convertExpression` | 编译 | 生成测试无法解析 `SqlOperatorTable` | 生成测试代码问题 |
| Flink `StreamExecOverAggregate.translateToPlanInternal` | 执行 | 初始化时找不到 `TestCsvFormatFactory`，后续 executor 加载失败 | 测试环境的依赖或服务发现问题；未验证目标逻辑 |
| Flink `StreamExecPythonGroupWindowAggregate.translateToPlanInternal` | 无测试 | Agent 达到交互上限 | 生成过程未完成 |
| Flink `FlinkSemiAntiJoinJoinTransposeRule.onMatch` | 超时 | 已生成测试，但评估构建超时 | 无法从现有结果判断测试或源代码 |
| Flink `SplitAggregateRule.onMatch` | 执行 | 初始化时找不到 `TestCsvFormatFactory`，后续 executor 加载失败 | 测试环境的依赖或服务发现问题；未验证目标逻辑 |
| Flink `Utils.createTaskExecutorContext` | 执行 | 生成测试的环境变量辅助方法反射访问 `java.util.Collections$UnmodifiableMap.m`，被 Java 模块限制拒绝 | 测试代码与 JVM 模块配置不兼容；加 `--add-opens` 单独重评通过 |
| Leaf `ThymeleafReactiveView.renderFragmentInternal` | 编译 | 生成测试将 `Object` 赋给 `String` | 生成测试代码问题 |
| Parquet `PropertiesDrivenCryptoFactory.getFileEncryptionProperties` | 无测试 | Agent 达到时间上限 | 生成过程未完成 |
| Undertow `HpackEncoder.encode` | 执行 | 预期第二轮编码包含 header 字段，实际只有一个字节 | 待核实测试预期；尚无源代码缺陷证据 |
| Undertow `Http2DataStreamSinkChannel.createFrameHeaderImpl` | 执行 | padding/trailer buffer 字节断言与实际结果不同 | 待核实测试预期；尚无源代码缺陷证据 |
| Undertow `Http2FrameHeaderParser.handle` | 执行 | 生成测试将 `Http2PushPromiseParser` 强转为 `Http2HeadersParser`，抛出 `ClassCastException` | 生成测试代码问题 |
| Undertow `HostHeaderHandler.handleRequest` | 执行 | 预期下游 handler 调用一次，实际为零次 | 待核实测试预期；尚无源代码缺陷证据 |

## 结论与重评说明

7 个编译失败均发生在**生成测试**的编译阶段，不是生产代码编译失败。12 个执行失败中，2 个由 Flink 测试依赖或服务发现引起，1 个由 JVM 模块访问限制引起，2 个包含明确的生成测试错误，其余 7 个涉及行为断言差异；仅凭这些日志不能认定目标源代码存在缺陷。7 个未生成测试及 1 个评估超时，也没有形成可用于判断源代码正确性的结果。

`Utils.createTaskExecutorContext` 已使用 `--add-opens=java.base/java.util=ALL-UNNAMED` 单独重评并通过，证据见 [add_opens/flink_createTaskExecutorContext/summary.json](add_opens/flink_createTaskExecutorContext/summary.json)。若以该结果替换原始记录，严格执行成功为 **99/119（83.19%）**，测试全部通过为 **93/119（78.15%）**；在同一 119 目标完整分母口径下，行覆盖变为 **9,140/11,026（82.89%）**，分支覆盖变为 **5,320/6,501（81.83%）**。编译数不变；替换结果与原始结果不可同时计入。
