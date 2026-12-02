# gpt-6-luna Java 源代码测试评估汇总

本报告对应 `results/agicto_gpt-6-luna_java_source_only/` 生成的 119 份测试，在**原始源码**上使用 `eval/eval_java.py` 评估。8 个项目均已完成。逐项目汇总见 `original/<项目>/summary.json`，逐目标结果和日志分别见同目录的 `evaluated_results.json`、`logs/`。`summary.json` 和 `status.json` 保存原始机器可读运行结果；`summary.json` 的 `effective_summary` 另存采用重评后的汇总。主指标以两项重评结果替换对应原始结果，见 [重评说明](zero_coverage_reevaluation/summary.md)。

| 原始评估结果 | 目标数 |
|---|---:|
| 测试全部通过 | 110 |
| 测试已运行，仅有断言失败 | 3 |
| 测试报告包含运行时错误 | 4 |
| 生成测试编译失败 | 1 |
| 评估超时 | 1 |
| **合计** | **119** |

## 整体实验指标

所有任务比率均以 **119 个目标**为分母。119 个目标的 mini-swe-agent 状态均为 `Submitted`，且全部进入评估。下表的“执行成功”指测试实际运行，测试报告没有非断言类 `errors`；仅有断言失败仍计入执行成功。主指标将 `IndexImage.main` 和 `HadoopFsFactory.create` 替换为独立重评结果；其余目标使用原始结果。采用这一口径，共有 118 个目标产生 JaCoCo 执行数据，这与严格执行成功数的口径不同。

| 指标 | 数量 | 比率 |
|---|---:|---:|
| 生成了可评估测试 | 119 / 119 | 100.00% |
| 生成测试编译通过 | 118 / 119 | 99.16% |
| 测试执行成功（允许断言失败） | 114 / 119 | 95.80% |
| 测试全部通过 | 111 / 119 | 93.28% |

函数级覆盖率按目标函数的**可覆盖行数和分支数加权汇总**，即各目标的 covered 之和除以 total 之和。编译失败目标的 covered 按 0 计。118 个目标的分母来自采用的评估结果的 JaCoCo 方法报告；另 1 个目标的分母按下述 XML 补齐，因此下表覆盖全部 119 个目标。

| 覆盖率 | 已覆盖 / 可覆盖 | 比率 |
|---|---:|---:|
| 目标函数行覆盖率 | 6,969 / 11,026 | 63.21% |
| 目标函数分支覆盖率 | 3,633 / 6,501 | 55.88% |

分母补齐证据：

- Undertow `ChunkedStreamSourceConduit.read(ByteBuffer)` 编译失败，本次同项目的 [JaCoCo XML](original/undertow/individual_xml/0000_start_bb36b8d190.xml) 中，对应描述符 `(Ljava/nio/ByteBuffer;)I` 的方法有 72 个可覆盖行、44 个可覆盖分支。该类还有一个 `read(ByteBuffer[], int, int)` 重载，未计入此目标。
重评替换说明：

- TwelveMonkeys `IndexImage.main` 原始测试在子 JVM 执行目标，原始 JaCoCo 报告为 0；[重评](zero_coverage_reevaluation/TwelveMonkeys/0000_main_85a67ec573.json)为子 JVM 添加探针，6 个测试通过，覆盖 142/168 行、107/130 分支。
- Flink `HadoopFsFactory.create(URI)` 原始评估超时；[重评](zero_coverage_reevaluation/flink/0003_create_3ce2344314.json)在同一镜像中 9 个测试全部通过，覆盖 40/54 行、13/20 分支。本次方法分母直接来自重评 JaCoCo XML。

此前 [Qwen 报告](../qwen3_8_flash_source_only_20261125/summary.md)只覆盖 **118/119 个目标的已知分母**：Qwen 的 `RocksDBKeyedStateBackendBuilder.build()` 编译失败，缺少 91 行、16 分支。本报告包含该目标的 JaCoCo 方法计数。Qwen 报告的主表现已补齐同一分母，两份报告均使用 **119 目标、11,026 行、6,501 分支**进行比较。

### 各项目结果

“执行”沿用上面的严格口径；行、分支列均为“采用的覆盖/可覆盖”，包含上述两项重评。

| 项目 | 目标 | 编译 | 执行 | 全通过 | 函数行 | 函数分支 |
|---|---:|---:|---:|---:|---:|---:|
| TwelveMonkeys | 12 | 12 | 12 | 12 | 997/1,250 | 549/848 |
| flink | 57 | 57 | 56 | 56 | 2,820/4,817 | 1,228/2,272 |
| leaf | 9 | 9 | 9 | 9 | 547/921 | 316/576 |
| netbeans | 7 | 7 | 7 | 7 | 389/491 | 248/348 |
| resforge | 5 | 5 | 5 | 5 | 443/718 | 265/540 |
| ofdrw | 8 | 8 | 7 | 5 | 507/828 | 262/541 |
| parquet | 3 | 3 | 3 | 3 | 165/201 | 74/92 |
| undertow | 18 | 17 | 15 | 14 | 1,101/1,800 | 691/1,284 |
| **合计** | **119** | **118** | **114** | **111** | **6,969/11,026** | **3,633/6,501** |

