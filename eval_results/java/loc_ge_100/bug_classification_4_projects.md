# 六个 Java 项目的生成 Bug 分类与测试检测结果

生成日期：2026-11-11；更新：2026-11-25（加入 Flink、Undertow）

## 1. 分析范围

本报告汇总六个项目中实际运行生成测试的 63 个 buggy 目标。前四项目保留原有分类细节；Flink、Undertow 根据本轮源码/buggy 对照补入分类与严格检错详情。

| 项目 | 执行 Bug 数 | Killed | Survived | Mutation Score |
|---|---:|---:|---:|---:|
| TwelveMonkeys | 9 | 3 | 6 | 33.33% |
| Thymeleaf | 9 | 6 | 3 | 66.67% |
| Parquet | 3 | 1 | 2 | 33.33% |
| OFDRW | 2 | 1 | 1 | 50% |
| Flink | 33 | 16 | 16（另有 1 项编译失败） | 50%* |
| Undertow | 7 | 2 | 5 | 28.57% |
| **合计** | **63** | **29** | **33（另有 1 项编译失败）** | **46.77%*** |

这里的 `killed` 表示生成测试在错误代码上出现断言失败或错误；`survived` 表示错误代码成功编译且生成测试全部通过。星号分数按 killed/(killed+survived) 计算，排除编译失败项。总分数为 29/62（46.77%），Flink 为 16/32（50%）；另有 1 个 compile_failed，不计入标准 mutation-score 分母。

严格的“检错”还要求同一目标在源码版本通过、buggy 版本编译成功且测试失败。六项目统一配对后为 53 个目标，满足该条件 20 个（37.74%）。本报告的 63 是 buggy 侧实际执行数；其中 Flink 33 个里有 10 个在源码评测中找不到相同 `instance_id`，所以未纳入 53 个配对目标。反向也有源码测试目标未匹配到 bug（Flink 9 个、Undertow 7 个），它们同样不计入配对分母。

## 2. 六个项目的错误分类

分类依据是错误代码相对源码引入的主要根因。一个 bug 可能有多个表现，本报告为每个 bug 选择一个主要类别；Flink、Undertow 的新增分类按各自 bug 描述归类。表中纳入 63 个 buggy 目标，1 个编译失败单独列出，不算 killed 或 survived。

| 主要错误类型 | 数量 | Killed | Survived | 编译失败 | 示例 |
|---|---:|---:|---:|---:|---|
| 错误变量、字段或数据源 | 17 | 6 | 11 | 0 | TwelveMonkeys BMP：将 `getSourceBands()` 错换成 `getDestinationBands()`；Flink `MetricStore.add` 使用错误的 vertex 标识来源。 |
| 参数顺序、参数角色、索引或坐标错误 | 14 | 8 | 6 | 0 | TwelveMonkeys WebP 对调预测参数；Flink Map 子向量构造时 key/value 类型位置颠倒。 |
| 执行顺序或覆盖优先级错误 | 3 | 3 | 0 | 0 | Thymeleaf：合并顺序使 path variables 覆盖调用者显式 model。 |
| 条件强化或守卫条件错误 | 8 | 3 | 5 | 0 | Parquet Bloom-filter length 被错误地绑定到 offset 存在条件。 |
| 语义反转或逻辑生成错误 | 1 | 1 | 0 | 0 | Parquet Eq/NotEq 生成代码使用了错误的字段结果处理逻辑。 |
| 算术公式错误 | 1 | 0 | 1 | 0 | TwelveMonkeys JPEG predictor 初始值公式额外减去 `selection`。 |
| 状态机、状态更新或控制流错误 | 6 | 3 | 3 | 0 | Flink 重复 state 名称时覆盖已有状态；Undertow HTTP/2 parser 错报当前 frame 完成状态。 |
| 配置传播、类型配置或限制绕过 | 8 | 2 | 5 | 1 | Parquet 加密配置遗漏 complete-column 标志；Flink OVER 转换使用错误的输出 row type（该项编译失败）。 |
| 输入规范化或符号丢失 | 1 | 0 | 1 | 0 | OFDRW 解析 `-0x...` 前删除负号。 |
| 策略选择、操作数位置或分支优先级错误 | 4 | 3 | 1 | 0 | Flink 分组集改写抢先于 monopole 优化；Undertow 同时支持文本/二进制 decoder 时选择了错误分支。 |
| **合计** | **63** | **29** | **33** | **1** | — |

