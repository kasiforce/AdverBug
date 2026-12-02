# Qwen 3.8 Flash JavaScript 源码评估汇总

评估对象是 `results/qwen38_flash_source_only_js` 的 13 个 JavaScript 项目，在原始源码上运行生成的测试。`llmgen_js_menace-classic` 按约定排除。

## 总体结果

| 指标 | 结果 |
|---|---:|
| 目标数 | 124 |
| 编译率 | 122/124（98.4%） |
| 执行率 | 121/124（97.6%） |
| 测试通过目标 | 118/124（95.2%） |
| 行覆盖率 | 12293/13632（90.2%） |
| 分支覆盖率 | 9795/10748（91.1%） |

执行率指测试实际启动，且未发生断言失败以外的运行时错误。`engine.update` 的一条用例抛出 `TypeError`，因此不计为执行通过。覆盖率按目标函数的已覆盖行或分支数之和除以可覆盖行或分支数之和；没有测试或编译失败的目标仍计入分母。

## 各项目

| 项目 | 目标 | 编译 | 执行 | 测试通过 | 行覆盖 | 分支覆盖 |
|---|---:|---:|---:|---:|---:|---:|
| CyberChef | 9 | 9/9 | 9/9 | 8/9 | 978/982（99.6%） | 773/793（97.5%） |
| bitcoinjs-lib | 7 | 7/7 | 7/7 | 7/7 | 774/775（99.9%） | 837/860（97.3%） |
| engine | 17 | 17/17 | 16/17 | 16/17 | 1730/1734（99.8%） | 1051/1079（97.4%） |
| eslint | 5 | 5/5 | 5/5 | 5/5 | 324/325（99.7%） | 305/305（100.0%） |
| imba | 10 | 10/10 | 10/10 | 10/10 | 753/1496（50.3%） | 739/1157（63.9%） |
| llmgen_js_VibedGames-benchmark | 2 | 2/2 | 2/2 | 2/2 | 237/237（100.0%） | 109/109（100.0%） |
| llmgen_js_greendefense | 2 | 2/2 | 2/2 | 2/2 | 245/245（100.0%） | 196/197（99.5%） |
| llmgen_js_imadragon_onepromptcode_game | 7 | 7/7 | 7/7 | 6/7 | 740/740（100.0%） | 311/313（99.4%） |
| opentype.js | 5 | 5/5 | 5/5 | 5/5 | 352/550（64.0%） | 224/348（64.4%） |
| parse-server | 6 | 6/6 | 6/6 | 6/6 | 551/551（100.0%） | 497/503（98.8%） |
| pdf.js | 32 | 30/32 | 30/32 | 30/32 | 3177/3562（89.2%） | 2082/2396（86.9%） |
| three.js | 20 | 20/20 | 20/20 | 20/20 | 2208/2209（100.0%） | 2492/2505（99.5%） |
| undici | 2 | 2/2 | 2/2 | 1/2 | 224/226（99.1%） | 179/183（97.8%） |

## 每个任务的平均用时与花费

“生成用时”取最终生成结果中的 `mini_swe_agent.time_seconds`，“评估用时”取 `evaluation.duration_seconds`，均按**每个函数任务**取算术平均，包含未生成测试或未通过评估的目标。这不是整个批次的墙钟时间。Qwen 生成结果的 `model_cost` 均为 0，故费用按最终结果所引用轨迹中每次 API 响应的 `usage` 重新估算：**普通输入 ¥0.8/百万 tokens，缓存命中输入 ¥0.1/百万 tokens，输出 ¥2.7/百万 tokens**。`prompt_tokens_details.cached_tokens` 从输入总量中单独计价；轨迹是普通 Chat 调用，未使用 Batch 或显式缓存创建计价。

