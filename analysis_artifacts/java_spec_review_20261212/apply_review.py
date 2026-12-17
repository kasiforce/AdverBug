"""Apply expert source-review corrections; never calls a model API."""

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'dataset/lloc50_cross_language/missing_bug_code_java_20261212'
AUDIT = Path(__file__).resolve().parent
BACKUP = AUDIT / 'original_specifications'
BACKUP.mkdir(exist_ok=True)
PROJECTS = ['flink', 'ofdrw', 'parquet', 'TwelveMonkeys', 'undertow', 'leaf']
records = {}
for project in PROJECTS:
    path = BASE / f'{project}_specification.json'
    backup = BACKUP / path.name
    if not backup.exists():
        backup.write_bytes(path.read_bytes())
    records[project] = json.loads(backup.read_text())

findings = []


def fix(project, index, category, explanation, evidence, replacements):
    entry = records[project][index]
    changes = []
    for before, after in replacements:
        assert entry['specification'].count(before) == 1, (project, index, before)
        entry['specification'] = entry['specification'].replace(before, after)
        changes.append({'before': before, 'after': after})
    findings.append(dict(project=project, index=index, method_key=entry['method_key'],
        full_class_name=entry['full_class_name'], category=category,
        explanation=explanation, evidence=evidence, changes=changes))


fix('parquet', 4, 'incorrect',
    'pageIndex++ 保存旧值到 currentPageIndex，AAD 使用旧索引或该旧索引对应的 offsetIndex 页序号。',
    [('parquet-java/parquet-hadoop/src/main/java/org/apache/parquet/hadoop/ColumnChunkPageReadStore.java', 121),
     ('parquet-java/parquet-hadoop/src/main/java/org/apache/parquet/hadoop/ColumnChunkPageReadStore.java', 140)],
    [('using the page ordinal for the incremented page index.',
      'using getPageOrdinal(currentPageIndex), where currentPageIndex is the value of pageIndex before its post-increment. Without an offset index, this ordinal is currentPageIndex; otherwise it is offsetIndex.getPageOrdinal(currentPageIndex).')])

fix('leaf', 0, 'incorrect',
    'HTML 部分有四组 ATTR_NAMES 循环，不是两组；原 spec 的 Postconditions 已列出四组，与摘要自相矛盾。',
    [('thymeleaf/lib/thymeleaf/src/main/java/org/thymeleaf/standard/StandardDialect.java', 468),
     ('thymeleaf/lib/thymeleaf/src/main/java/org/thymeleaf/standard/StandardDialect.java', 483)],
    [('two HTML processor groups also add processors', 'four HTML processor groups also add processors')])

fix('flink', 6, 'incorrect',
    'DataInputDeserializer 对可访问数组的缓冲区只记录独立游标；对 direct/read-only 缓冲区会复制剩余字节并推进原缓冲区至 limit。不能笼统描述为随解码逐字节推进。classLoader 也可能经 announcement 递归使用。',
    [('flink/flink-runtime/src/main/java/org/apache/flink/runtime/io/network/api/serialization/EventSerializer.java', 231),
     ('flink/flink-runtime/src/main/java/org/apache/flink/runtime/io/network/api/serialization/EventSerializer.java', 245),
     ('flink/flink-core/src/main/java/org/apache/flink/core/memory/DataInputDeserializer.java', 68)],
    [('Used to load the event class when the type is `OTHER_EVENT`; otherwise it is not used by this method’s branches.',
      'Used to load the event class for `OTHER_EVENT`, and passed to recursive decoding for `ANNOUNCEMENT_EVENT`; the other branches do not use it.'),
     ('After the initial length check passes, the buffer position advances as bytes are read; the method does not restore the position.',
      'After the initial length check passes, reading the event tag advances the buffer position by four bytes. Branches that read directly from buffer advance it by those reads, including recursive announcement decoding. In GENERALIZED_WATERMARK_EVENT and OTHER_EVENT, DataInputDeserializer uses an independent position over an accessible backing array, so payload decoding does not further advance the original array-backed buffer. For direct or read-only buffers without an accessible array, its constructor copies all remaining bytes and advances the original buffer to its limit before decoding the payload. The original buffer position is not restored.')])