该根因分类与源码/buggy 严格配对统计是不同口径：本节按 buggy 侧 63 项归类；其中 10 个 Flink 目标缺少相同 `instance_id` 的源码评测，故不能参与严格检错率计算。分类表中的 killed/survived 是 buggy 侧测试结果，不表示每个 killed 都已通过源码侧基线确认。

## 3. TwelveMonkeys

| 函数 | 引入的错误 | 主要分类 | 结果 |
|---|---|---|---|
| `IndexImage.main` | 同时指定 palette image 和 background color 时，调色板生成错误地使用输入图像而不是指定的 palette image | 错误字段/API 选择 | killed |
| `BMPImageReader.read` | 裁剪源图像时使用 `destinationBands`，而不是 `sourceBands` | 错误字段/API 选择 | survived |
| `JPEGLosslessDecoder.decode` | 预测初始值计算中错误地额外减去 `selection` | 算术公式错误 | survived |
| `PCXImageReader.read` | 使用目标波段选择代替源波段选择 | 错误字段/API 选择 | survived |
| `TIFFImageReader.getRawImageType` | 使用最后一个 extra sample 判断 alpha 预乘，而不是建立 alpha 语义的第一个条目 | 错误数组元素/数据源 | survived |
| `PredictorTransform.applyInverse` | 交换 top 与 top-left 两个预测参数 | 参数角色交换 | killed |
| `LoopFilter.loopFilterUVBlock` | 使用 `loop_filter_level` 计算 sharpness 上限，而不是 `sharpnessLevel` | 错误变量 | killed |
| `VP8Frame.decode` | 交换 segmentation-enabled 与 absolute-delta 两个布尔参数 | 参数角色交换 | survived |
| `PSDImageReader.main` | 同时使用 source region 和 subsampling 时，错误地从 region 绝对起点计算 subsampling offset | 参数/坐标计算错误 | survived |

主要特征：

- 主要集中在值来源选错和参数角色交换。
- BMP 与 PCX 是同一种 mutation 模式：`sourceBands` 被替换为 `destinationBands`。
- survived bug 多数依赖罕见输入组合，例如不同的源/目标波段映射、特殊 JPEG scan 参数、多个 TIFF extra samples 或特殊 VP8 segmentation 配置。

结果文件：`eval_results/java/loc_ge_100/twelvemonkeys_buggy/evaluated_results.json`

## 4. Thymeleaf

| 函数 | 引入的错误 | 主要分类 | 结果 |
|---|---|---|---|
| Spring 5 `renderFragment` | 提前合并显式 model，导致 path variables 覆盖 model | 覆盖优先级错误 | killed |
| Spring 5 `renderFragmentInternal` | data-driven 模式强制使用 `Integer.MAX_VALUE`，忽略最大 chunk 配置 | 配置传播/限制绕过 | killed |
| Spring 6 `renderFragment` | path variables 覆盖显式 model | 覆盖优先级错误 | killed |
| Spring 6 `renderFragmentInternal` | path variables 覆盖 controller render attributes | 覆盖优先级错误 | killed |
| `DialectSetConfiguration.build` | 默认 prefix 从尚未设置的 configuration 读取，而不是从 dialect 读取 | 错误对象/数据源 | killed |
| `handleStandaloneElement` | 对延迟处理增加额外条件，导致部分 before-model 不进入 throttle 队列 | 条件强化 | survived |
| `handleOpenElement` | 使用 `setBodyModelProcessable` 代替 `insertImmediatelyAfterModelProcessable` | 错误状态标志 | survived |
| `performLiteralSubstitution` | 嵌套表达式关闭时提前设置 `inNothing=true` | 状态机转换错误 | survived |
| `parseAttributeSequence` | value 的行列位置错误使用 attribute name 的位置 | 错误元数据变量 | killed |

主要特征：

- 模型合并顺序是最明显的一组错误，共 3 个，全部被生成测试杀死。
- Spring 5 与 Spring 6 的同步视图 bug 属于同一种跨版本重复 mutation。
- `DialectSetConfiguration.build` 的错误代码对长方法进行了大量无意义格式重写，但主要语义变化只是将 `processorDialect.getPrefix()` 改为 `dialectConfiguration.getPrefix()`。这属于修改范围过大、实际语义变化很小的生成噪声。

结果文件：`eval_results/java/loc_ge_100/leaf_buggy/evaluated_results.json`

## 5. Parquet