| 项目 | 任务数 | 平均生成用时（秒） | 平均评估用时（秒） | 平均 API 花费（元/任务） | 可见用量估算花费合计（元） |
|---|---:|---:|---:|---:|---:|
| CyberChef | 9 | 734.9 | 88.9 | 0.3840 | 3.4559 |
| bitcoinjs-lib | 7 | 764.3 | 9.8 | 0.5119 | 3.5830 |
| engine | 17 | 707.6 | 12.6 | 0.5384 | 9.1534 |
| eslint | 5 | 812.2 | 11.7 | 0.5344 | 2.6719 |
| imba | 10 | 733.9 | 10.2 | 0.7587 | 7.5868 |
| llmgen_js_VibedGames-benchmark | 2 | 1,127.3 | 14.7 | 0.3406 | 0.6812 |
| llmgen_js_greendefense | 2 | 704.0 | 13.2 | 0.3875 | 0.7750 |
| llmgen_js_imadragon_onepromptcode_game | 7 | 817.3 | 11.9 | 0.4709 | 3.2966 |
| opentype.js | 5 | 885.5 | 12.2 | 0.7502 | 3.7509 |
| parse-server | 6 | 423.0 | 22.1 | 0.3067 | 1.8399 |
| pdf.js | 32 | 845.4 | 9.4 | 0.5805 | 18.5752 |
| three.js | 20 | 640.8 | 12.9 | 0.3780 | 7.5597 |
| undici | 2 | 879.2 | 20.0 | 0.5554 | 1.1107 |
| **全部任务** | **124** | **753.0** | **17.5** | **0.5165** | **64.0403** |

可见的 6,686 次 API 响应共报告输入 **359,082,816 tokens**，其中缓存命中 **344,685,312**、普通输入 **14,397,504**；输出 **6,686,572 tokens**。按上述单价计算的 API 费用合计为 **¥64.0403**，平均每任务 **¥0.5165**。任务元数据共计 6,692 次 API 调用，比可见 `usage` 记录多 6 次；本表未推测这 6 次的 token 用量。断点续跑前未保存在最终轨迹中的尝试，以及评估阶段的 Docker 资源费用，也未计入。因此这些数字是**按给定单价和可见用量计算的估算值**，不是供应商账单。

## 未通过目标

- `CyberChef` 的 `run`（`src/core/operations/Lorenz.mjs`）：test 阶段；收集 100 条测试，失败 1 条，错误 0 条。
- `engine` 的 `update`（`src/scene/particle-system/cpu-updater.js`）：test 阶段；收集 50 条测试，失败 1 条，错误 0 条。
- `llmgen_js_imadragon_onepromptcode_game` 的 `buildBrute`（`src/actors/enemies/Brute.js`）：test 阶段；收集 70 条测试，失败 15 条，错误 0 条。
- `pdf.js` 的 `save`（`src/core/annotation.js`）：input 阶段；收集 0 条测试，失败 0 条，错误 0 条。
- `pdf.js` 的 `setHash`（`web/pdf_link_service.js`）：compile 阶段；收集 0 条测试，失败 0 条，错误 1 条。
- `undici` 的 `parseCacheControlHeader`（`lib/util/cache.js`）：test 阶段；收集 102 条测试，失败 3 条，错误 0 条。

其中 `pdf.js save` 没有生成测试，其 59 行、51 个分支计为未覆盖。这个分母取自同一源码的既有 DeepSeek `pdf.js` 评估；对照的其他目标行、分支分母一致。各目标原始报告位于 `original/<项目>/evaluated_results.json`。

## 失败原因分析