fix('flink', 14, 'incorrect',
    '合并窗口时使用三个不同角色：原始 window 用于 collector 时间戳及窗口函数上下文；actualWindow 用于迟到判断、trigger、emit、cleanup；状态 namespace 使用映射得到的 stateWindow。原 spec 将这些都说成代表窗口。',
    [('flink/flink-datastream/src/main/java/org/apache/flink/datastream/impl/extension/window/operators/TwoInputNonBroadcastWindowProcessOperator.java', 514),
     ('flink/flink-datastream/src/main/java/org/apache/flink/datastream/impl/extension/window/operators/TwoInputNonBroadcastWindowProcessOperator.java', 521)],
    [('With a merging assigner, these per-window operations use the representative window returned by `mergingWindows.addWindow`; the state namespace is obtained from that window’s state-window mapping. After iterating assigned windows, the method calls `mergingWindows.persist()`.',
      'With a merging assigner, lateness checks, trigger context, emission, and cleanup timers use actualWindow returned by mergingWindows.addWindow. The right-state namespace uses stateWindow obtained from the mapping for actualWindow. In contrast, collector.setTimestamp(window.maxTimestamp()) and windowFunctionContext.setWindow(window) use the original assigned window, not actualWindow. After iterating assigned windows, the method calls mergingWindows.persist().')])

fix('flink', 12, 'material_omission',
    'SourceProvider 分支同样执行 metadata.fill；原 spec 的 metadata 分支枚举漏掉这一类。',
    [('flink/flink-table/flink-table-planner/src/main/java/org/apache/flink/table/planner/plan/nodes/exec/common/CommonExecTableSourceScan.java', 173)],
    [('Metadata is filled for the source-function and input-format branches.',
      'Metadata is filled for the source-function, input-format, and SourceProvider branches.')])

fix('flink', 17, 'incorrect',
    'HAVING 检查只要求 group 项为 SqlIdentifier，不要求 isSimple；限定名也按最后一段参与匹配。',
    [('flink/flink-table/flink-table-planner/src/main/java/org/apache/calcite/sql/validate/SqlValidatorImpl.java', 7797)],
    [('when the identifier matches a simple identifier in the select’s group list',
      'when its simple name matches the last name component of a SqlIdentifier in the select’s group list (including qualified identifiers)')])

fix('undertow', 3, 'incorrect',
    'never-indexed 分支 headerName == null 时显式 buffer.position(originalPos)，且不受 moreData 取值影响。',
    [('undertow/core/src/main/java/io/undertow/protocols/http2/HpackDecoder.java', 155)],
    [('an incomplete never-indexed name instead returns without restoring that position.',
      'an incomplete never-indexed name restores the position to originalPos and returns regardless of moreData.')])

fix('undertow', 4, 'material_omission',
    'decode 调用本文件 nextByte(..., false)，会因非法字符或 padding 抛 IOException。原 Exception 只列 target == null，漏掉关键输入校验。',
    [('undertow/core/src/main/java/io/undertow/util/FlexBase64.java', 1009),
     ('undertow/core/src/main/java/io/undertow/util/FlexBase64.java', 1066),
     ('undertow/core/src/main/java/io/undertow/util/FlexBase64.java', 1137)],
    [('Exception:\n- `IllegalStateException` is thrown immediately if `target == null`.',
      'Exception:\n- `IllegalStateException` is thrown immediately if `target == null`.\n- If target is non-null and execution reaches nextByte(..., false) in the decoding loop, IOException propagates when last == MARK and the next byte is not =; when an = byte is reached with last != MARK and state other than 2 or 3; or when a non-padding, non-whitespace byte is outside the accepted decoding table. Earlier loop exits can prevent a byte from being checked. The later drain helper catches its own IOException and does not propagate it. An escaping loop IOException occurs before the final assignments to this.last, this.state, and this.lastPos, although source/target positions and output may already have changed.')])

fix('undertow', 10, 'material_omission',
    '已有 uncompressed 缓冲区时直接返回 Buffers.copy 结果，即使 dst 无空间导致复制 0 字节，也会返回 0。原 Returns 仅描述正复制量。',
    [('undertow/core/src/main/java/io/undertow/conduits/InflatingStreamSourceConduit.java', 126)],
    [('Returns the number of bytes copied to `dst` when an existing or newly inflated buffer is copied and the copy count is positive.',
      'When an uncompressed buffer exists on entry after the shutdown check, returns Buffers.copy(dst, uncompressed.getBuffer()) directly, including zero when no byte can be copied. For a newly inflated buffer, returns the copy count only when it is positive; otherwise processing continues through the loop.')])

fix('undertow', 19, 'incorrect',
    'SSLSessionInfo 设置在 connection 上；source/destination address 才设置在 exchange 上。',
    [('undertow/core/src/main/java/io/undertow/server/protocol/ajp/AjpReadListener.java', 217)],
    [('It sets the exchange’s SSL session information and source and destination addresses from the parse state;',
      'It sets the connection’s SSL session information and the exchange’s source and destination addresses from the parse state;')])

