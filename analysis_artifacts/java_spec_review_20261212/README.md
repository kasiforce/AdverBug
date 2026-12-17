# Java specification 源码审查

直接阅读 `projects/` 下对应 Java 仓库的 73 个目标函数，并追查相关辅助方法；本次审查未调用模型 API，也未启动 AdverBug。

73 个目标函数均与数据集代码一致；14 个函数的 spec 已修正，其余 59 个未发现明确矛盾。修订只改 specification 字段，原版完整备份见 `original_specifications/`。

| 项目 | 核对函数 | 修订函数 |
|---|---:|---:|
| flink | 18 | 4 |
| ofdrw | 3 | 0 |
| parquet | 5 | 1 |
| TwelveMonkeys | 17 | 3 |
| undertow | 21 | 5 |
| leaf | 9 | 1 |

## 已确认的问题

### 1. parquet — org.apache.parquet.hadoop.ColumnChunkPageReadStore.ColumnChunkPageReader.readPage()

类型：`incorrect`。pageIndex++ 保存旧值到 currentPageIndex，AAD 使用旧索引或该旧索引对应的 offsetIndex 页序号。

- [源码 ColumnChunkPageReadStore.java:121](/data/home/cjy/Adver_bug/projects/parquet-java/parquet-hadoop/src/main/java/org/apache/parquet/hadoop/ColumnChunkPageReadStore.java:121)
- [源码 ColumnChunkPageReadStore.java:140](/data/home/cjy/Adver_bug/projects/parquet-java/parquet-hadoop/src/main/java/org/apache/parquet/hadoop/ColumnChunkPageReadStore.java:140)

修改前：

> using the page ordinal for the incremented page index.

修改后：

> using getPageOrdinal(currentPageIndex), where currentPageIndex is the value of pageIndex before its post-increment. Without an offset index, this ordinal is currentPageIndex; otherwise it is offsetIndex.getPageOrdinal(currentPageIndex).

### 2. leaf — org.thymeleaf.standard.StandardDialect.createStandardProcessorsSet(final String dialectPrefix)

类型：`incorrect`。HTML 部分有四组 ATTR_NAMES 循环，不是两组；原 spec 的 Postconditions 已列出四组，与摘要自相矛盾。

- [源码 StandardDialect.java:468](/data/home/cjy/Adver_bug/projects/thymeleaf/lib/thymeleaf/src/main/java/org/thymeleaf/standard/StandardDialect.java:468)
- [源码 StandardDialect.java:483](/data/home/cjy/Adver_bug/projects/thymeleaf/lib/thymeleaf/src/main/java/org/thymeleaf/standard/StandardDialect.java:483)

修改前：

> two HTML processor groups also add processors

修改后：

> four HTML processor groups also add processors

### 3. flink — org.apache.flink.runtime.io.network.api.serialization.EventSerializer.fromSerializedEvent(ByteBuffer buffer, ClassLoader classLoader)

类型：`incorrect`。DataInputDeserializer 对可访问数组的缓冲区只记录独立游标；对 direct/read-only 缓冲区会复制剩余字节并推进原缓冲区至 limit。不能笼统描述为随解码逐字节推进。classLoader 也可能经 announcement 递归使用。

- [源码 EventSerializer.java:231](/data/home/cjy/Adver_bug/projects/flink/flink-runtime/src/main/java/org/apache/flink/runtime/io/network/api/serialization/EventSerializer.java:231)
- [源码 EventSerializer.java:245](/data/home/cjy/Adver_bug/projects/flink/flink-runtime/src/main/java/org/apache/flink/runtime/io/network/api/serialization/EventSerializer.java:245)
- [源码 DataInputDeserializer.java:68](/data/home/cjy/Adver_bug/projects/flink/flink-core/src/main/java/org/apache/flink/core/memory/DataInputDeserializer.java:68)

修改前：

> Used to load the event class when the type is `OTHER_EVENT`; otherwise it is not used by this method’s branches.

修改后：

> Used to load the event class for `OTHER_EVENT`, and passed to recursive decoding for `ANNOUNCEMENT_EVENT`; the other branches do not use it.

### 4. flink — org.apache.flink.datastream.impl.extension.window.operators.TwoInputNonBroadcastWindowProcessOperator.processElement2(StreamRecord<IN2> element)