## 每个任务的平均用时与花费

“生成用时”取各生成结果的 `mini_swe_agent.time_seconds`，“评估用时”取 `evaluation.duration_seconds`；两者均为**每个函数任务的耗时均值**，不是整个批次的墙钟时间。评估平均用时保留原始批次记录，包含编译失败、测试失败及 Flink 的 1,200 秒超时目标，不包含后续重评用时。API 花费取 `mini_swe_agent.model_cost`，该字段由 LiteLLM 以美元估算，再按运行配置的固定汇率 **1 美元 = 6.6527 元**换算。该配置按输入 **￥0.63/百万 tokens**、输出 **￥3.15/百万 tokens**计价。

| 项目 | 任务数 | 平均生成用时（秒） | 平均评估用时（秒） | 平均 API 花费（元/任务） | 记录的 API 花费合计（元） |
|---|---:|---:|---:|---:|---:|
| TwelveMonkeys | 12 | 340.4 | 42.9 | 0.0714 | 0.8573 |
| flink | 57 | 408.3 | 166.1 | 0.0794 | 4.5256 |
| leaf | 9 | 786.4 | 75.4 | 0.1159 | 1.0429 |
| netbeans | 7 | 289.3 | 82.5 | 0.0530 | 0.3710 |
| resforge | 5 | 394.6 | 45.3 | 0.0606 | 0.3031 |
| ofdrw | 8 | 269.9 | 120.0 | 0.0699 | 0.5595 |
| parquet | 3 | 388.5 | 103.3 | 0.0646 | 0.1937 |
| undertow | 18 | 421.7 | 81.0 | 0.0915 | 1.6468 |
| **全部任务** | **119** | **414.7** | **119.3** | **0.0798** | **9.4999** |

最终生成记录中的美元费用合计为 **$1.4280**。平均与合计只统计**最终保存的 119 条生成记录**；若断点续跑前有未保存在最终结果中的尝试，它们的耗时和费用不在这些数值中。因此 ￥9.4999 是记录值的估算，不能当作供应商账单的精确金额。评估阶段的 Docker 计算资源费用未计入 API 花费。

## 未通过目标的逐项归因

“待核实测试预期”表示日志只证明生成测试与当前实现不一致，不能据此认定生产源码有缺陷。相同方法名用类名区分。

| 项目与目标 | 阶段 | 日志所示直接原因 | 归因 |
|---|---|---|---|
| ofdrw `TrueTypeFont.parse` | 断言 | 生成测试要求随附的 OpenType CFF 字体解析结果非空，实际为空 | 待核实测试预期和样本适用性 |
| ofdrw `CuttingRideStampPos.getAppearance` | 断言 | 生成测试预期位置为 -8，实际为 -6 | 待核实测试预期 |
| ofdrw `RidingStampPos.getAppearance` | 运行时错误 | 生成测试的 `FixedReader` 初始化时找不到临时 OFD 包中的 `OFD.xml`；9 个用例均在该阶段报错 | 生成测试夹具问题，未验证目标逻辑 |
| undertow `ChunkedStreamSourceConduit.read` | 编译 | 生成测试直接访问类中的私有字段 `closed` | 生成测试代码问题 |
| undertow `Http2DataStreamSinkChannel.createFrameHeaderImpl` | 断言及运行时错误 | 3 条帧字节断言失败，另 1 条在生成测试的 `bytes` 辅助方法中对空缓冲区解引用 | 测试预期待核实；辅助方法有明确错误 |
| undertow `HostHeaderHandler.handleRequest` | 断言 | 生成测试预期 IPv6 映射地址形式的 Host 会传给下游，实际调用次数为 0 | 待核实测试预期 |
| undertow `Substitution.parse` | 运行时错误 | 生成测试传入 `%{REMOTE_ADDR}\|%{ENV:MODE}`，解析器抛出 `IllegalArgumentException` | 待核实测试输入和预期 |
| flink `SplitAggregateRule.onMatch` | 运行时错误 | 4 个用例初始化表环境时均找不到服务提供者 `TestCsvFormatFactory` | 测试环境的依赖或服务发现问题，未验证目标逻辑 |

## 解释范围

唯一的编译失败发生在生成测试的 `testCompile` 阶段，不是生产源码编译失败。未通过的断言需要结合项目约定或独立参考测试复核；运行时错误与评估超时也不能直接作为生产源码缺陷的证据。本报告均针对原始源码，主指标包含上述两项独立重评；原始运行状态和逐项目原始记录保留不变，没有混入其他模型的测试结果。