fix('undertow', 20, 'material_omission',
    'URLUtils 的公共查询/路径解析器会在参数计数超限时抛 ParameterLimitException；且先添加参数再检查计数，失败并非原子回滚。',
    [('undertow/core/src/main/java/io/undertow/server/Connectors.java', 484),
     ('undertow/core/src/main/java/io/undertow/server/Connectors.java', 502),
     ('undertow/core/src/main/java/io/undertow/util/URLUtils.java', 252)],
    [('Exception:\n- `BadRequestException` is thrown when scanning reaches a character for which `isRequestTargetChar((byte) c)` is false and `ALLOW_UNESCAPED_CHARACTERS_IN_URL` is disabled.',
      'Exception:\n- `BadRequestException` is thrown when scanning reaches a character for which `isRequestTargetChar((byte) c)` is false and `ALLOW_UNESCAPED_CHARACTERS_IN_URL` is disabled.\n- ParameterLimitException propagates when execution reaches URLUtils.parseQueryString at ? or URLUtils.parsePathParams at ; and that individual parser invocation increments its parameter count above maxParameters. The count is local to each parser call, not a single aggregate over the entire path and query. The helper adds a parameter before checking the incremented count, so earlier exchange updates and added parameters are not rolled back when this exception occurs.')])

fix('TwelveMonkeys', 3, 'clarification',
    '72 是默认分辨率，xSizeValue/ySizeValue 是倒数 1/72；原句“uses 72”不够准确。保留源码中 Y 计算也以 xResTag 是否存在作为判断的实际行为。',
    [('TwelveMonkeys/imageio/imageio-tiff/src/main/java/com/twelvemonkeys/imageio/plugins/tiff/TIFFImageMetadata.java', 710)],
    [('`xSizeValue` uses 72 when the X-resolution entry is absent, and `ySizeValue` also uses 72 when that entry is absent, otherwise it uses the Y-resolution entry.',
      '`xSizeValue` is 1 / 72.0 when the X-resolution entry is absent, otherwise 1 / ((Number) xResTag.getValue()).doubleValue(). `ySizeValue` also tests whether the X-resolution entry is absent: if so it is 1 / 72.0; otherwise it is 1 / ((Number) yResTag.getValue()).doubleValue(). This is the implemented asymmetric guard, not an independent missing-Y fallback.')])

fix('TwelveMonkeys', 13, 'incorrect',
    'getDefaultReadParam 和 SVG base URI 设置位于 image 循环之前，每个文件执行一次；仅 render size 在每张 image 迭代更新。',
    [('TwelveMonkeys/imageio/imageio-tiff/src/main/java/com/twelvemonkeys/imageio/plugins/tiff/TIFFImageReader.java', 2870)],
    [('For each reported image, obtains the default read parameter; if it can set a source render size, sets one based on the image aspect ratio and a 512-pixel maximum dimension. If the parameter’s class name is exactly `com.twelvemonkeys.imageio.plugins.svg.SVGReadParam`, invokes its `setBaseURI` method with the file’s absolute URI.',
      'Before the image loop, obtains one default read parameter for the selected reader and reuses that parameter for all reported images of the file. If its class name is exactly com.twelvemonkeys.imageio.plugins.svg.SVGReadParam, sets its base URI once to the file’s absolute URI. For each image, if the parameter can set a source render size, updates that size using the image aspect ratio and a 512-pixel maximum dimension.')])

fix('TwelveMonkeys', 15, 'incorrect',
    '非数组深度格式分支始终枚举 getter；自定义 toString 与 getter 信息可同时出现。数组分支不枚举 getter。getter 调用成功后后续递归/格式化仍可能抛异常，前缀不回滚。',
    [('TwelveMonkeys/common/common-lang/src/main/java/com/twelvemonkeys/lang/StringUtil.java', 1655),
     ('TwelveMonkeys/common/common-lang/src/main/java/com/twelvemonkeys/lang/StringUtil.java', 1697)],
    [('plus either its `toString()` value (when it is not considered an identity `toString()`) or values from qualifying getters that complete invocation without an exception caught by the method.',
      'plus its toString() value when it is not considered an identity toString(), and values from qualifying getters whose invocation and formatting complete normally. A custom toString and getter properties are both included when pForceDeep is true; they are not alternatives.'),
     ('For non-null inputs that proceed to formatting, the method invokes public, zero-argument, non-void methods',
      'For non-null, non-array inputs that proceed to formatting, the method invokes public, zero-argument, non-void methods'),
     ('the method catches `Exception` from the invocation block and continues without appending that getter’s property value.',
      'the method catches Exception from the invocation/formatting block and continues. If invocation succeeds but subsequent recursive formatting or value.toString() throws, an already-appended property name and equals sign are not removed; invocation failures occur before that prefix is appended.')])