类型：`incorrect`。合并窗口时使用三个不同角色：原始 window 用于 collector 时间戳及窗口函数上下文；actualWindow 用于迟到判断、trigger、emit、cleanup；状态 namespace 使用映射得到的 stateWindow。原 spec 将这些都说成代表窗口。

- [源码 TwoInputNonBroadcastWindowProcessOperator.java:514](/data/home/cjy/Adver_bug/projects/flink/flink-datastream/src/main/java/org/apache/flink/datastream/impl/extension/window/operators/TwoInputNonBroadcastWindowProcessOperator.java:514)
- [源码 TwoInputNonBroadcastWindowProcessOperator.java:521](/data/home/cjy/Adver_bug/projects/flink/flink-datastream/src/main/java/org/apache/flink/datastream/impl/extension/window/operators/TwoInputNonBroadcastWindowProcessOperator.java:521)

修改前：

> With a merging assigner, these per-window operations use the representative window returned by `mergingWindows.addWindow`; the state namespace is obtained from that window’s state-window mapping. After iterating assigned windows, the method calls `mergingWindows.persist()`.

修改后：

> With a merging assigner, lateness checks, trigger context, emission, and cleanup timers use actualWindow returned by mergingWindows.addWindow. The right-state namespace uses stateWindow obtained from the mapping for actualWindow. In contrast, collector.setTimestamp(window.maxTimestamp()) and windowFunctionContext.setWindow(window) use the original assigned window, not actualWindow. After iterating assigned windows, the method calls mergingWindows.persist().

### 5. flink — org.apache.flink.table.planner.plan.nodes.exec.common.CommonExecTableSourceScan.translateToPlanInternal(
            PlannerBase planner, ExecNodeConfig config)

类型：`material_omission`。SourceProvider 分支同样执行 metadata.fill；原 spec 的 metadata 分支枚举漏掉这一类。

- [源码 CommonExecTableSourceScan.java:173](/data/home/cjy/Adver_bug/projects/flink/flink-table/flink-table-planner/src/main/java/org/apache/flink/table/planner/plan/nodes/exec/common/CommonExecTableSourceScan.java:173)

修改前：

> Metadata is filled for the source-function and input-format branches.

修改后：

> Metadata is filled for the source-function, input-format, and SourceProvider branches.

### 6. flink — org.apache.calcite.sql.validate.SqlValidatorImpl.ExtendedExpander.visit(SqlIdentifier id)

类型：`incorrect`。HAVING 检查只要求 group 项为 SqlIdentifier，不要求 isSimple；限定名也按最后一段参与匹配。

- [源码 SqlValidatorImpl.java:7797](/data/home/cjy/Adver_bug/projects/flink/flink-table/flink-table-planner/src/main/java/org/apache/calcite/sql/validate/SqlValidatorImpl.java:7797)

修改前：

> when the identifier matches a simple identifier in the select’s group list

修改后：

> when its simple name matches the last name component of a SqlIdentifier in the select’s group list (including qualified identifiers)

### 7. undertow — io.undertow.protocols.http2.HpackDecoder.decode(ByteBuffer buffer, boolean moreData)

类型：`incorrect`。never-indexed 分支 headerName == null 时显式 buffer.position(originalPos)，且不受 moreData 取值影响。

- [源码 HpackDecoder.java:155](/data/home/cjy/Adver_bug/projects/undertow/core/src/main/java/io/undertow/protocols/http2/HpackDecoder.java:155)

修改前：

> an incomplete never-indexed name instead returns without restoring that position.

修改后：

> an incomplete never-indexed name restores the position to originalPos and returns regardless of moreData.

### 8. undertow — io.undertow.util.FlexBase64.Decoder.decode(ByteBuffer source, ByteBuffer target)

类型：`material_omission`。decode 调用本文件 nextByte(..., false)，会因非法字符或 padding 抛 IOException。原 Exception 只列 target == null，漏掉关键输入校验。

