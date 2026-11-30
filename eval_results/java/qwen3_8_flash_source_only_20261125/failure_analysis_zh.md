# Qwen 3.8 Flash Java 测试失败原因分析

评估目录：`eval_results/java/qwen3_8_flash_source_only_20261125/original/`  
输入场景：`source-code-only`  
统计范围：Java 评估数据中的 119 个目标。

## 总体结果

| 评估结果 | 数量 | 说明 |
|---|---:|---|
| 通过 | 92 | 测试编译并通过执行 |
| 测试执行失败 | 12 | 测试启动，但出现断言失败或运行时错误 |
| 编译失败 | 7 | 生成测试未能通过 Java 编译 |
| 没有可评估测试 | 7 | Agent 超时或达到调用次数限制，没有留下可评估测试 |
| 评估超时 | 1 | 测试已生成，但评估构建超过时限 |
| **合计** | **119** | |

以上是原始评估结果。`createTaskExecutorContext` 后续通过添加 JVM 参数单独重评成功；该重评不覆盖原始汇总中的失败记录。

## 测试执行失败：12 个目标

### 环境或测试初始化问题

- Flink 的 `translateToPlanInternal` 和 `onMatch` 两个目标：测试初始化时 ServiceLoader 找不到 `org.apache.flink.formats.testcsv.TestCsvFormatFactory`，继而报告无法加载 executor。测试没有进入目标方法的正常断言阶段，属于测试运行环境/依赖可见性问题。
- Flink 的 `createTaskExecutorContext`：测试通过反射访问 `java.util.Collections$UnmodifiableMap.m`，在当前 Java 模块访问规则下触发 `InaccessibleObjectException`（`java.base` 没有向 unnamed module 开放 `java.util`）。单独加入 `--add-opens=java.base/java.util=ALL-UNNAMED` 后，评估通过，见 `add_opens/flink_createTaskExecutorContext/summary.json`。
- Flink 的 `DefaultDispatcherResourceManagerComponentFactory.create`：Mockito 对两个 mock 方法配置了不允许抛出的 checked `FlinkException`，产生 `MockitoException`；同一测试类另有一条 `leaderElection.close()` 交互断言未满足。
- Undertow 的 `handle`：测试把 `Http2PushPromiseParser` 转成 `Http2HeadersParser`，导致 `ClassCastException`，属于测试选择/转换 parser 的问题。

### 断言与目标实际行为不符

- Flink `resizeHashTable`：两条断言失败，分别是期望 16 个元素但实际得到 10 个，以及期望新 bucket 的 entry count 为 0 但实际为 1。
- Flink `streamOperatorStateContext`：测试期望不调用文件合并恢复注册方法，但实际发生了调用。
- TwelveMonkeys `read`：8 条断言失败，涉及像素值、源区域/目标尺寸行为，以及异常类型或是否抛出异常。
- TwelveMonkeys `getRawImageType`：组件数量和 premultiplied 状态断言失败，另有 1 个测试错误。
- Undertow `encode`：预期第二轮编码包含 header 字段，但实际输出只有一个字节。
- Undertow `createFrameHeaderImpl`：padding/trailer buffer 的字节内容断言不符。
- Undertow `handleRequest`：预期下游 handler 调用一次，实际调用零次。

这些断言失败只能说明生成测试与当前目标实现行为不一致；单凭评估日志不能据此认定产品代码存在缺陷。

## 编译失败：7 个目标

- Flink 6 个：生成测试存在缺失类型引用/导入（包括 `Type`、`ExecutionVertexID`、`WatermarkStatus`、`MailboxExecutor`、`MailOptions`、`SqlOperatorTable`），或未处理 `BackendBuildingException`。
- Leaf 1 个：生成测试把 `Object` 赋给 `String`，编译时报类型不兼容。

这些都发生在生成测试的 test-compile 阶段，不是目标生产代码编译失败。

## 没有可评估测试：7 个目标

评估结果显示这些目标的 `generated_tests` 为空；Mini SWE Agent 在时限或调用上限内没有留下可提取的测试文件：

- Flink：`invoke`（`DataSourceTask`）、`submitTask`、`convertFrom`、`translateToPlanInternal`（Python Group Window Aggregate）。其中 Agent 状态分别为 TimeExceeded 或 LimitsExceeded。
- TwelveMonkeys：`read`、`decode`，均为 TimeExceeded。
- Parquet：`getFileEncryptionProperties`，为 TimeExceeded。

另有 Flink `onMatch` 达到评估构建超时；该目标生成了测试文件，但未能完成评估。

## 证据文件

- 项目级结果：`original/<project>/evaluated_results.json`
- 项目级摘要：`original/<project>/summary.json`
- 详细 Maven 编译/测试日志：`original/<project>/logs/`
- `createTaskExecutorContext` 补 JVM 参数重评：`add_opens/flink_createTaskExecutorContext/summary.json`