coverage = []
validation = []
for project, entries in records.items():
    original = json.loads((BACKUP / f'{project}_specification.json').read_text())
    inputs = json.loads((BASE / f'{project}.json').read_text())
    assert len(inputs) == len(entries)
    repo = ROOT / 'projects' / {'parquet':'parquet-java','leaf':'thymeleaf'}.get(project,project)
    changed = {f['index'] for f in findings if f['project'] == project}
    for index, (before, entry, target) in enumerate(zip(original, entries, inputs)):
        assert {k:v for k,v in before.items() if k != 'specification'} == {k:v for k,v in entry.items() if k != 'specification'}
        assert all(entry[k] == v for k,v in target.items())
        source = (repo / entry['src_file']).read_text()
        assert re.sub(r'\s+', '', target['code']) in re.sub(r'\s+', '', source)
        headers = re.findall(r'^(Functional Description|Args|Returns|Preconditions|Postconditions|Invariants|Exception):\s*$', entry['specification'], re.M)
        assert headers == ['Functional Description','Args','Returns','Preconditions','Postconditions','Invariants','Exception']
        coverage.append(dict(project=project,index=index,name=entry['name'],
            method_key=entry['method_key'],src_file=entry['src_file'],
            result='corrected' if index in changed else 'no_clear_contradiction_found',
            source_matches_dataset=True))
    path = BASE / f'{project}_specification.json'
    path.write_text(json.dumps(entries,ensure_ascii=False,indent=2)+'\n')
    validation.append(dict(project=project,count=len(entries),corrected=len(changed),
        file=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))

assert len(coverage) == 73 and len(findings) == 14
report = dict(method='Direct expert reading of projects/ source; no external model API or subagents',
    total_reviewed=73,corrected_functions=14,no_clear_contradiction_found=59,
    scope='Static source review, including relevant helper implementations. No runtime test execution; not a proof of exhaustive semantic equivalence.',
    findings=findings,coverage=coverage)
(AUDIT/'review.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
(BASE/'specification_validation.json').write_text(json.dumps(dict(total=73,
    original_fields_preserved=True,all_status_ok=True,seven_sections_in_order=True,
    semantic_review_report=str((AUDIT/'review.json').relative_to(ROOT)),files=validation),ensure_ascii=False,indent=2)+'\n')

lines = ['# Java specification 源码审查', '',
    '直接阅读 `projects/` 下对应 Java 仓库的 73 个目标函数，并追查相关辅助方法；本次审查未调用模型 API，也未启动 AdverBug。', '',
    '73 个目标函数均与数据集代码一致；14 个函数的 spec 已修正，其余 59 个未发现明确矛盾。修订只改 specification 字段，原版完整备份见 `original_specifications/`。', '',
    '| 项目 | 核对函数 | 修订函数 |', '|---|---:|---:|']
for item in validation:
    lines.append(f'| {item["project"]} | {item["count"]} | {item["corrected"]} |')
lines += ['', '## 已确认的问题', '']
for i, item in enumerate(findings,1):
    lines += [f'### {i}. {item["project"]} — {item["full_class_name"]}.{item["method_key"]}', '',
        f'类型：`{item["category"]}`。{item["explanation"]}', '']
    for path,line in item['evidence']:
        lines.append(f'- [源码 {Path(path).name}:{line}]({ROOT / "projects" / path}:{line})')
    lines += ['', '修改前：', '', '> '+item['changes'][0]['before'], '', '修改后：', '', '> '+item['changes'][0]['after'], '']
lines += ['## 校验与限制', '',
    '已检查全部 73 条记录与原函数一一对应、所有非 specification 字段保持不变、七章节完整且顺序正确，并更新文件摘要。逐函数核对状态与完整逐项差异见 `review.json`。', '',
    '这是静态源码审查，没有执行全部输入空间的运行时验证；“未发现明确矛盾”不等于形式化证明。对外部库、动态实现、并发竞态的所有行为不作穷尽性保证。不能把未枚举的普通运行时异常直接理解为“不可能发生”。']
(AUDIT/'README.md').write_text('\n'.join(lines)+'\n')
print(json.dumps(dict(reviewed=73,corrected=14,files=validation),ensure_ascii=False,indent=2))
