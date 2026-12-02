# gpt-6-luna JavaScript 源代码测试评估汇总

本报告对应 `results/agicto_gpt-6-luna_js_source_only/` 中 13 个项目、124 个目标的生成测试，在**原始源码**上使用 `eval/eval_js.py` 评估。按约定未运行 `menace-classic`。主指标已用 `agent_config_replay/` 中 `getDocument`、`setHash` 的重评结果替换对应原始结果；仅重放 agent 自己使用的 Jest 配置，生成测试原文未修改。配置来源和日志见 [重评报告](agent_config_replay/summary.md)。逐项目原始汇总见 `original/<项目>/summary.json`，逐目标结果和日志分别见同目录的 `evaluated_results.json`、`logs/`。

## 总体结果

| 采用重评后的评估结果 | 目标数 |
|---|---:|
| 测试全部通过 | 92 |
| 测试已运行但未通过 | 16 |
| 测试套件加载或收集失败 | 14 |
| Jest 未找到测试 | 2 |
| **合计** | **124** |

任务比率以全部 **124 个目标**为分母。“编译/加载通过”沿用评估器的 `compile_pass` 字段；JavaScript 的失败可能发生在 Jest 加载模块或收集测试时，不能一律理解为源码语法编译失败。“测试已收集”指测试报告中至少有 1 条测试用例。

| 指标 | 数量 | 比率 |
|---|---:|---:|
| mini-swe-agent 成功提交 | 124 / 124 | 100.00% |
| 生成测试编译/加载通过 | 110 / 124 | 88.71% |
| 测试已收集并运行 | 108 / 124 | 87.10% |
| 测试全部通过 | 92 / 124 | 74.19% |

目标函数覆盖率按各目标的可覆盖行数、分支数加权汇总。未收集测试或加载失败的目标，本次覆盖数按 0 计；**分母仍包含这些目标**。

| 覆盖率 | 本次覆盖 / 可覆盖 | 比率 |
|---|---:|---:|
| 目标函数行覆盖率 | 9,071 / 13,632 | 66.54% |
| 目标函数分支覆盖率 | 6,413 / 10,748 | 59.67% |

122 个目标的分母直接来自本次评估的 `coverage.target_function`。undici 的 2 个目标均显示 `No tests found`，本次没有匹配到目标函数的覆盖记录；其分母采用[同一 Docker 镜像下 Qwen 评估的逐目标结果](../qwen3_8_flash_source_only_20261201/original/undici/evaluated_results.json)中的相同 `instance_id`：`parseCacheControlHeader` 为 108 行、85 分支，`run` 为 118 行、98 分支。这里只借用可覆盖总数，**不借用 Qwen 的覆盖数**；本次两目标的覆盖数均为 0。

### 各项目评估结果

“收集”指至少收集到一条测试；行、分支列为采用结果的“覆盖/可覆盖”，包含上述两项配置重放重评。

| 项目 | 目标 | 编译/加载 | 收集 | 全通过 | 函数行 | 函数分支 |
|---|---:|---:|---:|---:|---:|---:|
| CyberChef | 9 | 9 | 9 | 8 | 685/982 | 535/793 |
| bitcoinjs-lib | 7 | 7 | 7 | 6 | 714/775 | 713/860 |
| engine | 17 | 16 | 16 | 8 | 1,289/1,734 | 630/1,079 |
| eslint | 5 | 5 | 5 | 4 | 260/325 | 254/305 |
| imba | 10 | 5 | 5 | 5 | 348/1,496 | 327/1,157 |
| llmgen_js_VibedGames-benchmark | 2 | 2 | 2 | 2 | 234/237 | 102/109 |
| llmgen_js_greendefense | 2 | 2 | 2 | 2 | 191/245 | 135/197 |
| llmgen_js_imadragon_onepromptcode_game | 7 | 7 | 7 | 7 | 716/740 | 246/313 |
| opentype.js | 5 | 5 | 5 | 3 | 433/550 | 233/348 |
| parse-server | 6 | 6 | 6 | 5 | 367/551 | 304/503 |
| pdf.js | 32 | 24 | 24 | 24 | 1,995/3,562 | 1,237/2,396 |
| three.js | 20 | 20 | 20 | 18 | 1,839/2,209 | 1,697/2,505 |
| undici | 2 | 2 | 0 | 0 | 0/226 | 0/183 |
| **合计** | **124** | **110** | **108** | **92** | **9,071/13,632** | **6,413/10,748** |

## 每个任务的平均用时与花费

“生成用时”取各生成结果的 `mini_swe_agent.time_seconds`，“评估用时”取 `evaluation.duration_seconds`；两者均为**每个函数任务的耗时均值**，不是整个批次的墙钟时间。评估平均用时保留原始批次记录，不包含后续重评。API 花费取 `mini_swe_agent.model_cost`，该字段由 LiteLLM 以美元估算，再按运行配置的固定汇率 **1 美元 = 6.6527 元**换算。该配置按输入 **￥0.63/百万 tokens**、输出 **￥3.15/百万 tokens**计价。

