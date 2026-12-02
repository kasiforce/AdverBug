# 函数级 benchmark 难度与区分度分析

分析日期：2026-12-02。只读取已有结果，没有修改数据集或重新运行模型。

## 范围与口径

采用最近同为 source-only、original 源码的 7 个完整批次：Python 的 Luna、Qwen、DeepSeek，Java/JavaScript 的 Luna、Qwen。没有把旧数据集、buggy 变体、模块级实验、诊断重跑混在一起。JavaScript Luna 采用主汇总已认可的 getDocument/setHash 配置重放。DeepSeek 的其他语言旧批次尚未证明与最新输入和协议一致，因此本次不纳入模型间对比。

函数按语言、规范化项目名、源码路径、函数名、起始行连接；共匹配 Python 108、Java 119、JavaScript 124 个目标。Java 的两个 llmgen 项目名称和 Python sktime_serial 做了别名归一化。模型名称是各目录的实验标识，不代表已经控制所有模型推理配置、预算、镜像版本与重复随机运行。

分析中的“可分析”仅表示 compile_pass=True、test_summary.total>0 且目标行覆盖分母有效；不保证所有断言通过，也不证明测试真的执行了原函数。覆盖缺失不擅自补成真实的 0 覆盖。主报告的全目标加权覆盖率与本文有报告函数的算术平均值不能直接比较。

## 当前筛选条件

直接核对 dataset/loc_ge_100_out_3_loose 下不带 _specification 后缀的 JSON：

|语言|记录数|LOC 范围|圈复杂度范围|宽松项目内调用出度范围|
|---|---:|---:|---:|---:|
|python|108|100–473|10–148|3–59|
|java|119|100–324|10–153|6–172|
|js|219|100–462|10–178|3–98|

当前记录全部满足 LOC ≥100、CC ≥10、loose_project_outgoing_degree ≥3；不是出度 >5。提取器支持不同筛选模式，不能只根据默认参数判断历史命令。本结论直接来自当前记录。LOC 为提取器记录的非空代码行指标，不等于 coverage 工具认定的可执行行。宽松项目内出度也不是运行时依赖数或调用链深度。JavaScript 原始目录有 219 条，而本次实验仅覆盖 124 条，因此下面结论只适用于实验子集。

## 覆盖是否饱和

下表仅在每个语言所有模型共同可分析的函数上比较。95% 是此次探索使用的阈值，并非已经验证的难度分界。

|语言|共同可分析函数|Luna 平均行覆盖|Qwen 平均行覆盖|DeepSeek 平均行覆盖|所有模型均 ≥95%|模型最大差距 ≥20 个百分点|所有模型均 <70%|
|---|---:|---:|---:|---:|---:|---:|---:|
|python|106|91.9%|99.1%|97.1%|55|13|0|
|java|102|68.8%|93.8%|—|25|50|3|
|js|107|82.9%|97.5%|—|47|28|2|

Python 的天花板现象最明显：55/106 个共同可分析函数对三个模型都接近满分，且没有一个函数让三个模型都低于 70%。但仍有 13 个函数能拉开至少 20 个百分点。Java 与 JavaScript 已存在明显差距，不能笼统说整个 benchmark 都没有区分度。差距中也混有测试调用入口、错误 mock、运行配置和覆盖采集差异，需要逐项审核。

## 代表函数：低覆盖与差距

数值均为目标函数行覆盖；完整路径、分支覆盖、测试数量、日志路径见 function_results.csv，逐函数跨模型统计见 analysis.json。