- [源码 FlexBase64.java:1009](/data/home/cjy/Adver_bug/projects/undertow/core/src/main/java/io/undertow/util/FlexBase64.java:1009)
- [源码 FlexBase64.java:1066](/data/home/cjy/Adver_bug/projects/undertow/core/src/main/java/io/undertow/util/FlexBase64.java:1066)
- [源码 FlexBase64.java:1137](/data/home/cjy/Adver_bug/projects/undertow/core/src/main/java/io/undertow/util/FlexBase64.java:1137)

修改前：

> Exception:
- `IllegalStateException` is thrown immediately if `target == null`.

修改后：

> Exception:
- `IllegalStateException` is thrown immediately if `target == null`.
- If target is non-null and execution reaches nextByte(..., false) in the decoding loop, IOException propagates when last == MARK and the next byte is not =; when an = byte is reached with last != MARK and state other than 2 or 3; or when a non-padding, non-whitespace byte is outside the accepted decoding table. Earlier loop exits can prevent a byte from being checked. The later drain helper catches its own IOException and does not propagate it. An escaping loop IOException occurs before the final assignments to this.last, this.state, and this.lastPos, although source/target positions and output may already have changed.

### 9. undertow — io.undertow.conduits.InflatingStreamSourceConduit.read(ByteBuffer dst)

类型：`material_omission`。已有 uncompressed 缓冲区时直接返回 Buffers.copy 结果，即使 dst 无空间导致复制 0 字节，也会返回 0。原 Returns 仅描述正复制量。

- [源码 InflatingStreamSourceConduit.java:126](/data/home/cjy/Adver_bug/projects/undertow/core/src/main/java/io/undertow/conduits/InflatingStreamSourceConduit.java:126)

修改前：

> Returns the number of bytes copied to `dst` when an existing or newly inflated buffer is copied and the copy count is positive.

修改后：

> When an uncompressed buffer exists on entry after the shutdown check, returns Buffers.copy(dst, uncompressed.getBuffer()) directly, including zero when no byte can be copied. For a newly inflated buffer, returns the copy count only when it is positive; otherwise processing continues through the loop.

### 10. undertow — io.undertow.server.protocol.ajp.AjpReadListener.handleEvent(final StreamSourceChannel channel)

类型：`incorrect`。SSLSessionInfo 设置在 connection 上；source/destination address 才设置在 exchange 上。

- [源码 AjpReadListener.java:217](/data/home/cjy/Adver_bug/projects/undertow/core/src/main/java/io/undertow/server/protocol/ajp/AjpReadListener.java:217)

修改前：

> It sets the exchange’s SSL session information and source and destination addresses from the parse state;

修改后：

> It sets the connection’s SSL session information and the exchange’s source and destination addresses from the parse state;

### 11. undertow — io.undertow.server.Connectors.setExchangeRequestPath(final HttpServerExchange exchange, final String encodedPath, final String charset, boolean decode, boolean decodeQueryString, final boolean decodeSlashFlag, StringBuilder decodeBuffer, int maxParameters)

类型：`material_omission`。URLUtils 的公共查询/路径解析器会在参数计数超限时抛 ParameterLimitException；且先添加参数再检查计数，失败并非原子回滚。

- [源码 Connectors.java:484](/data/home/cjy/Adver_bug/projects/undertow/core/src/main/java/io/undertow/server/Connectors.java:484)
- [源码 Connectors.java:502](/data/home/cjy/Adver_bug/projects/undertow/core/src/main/java/io/undertow/server/Connectors.java:502)
- [源码 URLUtils.java:252](/data/home/cjy/Adver_bug/projects/undertow/core/src/main/java/io/undertow/util/URLUtils.java:252)

修改前：

> Exception:
- `BadRequestException` is thrown when scanning reaches a character for which `isRequestTargetChar((byte) c)` is false and `ALLOW_UNESCAPED_CHARACTERS_IN_URL` is disabled.

修改后：

> Exception:
- `BadRequestException` is thrown when scanning reaches a character for which `isRequestTargetChar((byte) c)` is false and `ALLOW_UNESCAPED_CHARACTERS_IN_URL` is disabled.
- ParameterLimitException propagates when execution reaches URLUtils.parseQueryString at ? or URLUtils.parsePathParams at ; and that individual parser invocation increments its parameter count above maxParameters. The count is local to each parser call, not a single aggregate over the entire path and query. The helper adds a parameter before checking the incremented count, so earlier exchange updates and added parameters are not rolled back when this exception occurs.