| 项目 | 任务数 | 平均生成用时（秒） | 平均评估用时（秒） | 平均 API 花费（元/任务） | 记录的 API 花费合计（元） |
|---|---:|---:|---:|---:|---:|
| CyberChef | 9 | 592.6 | 23.6 | 0.0396 | 0.3563 |
| bitcoinjs-lib | 7 | 346.9 | 4.6 | 0.0525 | 0.3678 |
| engine | 17 | 296.7 | 6.7 | 0.0538 | 0.9144 |
| eslint | 5 | 218.1 | 9.4 | 0.0763 | 0.3816 |
| imba | 10 | 335.9 | 7.4 | 0.0660 | 0.6596 |
| llmgen_js_VibedGames-benchmark | 2 | 271.7 | 7.3 | 0.0680 | 0.1360 |
| llmgen_js_greendefense | 2 | 338.9 | 7.5 | 0.0863 | 0.1726 |
| llmgen_js_imadragon_onepromptcode_game | 7 | 415.7 | 5.7 | 0.0442 | 0.3097 |
| opentype.js | 5 | 208.4 | 10.3 | 0.0545 | 0.2726 |
| parse-server | 6 | 299.7 | 14.7 | 0.0505 | 0.3031 |
| pdf.js | 32 | 267.6 | 6.1 | 0.0622 | 1.9917 |
| three.js | 20 | 255.9 | 6.8 | 0.0516 | 1.0314 |
| undici | 2 | 257.0 | 5.2 | 0.0460 | 0.0921 |
| **全部任务** | **124** | **309.8** | **8.3** | **0.0564** | **6.9888** |

生成记录中的美元费用合计为 **$1.0505**。平均与合计仅统计**最终保存的 124 条生成记录**；批次曾中断并重试，先前未保存在最终记录中的尝试可能产生额外费用，因此 ￥6.9888 不是供应商账单的精确总额。评估阶段没有模型 API 花费计入此表；Docker 计算资源费用也未计入。

## 未通过目标

下表列出 16 个已经收集测试、但未全部通过的目标。Jest 的 `failures` 既可能是断言差异，也可能是测试代码抛出的异常；不能仅凭该计数判定生产源码有缺陷。每一行均可在对应项目的 `evaluated_results.json` 中按目标名与源文件查到日志路径。

| 项目 | 目标函数（源文件） | 已收集测试 | 失败测试 |
|---|---|---:|---:|
| eslint | `execute` (`lib/cli.js`) | 14 | 1 |
| opentype.js | `parseCFFTable` (`src/tables/cff.mjs`) | 5 | 1 |
| opentype.js | `makeCmapTable` (`src/tables/cmap.mjs`) | 5 | 2 |
| parse-server | `handleParseHeaders` (`src/middlewares.js`) | 15 | 1 |
| bitcoinjs-lib | `hashForWitnessV1` (`src/cjs/transaction.cjs`) | 8 | 2 |
| CyberChef | `run` (`src/core/operations/ParseUNIXFilePermissions.mjs`) | 16 | 1 |
| engine | `frameUpdate` (`src/extras/effects/lens-flare/lens-flare-effect.js`) | 7 | 1 |
| engine | `initializeComponentData` (`src/framework/components/element/system.js`) | 7 | 7 |
| engine | `onEnable` (`src/framework/components/particle-system/component.js`) | 6 | 2 |
| engine | `dispatch` (`src/scene/gsplat-unified/gsplat-projector.js`) | 5 | 5 |
| engine | `render` (`src/scene/lighting/world-clusters-debug.js`) | 5 | 1 |
| engine | `update` (`src/scene/particle-system/cpu-updater.js`) | 4 | 1 |
| engine | `rebuild` (`src/scene/particle-system/particle-emitter.js`) | 7 | 1 |
| engine | `cullShadowCastersOmni` (`src/scene/renderer/shadow-renderer.js`) | 6 | 1 |
| three.js | `bind` (`src/animation/PropertyBinding.js`) | 18 | 18 |
| three.js | `setup` (`src/nodes/accessors/MaterialNode.js`) | 27 | 26 |

采用上述两项重评后，另外 16 个目标没有收集到测试：

- undici 的 `parseCacheControlHeader`、`run` 均显示 `No tests found`，属于测试发现问题。
- imba 有 5 个目标在套件加载时显示 `SyntaxError: Cannot use import statement outside a module`，涉及 `inflate`、`head` 和 3 个 `js` 目标。
- engine 的 `open` 在套件加载时显示 `unstable_mockModule` 未传入 mock factory。
- pdf.js 仍有 8 个目标在套件加载阶段失败：7 个显示 `Cannot redefine property: Symbol($$jest-matchers-object)`，另 1 个为 `scrollPageIntoView`，涉及 `pdfjs-lib` 模块无法加载。`getDocument`、`setHash` 已通过重放 agent 的原始运行配置恢复，分别为 2/2、17/17 测试通过。

已收集但失败的目标中，engine 的多个目标及 three.js 的两个目标出现 `ReferenceError: jest is not defined`；这些兼容性错误按原样计入模型生成测试的评估结果，不人工修改生成测试。其余断言差异也需要对照项目行为约定复核。本报告记录的是测试结果，不把生成测试或评估环境问题直接归为生产源码缺陷。


评测约束：模型生成的测试代码、导入、mock、断言及保存的配置均按原样评估。此前人工修改测试得到的诊断结果已作废并删除，不纳入模型指标。上表使用原样生成测试；其中两项采用 agent 配置重放的重评结果，其余 122 项保留原始结果。