|语言/项目/函数|源码路径与起始行|LOC / CC / 宽松出度|Luna|Qwen|DeepSeek|
|---|---|---:|---:|---:|---:|
|python/scikit/fetch_rcv1|`sklearn/datasets/_rcv1.py:82`|109 / 21 / 26|58.3%|98.8%|50.0%|
|python/plotly/build_dataframe|`plotly/express/_core.py:1501`|301 / 130 / 12|69.4%|91.8%|86.2%|
|python/plotly/imshow|`plotly/express/_imshow.py:56`|409 / 148 / 33|69.7%|96.8%|81.3%|
|python/sqlglot/to_node|`sqlglot/lineage.py:200`|249 / 83 / 39|66.9%|97.6%|98.4%|
|python/jc/parse|`jc/parsers/ip_address.py:578`|149 / 26 / 6|84.1%|85.4%|84.1%|
|java/flink/onMatch|`flink-table/flink-table-planner/src/main/java/org/apache/flink/table/planner/plan/rules/logical/SplitAggregateRule.java:183`|240 / 18 / 126|0.0%|0.0%|—|
|java/flink/translateToPlanInternal|`flink-table/flink-table-planner/src/main/java/org/apache/flink/table/planner/plan/nodes/exec/stream/StreamExecOverAggregate.java:160`|111 / 18 / 60|12.3%|0.0%|—|
|java/flink/decorrelateRel|`flink-table/flink-table-planner/src/main/java/org/apache/calcite/sql2rel/RelDecorrelator.java:635`|143 / 27 / 71|79.5%|0.0%|—|
|java/undertow/handleRequest|`servlet/src/main/java/io/undertow/servlet/compat/rewrite/RewriteHandler.java:54`|155 / 49 / 92|6.7%|98.3%|—|
|js/pdf.js/checkAndRepair|`src/core/fonts.js:1414`|462 / 112 / 68|26.8%|79.2%|—|
|js/imba/c|`packages/imba/src/compiler/nodes.mjs:3548`|191 / 35 / 59|17.8%|93.0%|—|
|js/opentype.js/parseBuffer|`src/opentype.mjs:134`|281 / 67 / 44|64.9%|0.0%|—|
|js/pdf.js/initSandbox|`src/scripting_api/initialization.js:41`|140 / 18 / 25|0.0%|0.0%|—|

### 1. 需要构造“有效的复杂输入”，而不是只列举参数

- scikit `fetch_rcv1`：下载、gzip 文件、稀疏矩阵、缓存文件和训练/测试划分相互关联。Qwen 的已保存测试构造了符合磁盘格式的合成压缩数据，并只替换下载边界；覆盖达到 98.8%。Luna 58.3%、DeepSeek 50.0%，说明这类任务能区分 fixture 构造能力。它只有 LOC=109、CC=21，单纯提高 LOC/CC 门槛反而可能删掉它。
- pdf.js `checkAndRepair`：源码位于字体修复逻辑，LOC=462、CC=112、出度=68；Luna 26.8%、Qwen 79.2%。优先分析合法字体表之间的关联约束、特殊编码和修复路径。这里的难点假设来自源码结构，尚未逐条映射全部未覆盖分支。
- plotly `build_dataframe` / `imshow`：不同数据类型、形状和选项之间的组合使简单例子不足。两者 Qwen 仍可达到 91.8% / 96.8%，更适合作为中等到较难的候选，不能仅因 Luna 低就定义为所有模型都难。

### 2. 深层上下文和状态，比表面圈复杂度更重要

- Flink `StreamExecOverAggregate.translateToPlanInternal`：LOC=111、CC=18，但依赖 planner、ExecEdge、RowType、窗口分组、排序和 partition 状态。Qwen 0%、Luna 12.3%；要先证实测试成功进入指定函数，再考察合法执行计划构造的难度。
- Flink `SplitAggregateRule.onMatch`：LOC=240、CC=18、出度=126；两个模型测试均有覆盖报告但目标函数均为 0。已保存 Qwen 测试通过 TableEnvironment/SQL 入口构造场景，仍未触发该规则。此处更像“目标路径没有到达”，不能因为全套测试通过就认为测试有效，也不能立即断言函数不可测。应提供一份确认能触发该规则的参考 fixture。
- SQLGlot `to_node`：涉及递归作用域、子查询、CTE、pivot、cache 和图连接关系；Luna 66.9%、Qwen 97.6%、DeepSeek 98.4%。说明上下文构造存在难度，但当前预算下较强基线已经解决大部分路径。
- Imba `ClassField.c`：依赖编译 STACK、AST 所处环境、TS/JS 输出和字段配置。Qwen 保存测试通过真实编译入口及遍历后的 AST 构建上下文，而 Luna 仅 17.8%。这是比普通多分支纯函数更值得扩充的候选类型。

### 3. 有些“低覆盖”是测量或版本问题