### 12. TwelveMonkeys — com.twelvemonkeys.imageio.plugins.tiff.TIFFImageMetadata.getStandardDimensionNode()

类型：`clarification`。72 是默认分辨率，xSizeValue/ySizeValue 是倒数 1/72；原句“uses 72”不够准确。保留源码中 Y 计算也以 xResTag 是否存在作为判断的实际行为。

- [源码 TIFFImageMetadata.java:710](/data/home/cjy/Adver_bug/projects/TwelveMonkeys/imageio/imageio-tiff/src/main/java/com/twelvemonkeys/imageio/plugins/tiff/TIFFImageMetadata.java:710)

修改前：

> `xSizeValue` uses 72 when the X-resolution entry is absent, and `ySizeValue` also uses 72 when that entry is absent, otherwise it uses the Y-resolution entry.

修改后：

> `xSizeValue` is 1 / 72.0 when the X-resolution entry is absent, otherwise 1 / ((Number) xResTag.getValue()).doubleValue(). `ySizeValue` also tests whether the X-resolution entry is absent: if so it is 1 / 72.0; otherwise it is 1 / ((Number) yResTag.getValue()).doubleValue(). This is the implemented asymmetric guard, not an independent missing-Y fallback.

### 13. TwelveMonkeys — com.twelvemonkeys.imageio.plugins.tiff.TIFFImageReader.main(final String[] args)

类型：`incorrect`。getDefaultReadParam 和 SVG base URI 设置位于 image 循环之前，每个文件执行一次；仅 render size 在每张 image 迭代更新。

- [源码 TIFFImageReader.java:2870](/data/home/cjy/Adver_bug/projects/TwelveMonkeys/imageio/imageio-tiff/src/main/java/com/twelvemonkeys/imageio/plugins/tiff/TIFFImageReader.java:2870)

修改前：

> For each reported image, obtains the default read parameter; if it can set a source render size, sets one based on the image aspect ratio and a 512-pixel maximum dimension. If the parameter’s class name is exactly `com.twelvemonkeys.imageio.plugins.svg.SVGReadParam`, invokes its `setBaseURI` method with the file’s absolute URI.

修改后：

> Before the image loop, obtains one default read parameter for the selected reader and reuses that parameter for all reported images of the file. If its class name is exactly com.twelvemonkeys.imageio.plugins.svg.SVGReadParam, sets its base URI once to the file’s absolute URI. For each image, if the parameter can set a source render size, updates that size using the image aspect ratio and a 512-pixel maximum dimension.

### 14. TwelveMonkeys — com.twelvemonkeys.lang.StringUtil.deepToString(Object pObject, boolean pForceDeep, int pDepth)

类型：`incorrect`。非数组深度格式分支始终枚举 getter；自定义 toString 与 getter 信息可同时出现。数组分支不枚举 getter。getter 调用成功后后续递归/格式化仍可能抛异常，前缀不回滚。

- [源码 StringUtil.java:1655](/data/home/cjy/Adver_bug/projects/TwelveMonkeys/common/common-lang/src/main/java/com/twelvemonkeys/lang/StringUtil.java:1655)
- [源码 StringUtil.java:1697](/data/home/cjy/Adver_bug/projects/TwelveMonkeys/common/common-lang/src/main/java/com/twelvemonkeys/lang/StringUtil.java:1697)

修改前：

> plus either its `toString()` value (when it is not considered an identity `toString()`) or values from qualifying getters that complete invocation without an exception caught by the method.

修改后：

> plus its toString() value when it is not considered an identity toString(), and values from qualifying getters whose invocation and formatting complete normally. A custom toString and getter properties are both included when pForceDeep is true; they are not alternatives.

## 校验与限制

已检查全部 73 条记录与原函数一一对应、所有非 specification 字段保持不变、七章节完整且顺序正确，并更新文件摘要。逐函数核对状态与完整逐项差异见 `review.json`。

这是静态源码审查，没有执行全部输入空间的运行时验证；“未发现明确矛盾”不等于形式化证明。对外部库、动态实现、并发竞态的所有行为不作穷尽性保证。不能把未枚举的普通运行时异常直接理解为“不可能发生”。