| 函数 | 引入的错误 | 主要分类 | 结果 |
|---|---|---|---|
| `IncrementallyUpdatedFilterPredicateGenerator.run` | Eq/NotEq 生成代码使用重复字段结果处理，而不是标量字段处理 | 语义/逻辑生成错误 | killed |
| `EncryptionPropertiesReader.getFileEncryptionProperties` | 同时启用 complete-column encryption 和 plaintext footer 时遗漏 complete-column 标志 | 配置传播或限制绕过 | survived |
| `ParquetMetadataConverter.fromParquetMetadata` | 只有存在 Bloom-filter offset 时才复制 Bloom-filter length | 条件强化或守卫条件错误 | survived |

主要特征：

- `run` 的生成代码使用了错误的字段结果处理逻辑，source-code-only 测试成功检测到该错误。
- `getFileEncryptionProperties` 只有在 complete-column encryption 与 plaintext footer 同时配置时才暴露。
- `fromParquetMetadata` 只有在 Bloom-filter length 存在但 offset 不存在时才暴露。
- 三个 bug 都有明确的可观察语义差异，但现有生成测试没有覆盖相应的配置、元数据或生成代码语义。

结果文件：`eval_results/java/loc_ge_100/parquet_buggy/evaluated_results.json`

## 6. OFDRW

| 函数 | 引入的错误 | 主要分类 | 结果 |
|---|---|---|---|
| `TrueTypeFont.parse` | 读取 `name` 表被错误要求同时存在 `cmap` 表 | 条件强化/错误组件依赖 | killed |
| `NamedColor.rgb` | 解析 `-0x...` 前删除负号 | 输入规范化/符号丢失 | survived |

`TrueTypeFont.parse` 将：

```java
if (tables.containsKey("name"))
```

改为：

```java
if (tables.containsKey("name") && tables.containsKey("cmap"))
```

这会将两个独立的可选字体表错误绑定，使应执行的名称解析被跳过，属于条件强化导致的功能遗漏。

`NamedColor.rgb` 改变了带符号十六进制数的含义。Java 的实际行为为：

```text
Color.decode("-0x1a2b3c") -> RGB(229, 212, 196)
Color.decode("0x1a2b3c")  -> RGB(26, 43, 60)
```

现有测试没有覆盖负十六进制输入，因此该 bug survived。原始 `validation_result` 声称原代码会异常并返回 `null`，这一解释不准确；但 mutation 仍然会产生可观察的错误颜色。

结果文件：`eval_results/java/loc_ge_100/ofdrw_specification_restricted_gpt_20261102_buggy/evaluated_results.json`

## 7. Flink

Flink buggy 评测共 33 个目标：16 个 killed、16 个 survived、1 个编译失败。与源码测试评测匹配的 23 个目标中，8 个满足严格检错条件（源码通过且 buggy 版本编译成功、测试失败）；另有 3 个 buggy 侧 killed，但源码侧评测未通过，不能确认是 bug 检出。其余 12 个配对目标中，9 个源码与 buggy 测试均通过，3 个源码测试未通过且 buggy 侧 survived。

| 严格确认检错的函数 | 主要错误类别 | Bug 行为概述 |
|---|---|---|
| `ParquetSplitReaderUtil.createVectorFromConstant` | 类型/存储表示错误 | DATE 常量使用 64 位向量，而内部日期天数要求 32 位表示。 |
| `ParquetSplitReaderUtil.createWritableColumnVector` | 参数角色/顺序错误 | Map 递归构造时 key、value 子类型位置颠倒。 |
| `ResultPartitionFactory.create` | 参数顺序错误 | tiered hybrid partition 创建时 partition 数与 subpartition 数传反。 |
| `JoinDriver.prepare` | 配置/模式错误 | 特定 hash join 路径把 inner join iterator 配成 outer-join 模式。 |
| `CompactingHashTable.resizeHashTable` | 索引/地址计算错误 | resize 重插时按原 bucket 而非 split partner 计算目标位置。 |
| `MutableHashTable.buildTableFromSpilledPartition` | 状态/元数据错误 | 新分区记录了源分区递归层级，而不是当前处理层级。 |
| `MetricStore.add` | 错误标识符/数据源 | 代表 attempt 选择使用 operator name 作为 vertex 标识回退值。 |
| `OperatorStateRestoreOperation.restore` | 状态覆盖错误 | 遇到重复注册名称时替换已有 state，丢失先前恢复或预注册状态。 |

Flink buggy 结果：`eval_results/java/loc_ge_100/flink_buggy/evaluated_results.json`；源码对照：`eval_results/java/loc_ge_100/flink/evaluated_results.json`。

## 8. Undertow

Undertow 与源代码测试配对的 7 个目标中，2 个严格确认检错，5 个 survived；另外 7 个 buggy 目标没有匹配到这套生成测试。