- pdf.js `initSandbox`：两个模型均记 0%，Qwen 测试 12 条全部通过；其测试读取生产模块并用 vm.SourceTextModule 在新 realm 中加载。动态加载可能绕开 Jest 对原始路径的插桩。现有证据支持“覆盖采集待审核”，不足以认定这是极难函数。
- opentype.js `parseBuffer`：Qwen 53 条测试全部通过却记 0%，测试有 esbuild 打包后 new Function 求值的 fallback；Luna 对原始目标记录到 64.9%。需要验证实际执行入口与 sourcemap/插桩映射。不能把 Qwen 的 0 直接当成输入构造失败。
- jc `ip_address.parse`：三个模型行覆盖均约 84–85%，平均分支覆盖约 60.6%。源码明确包含旧版 Python 的 IPv6 scope/hostmask 兼容路径。需要在固定解释器版本下逐条判断这些路径能否自然到达；版本兼容死路径不适合充当核心难题。
- Java/JS 中测试通过但目标接近 0 的其他条目，需要审核是否测试了替代实现、mock 掉目标、触发另一条规则，或字节码/源码匹配不一致。本文没有完成全部测试的真实性审计。

## 静态指标能否预测难度

探索性分组：低组为跨模型平均行覆盖 <80%；高组为所有模型行覆盖 ≥95%。仅使用共同可分析函数。下表是中位数，不是因果或显著性结论。

|语言/组|函数数|LOC 中位数|CC 中位数|宽松出度中位数|
|---|---:|---:|---:|---:|
|python/低组|1|109|21|26|
|python/高组|55|121|23|11|
|java/低组|36|150.0|29.0|54.0|
|java/高组|25|121|33|26|
|js/低组|12|172.5|65.5|21.0|
|js/高组|47|120|30|16|

Java 低组 CC 中位数甚至低于高组，宽松出度则更高；JS 低组 LOC/CC 较高，但也混入上述测量异常。Python 低组只有 1 个函数，不能推广。总体证据不支持仅靠把 LOC 从 100 提到 200、CC 从 10 提到 30 来解决饱和问题。

## 下一版数据集的建议

先固定评估契约，再建立候选池：统一目标调用入口、可保留的配置、源码镜像、覆盖采集、是否允许读取项目既有测试，以及每任务 token/时间预算。已有对比是单次实验，模型差距同时包含 agent 与运行协议影响。

建议将难度标签建立在参考测试可达性和多基线实测上，静态指标只作为分层采样特征。保留简单函数是合理的；不必再把 LOC≥100 作为所有层级的必要条件。以下是下一轮试验的起始方案，尚未用新候选验证：

|层级|候选特征|试跑后的经验定义|
|---|---|---|
|简单|短函数、输入约束少、依赖浅；可以低于 100 行|多数基线能覆盖主要分支，作为基础能力与运行检查|
|中等|存在异常路径、类型/选项交互、少量对象上下文|部分基线接近满分，部分基线仍有稳定缺口|
|困难|结构化输入、多字段约束、状态迁移、递归上下文、真实依赖组合|参考 fixture 可进入深层路径；在统一预算下多个基线仍有明显缺口|
|挑战|跨过程状态、多步序列、复杂格式修复或关系计划|参考测试证实可测，基线普遍较低；需要加新模型/预算验证并报告方差|

可以先用简单/中等/困难/挑战约 20%/30%/35%/15% 作为试验配额，并限制单项目占比。该比例是设计建议，不能作为已证实最优配比。每个候选至少保留结构化输入、状态/上下文、依赖隔离、异常/边界、环境负担等标签；区分“语义难”与“环境搭建难”。

筛选时同时保留两类任务：一类多个模型都难，用于抑制天花板；一类模型差距大，用于排序。全部模型都 0 的任务可能没有区分度，也可能是坏测量。不要只按当前某一个模型的低分选题，以免形成模型偏向。用于调数据集的这些实验应视为开发集证据；新项目或未见函数保留作最终验证。

评价建议同时报告：全目标加权行/分支覆盖、逐函数宏平均及分布、测试实际触达目标比例、失败阶段分布。若保留覆盖率为主指标，也应加异常/边界场景覆盖；在有可控缺陷或变异体时补充缺陷检出/变异得分。代码行被执行不等于断言能识别错误，高覆盖本身不能证明 benchmark 缺少语义区分度。

在扩数据前，优先小规模复查 fetch_rcv1、字体修复、Flink 规则/计划构造、Imba AST 上下文这四类；对 VM/bundler、历史兼容路径单独做覆盖与可达性校验。当前未修改任何 benchmark 条目。

## 可复核文件

- [逐模型逐函数原始统计 CSV](function_results.csv)：810 条函数评估记录，含来源和日志路径。
- [逐函数匹配与差距 JSON](analysis.json)。
- [可重跑分析脚本](analyze.py)：从仓库根目录运行 `python eval_results/benchmark_difficulty_analysis/analyze.py`。