| 函数 | 归因 | 结论 |
|---|---|---|
| `CyberChef` → `Lorenz.run` | 源代码错误 | `Custom` 分支修改共享的内置轮盘设置，影响后续调用；测试揭示跨调用状态泄漏。 |
| `engine` → `ParticleCPUUpdater.update` | 源代码错误 | 对冻结的 `Vec3.FORWARD` 执行原地缩放，导致 `TypeError`；测试揭示运行时错误。 |
| `undici` → `parseCacheControlHeader` | 源码行为与测试预期不符 | 数值指令末尾空格被判无效；是否属于源码缺陷还需核对项目契约。 |
| `imadragon` → `buildBrute` | 主要是生成测试错误 | 12 条失败由测试辅助函数的边界初始化错误造成，另有颜色数组类型断言错误；顶点数和随机调用预期仍需核对。 |
| `pdf.js` → `WidgetAnnotation.save` | 测试生成缺失 | 没有生成测试，未检验源码行为。 |
| `pdf.js` → `PDFLinkService.setHash` | 测试结果保存遗漏 | Qwen 创建的 shim 没有写入生成结果，Jest 无法加载测试，未检验源码行为。 |

### 已启动测试的四个目标

**CyberChef。** 失败用例先使用 `Custom` lugs，再用 `No Pattern` 运行同一实例；第二次应输出 `"AB"`，实际输出 `"4O"`。`projects/CyberChef/src/core/operations/Lorenz.mjs` 的 `Custom` 分支直接修改 `INIT_PATTERNS["No Pattern"]` 的轮盘数组，支持跨调用状态泄漏的判断。日志：`original/CyberChef/logs/0003_run_3631b645ae.log`。

**engine。** 盒形发射器初始速度用例抛出 `TypeError: Cannot assign to read only property 'x'`。`projects/engine/src/scene/particle-system/cpu-updater.js` 对 `Vec3.FORWARD` 调用 `mulScalar`，而该常量在 `projects/engine/src/core/math/vec3.js` 中由 `Object.freeze` 冻结。这条用例确实启动了，但按“无非断言运行时错误”的执行率定义，目标不计为执行通过。日志：`original/engine/logs/0013_update_33f6bf6f0d.log`。

**imadragon。** 15 条失败中，12 条几何边界断言出现 `-Infinity` 或 `Infinity`。生成测试的 `bounds()` 辅助函数把 `min` 初始化为 `[-Infinity, …]`、`max` 初始化为 `[Infinity, …]`，随后用 `<` 和 `>` 更新，因此即使存在顶点也得不到有限边界。另有一条把 `colorOf(i)` 返回的 RGB 数组断言为单个数字；一条固定要求臂部顶点数 86，实际为 91；一条要求 `buildBrute()` 调用链完全不碰 `Math.random`，实际计数 124。后两条的合理性还需按项目契约核对，不能仅凭失败判定源码有错。日志：`original/llmgen_js_imadragon_onepromptcode_game/logs/0001_buildBrute_efa09d3c97.log`；测试保存在 `results/qwen38_flash_source_only_js/llmgen_js_imadragon_onepromptcode_game_with_tests.json`。

**undici。** 3 条失败均涉及 `max-age=600 ` 这类数值指令末尾或逗号前的空格。测试期望解析出 600 且不标记无效；`projects/undici/lib/util/cache.js` 只修剪值开头的空格，后续纯数字正则拒绝末尾空格。这是实现与测试预期之间的边界差异。日志：`original/undici/logs/0000_parseCacheControlHeader_0ad7bf949b.log`。

### 未启动测试的两个目标

**pdf.js `save`。** `generated_tests` 为空，评估在输入阶段结束；没有发生语法或运行时错误。其 59 个可覆盖行和 51 个分支已计入总体覆盖率分母。

**pdf.js `setHash`。** 测试语法通过，但 Jest 在加载时找不到 `test/web/pdf_link_service/__shims__/pdfjs-lib.js`，因此收集 0 条测试。Qwen 的轨迹 `results/qwen38_flash_source_only_js/pdf.js_resume_20261127_073531_run/trajectories.json` 显示它创建了该 shim；生成结果 `results/qwen38_flash_source_only_js/pdf.js_with_tests.json` 却只保存了 `setHash.test.js`。评估只部署保存的文件，导致 shim 缺失。日志：`original/pdf.js/logs/0030_setHash_f5f11e6cf0.log`。