| 严格确认检错的函数 | 主要错误类别 | Bug 行为概述 |
|---|---|---|
| `Http2FrameHeaderParser.handle` | 完成状态/控制流判断错误 | 将尚有 continuation sequence 错当作当前 frame 未完成，即使当前 frame parser 已完成。 |
| `RewriteHandler.handleRequest` | 错误变量/状态来源 | query-string append 处理使用规则的 evaluation input，而不是当前 URL，导致先重写 URL 后无法正确追加原 query。 |

Undertow buggy 结果：`eval_results/java/loc_ge_100/undertow_buggy/evaluated_results.json`；源码对照：`eval_results/java/loc_ge_100/undertow/evaluated_results.json`。

## 9. Survived mutation 的二次复核（原四项目）

对 12 个 survived mutation 进一步结合生成测试的具体断言和目标方法控制流进行复核。这里区分：

- **输入/状态组合缺失**：测试执行了目标方法，但没有构造能激活错误的参数组合。
- **测试 oracle 不足**：错误可能已经影响中间结果，但断言没有验证正确语义，或只做自洽比较。
- **等价/被覆盖 mutation**：错误值在到达可观察输出之前被无条件覆盖，当前实现下无法由测试杀死。

| 项目与函数 | 未检出的直接原因 | 建议的杀死用例 | 复核结论 |
|---|---|---|---|
| TwelveMonkeys `BMPImageReader.read` | 38 个测试覆盖了默认读取、区域、缩放和非法 `sourceBands`，但没有合法且取值不同的 source/destination band 映射。错误行虽被执行，两个 band 配置通常都是 `null`。 | 对 24-bit RGB 设置等长但不同的映射，例如 `sourceBands={0,1,2}`、`destinationBands={2,1,0}`，断言各目标通道。 | 真实 bug；输入组合缺失。 |
| TwelveMonkeys `PCXImageReader.read` | 唯一相关测试只设置 `destinationBands={0}` 并预期参数校验失败，错误的通道复制阶段没有形成可观察结果。 | 对多平面 PCX 同时设置合法、等长且不同的 source/destination band 映射，断言每个输出通道。 | 真实 bug；输入组合缺失。 |
| TwelveMonkeys `TIFFImageReader.getRawImageType` | alpha 测试的 `ExtraSamples` 都只有一个元素，所以 `extraSamples[0]` 与 `extraSamples[length-1]` 是同一个值。 | 构造 `ExtraSamples={ASSOCIATED_ALPHA, UNSPECIFIED}`，断言 `hasAlpha()==true` 且 `isAlphaPremultiplied()==true`。 | 真实 bug；边界数据结构缺失。 |
| TwelveMonkeys `VP8Frame.decode` | 普通资源没有覆盖“segmentation enabled 且 absolute-delta=false”的相对分段模式；另外多项图像断言只检查非零或拿同一错误实现的完整解码结果作参照。 | 使用相对分段量化的 VP8 fixture，并与已知正确像素或各 segment 的预期 Q index 比较。 | 真实 bug；激活输入和独立 oracle 均不足。 |
| Thymeleaf `handleStandaloneElement` | mutation 只在 throttling 开启、只有 `modelBefore`、没有 `modelAfter` 时改变是否入队。现有 before+after 测试关闭 throttling，throttling 集成测试走 replacement 路径。 | throttled 渲染中仅调用 `insertBefore`，以很小 chunk 分段恢复执行，验证输出顺序和处理暂停边界。 | 真实 bug；状态组合缺失。 |
| Thymeleaf `handleOpenElement` | 现有 `insertImmediatelyAfter` 测试传入 `processable=false`；此时正确字段和误用的 `setBodyModelProcessable` 默认值同为 false，错误被相同布尔值掩盖。 | 调用 `insertImmediatelyAfter(model, true)`，让插入模型包含需要处理器执行的事件，并断言处理器确实执行。 | 真实 bug；布尔取值缺失。 |
| Thymeleaf `performLiteralSubstitution` | 虽然达到 100% 行覆盖和 94.34% 分支覆盖，也测试了 `${a{b}}`，但内层 `}` 后紧接外层 `}`，错误设置的 `inNothing=true` 没有被使用。需要在内层闭合与外层闭合之间出现 `|` 或新的表达式选择符才会暴露。 | 增加“嵌套花括号闭合后、外层表达式结束前仍含 pipe/selector”的用例，并断言完整转换字符串。 | 真实 bug；状态转换序列缺失，说明高覆盖率不等于 mutation 能力强。 |
| Parquet `IncrementallyUpdatedFilterPredicateGenerator.run` | source-code-only 测试在错误代码上失败，已检测到该错误。 | 保留该测试作为回归用例，并明确断言 Eq/NotEq 的标量比较结果。 | 已检测。 |
| Parquet `EncryptionPropertiesReader.getFileEncryptionProperties` | 没有同时覆盖 complete-column encryption 与 plaintext footer 的配置组合。 | 同时开启两个配置，断言返回的 `FileEncryptionProperties` 仍保留 complete-column-encryption 标志。 | 真实 bug；配置组合缺失。 |
| Parquet `ParquetMetadataConverter.fromParquetMetadata` | 没有覆盖 Bloom-filter length 存在但 offset 缺失的元数据组合。 | 构造仅设置 Bloom-filter length 的 column metadata，断言转换后 length 仍被保留。 | 真实 bug；元数据边界组合缺失。 |
| OFDRW `NamedColor.rgb` | 测试覆盖正十六进制、`0x`、十进制和非法输入，但没有任何 `-0x...` 输入；方法整体覆盖率也只有 26.90%。 | 断言 `rgb("-0x1a2b3c")` 等于 `Color.decode("-0x1a2b3c")` 的 RGB，即 `{229,212,196}`。 | 真实 bug；输入分区缺失，容易补测。 |
| TwelveMonkeys `JPEGLosslessDecoder.decode` | mutation 改变 `firstValue` 后，该值虽复制到 `pred`，但 `decodeSingle`、`decodeRGB` 或 `decodeAny` 会在真正解码前重新计算并覆盖所有预测值；首像素路径仍使用正确公式。已有 `selection=1, approxLow=1` 测试也通过。 | 在当前控制流下不存在仅靠输入即可杀死的用例；应先删除/重构死赋值，或将该 mutation 标为 equivalent。 | **等价/被覆盖 mutation，不应计入有效分母。** |

因此，修订后的原始执行结果为 23 个中 killed 11 个；若按 mutation testing 的通常做法排除 JPEG 这一等价 mutation，则有效 mutation 为 22 个，mutation score 为 `11/22 = 50%`，剩余有效 survived 为 11 个。

## 10. 综合观察

1. 错误变量、字段或数据源选择是最常见的类型，占 `7/21 = 33.33%`。这类 bug 通常只修改一个标识符，语法正确且比较自然。
2. 合并顺序和覆盖优先级错误最容易被当前测试发现，3 个全部 killed。这类错误的触发输入容易构造，输出也直接可见。
3. 除 JPEG predictor mutation 外，其余 survived bug 都有明确可观察差异；主要缺口包括不同的 source/destination bands、多个 TIFF extra samples、相对分段 VP8、Parquet 加密 metadata、Thymeleaf throttling/processable 状态组合和带符号十六进制颜色。
4. 23 个 bug 实例不等于 23 种独立错误模式。BMP/PCX 的波段选择错误以及 Spring 5/Spring 6 的 model 合并顺序错误都是明显的重复模式。
5. 原四项目的 23 个 bug 实例不等于 23 种独立错误模式。BMP/PCX 的波段选择错误以及 Spring 5/Spring 6 的 model 合并顺序错误都是明显的重复模式。大部分是局部、可编译、可观察的语义错误，但 JPEG predictor mutation 的错误值会被后续逻辑无条件覆盖，应标记为等价 mutation；此外仍存在大范围无意义重写以及 bug 行为解释不准确的问题。

## 11. 数据来源

- `results/loc_ge_100/java/parquet_deepseek_testgen.json`（Parquet source-code-only 生成测试）
- `results/loc_ge_100/java/twelvemonkeys_deepseek_testgen.json`（TwelveMonkeys source-code-only 生成测试）
- `test_results/java/TwelveMonkeys/adver_100/final_results.json`
- `test_results/java/thymeleaf/adver_100/final_results.json`
- `test_results/java/parquet-java/parquet_specification_restricted_gpt_20261102/final_results.json`
- `test_results/java/ofdrw/ofdrw_specification_restricted_gpt_20261102/final_results.json`
- `eval_results/java/loc_ge_100/twelvemonkeys_buggy/`
- `eval_results/java/loc_ge_100/leaf_buggy/`
- `eval_results/java/loc_ge_100/parquet_buggy/`
- `eval_results/java/loc_ge_100/ofdrw_specification_restricted_gpt_20261102_buggy/`
- `eval_results/java/loc_ge_100/flink_buggy/` 与 `eval_results/java/loc_ge_100/flink/`
- `eval_results/java/loc_ge_100/undertow_buggy/` 与 `eval_results/java/loc_ge_100/undertow/`
