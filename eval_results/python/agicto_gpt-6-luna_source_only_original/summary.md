# gpt-6-luna Python 源代码测试评估汇总

评估对象为 `results/agicto_gpt-6-luna_python_source_only/` 中的 108 个 Python 目标函数，在**原始项目源码**上运行 mini-swe-agent 生成的测试。10 个项目均已完成。逐项目结果见 `original/<项目>/summary.json`，逐目标结果与日志分别见同目录的 `evaluated_results.json`、`logs/`；机器可读的总计见 `summary.json`。

## 总体结果

| 原始评估结果 | 目标数 |
|---|---:|
| 测试全部通过 | 97 |
| 测试已收集但未全部通过 | 9 |
| 测试收集失败 | 1 |
| 测试被跳过，未收集到用例 | 1 |
| **合计** | **108** |

下表的任务比率均以 **108 个目标**为分母。`compile_pass` 表示评估器的测试收集阶段通过；“测试已收集”指报告中至少有 1 条用例，**不等同于没有非断言运行时错误**，因此不能直接与 Qwen 报告中更严格的“执行率”比较。108 个目标的 mini-swe-agent 生成状态均为 `Submitted`。

| 指标 | 数量 | 比率 |
|---|---:|---:|
| 生成测试成功提交 | 108 / 108 | 100.0% |
| 测试收集阶段通过 | 107 / 108 | 99.1% |
| 实际收集到测试用例 | 106 / 108 | 98.1% |
| 测试全部通过 | 97 / 108 | 89.8% |

目标函数覆盖率按各函数的可覆盖行数、分支数**加权汇总**；收集失败或没有运行测试的目标，本次覆盖数按 0 计。

| 覆盖率 | 本次覆盖 / 可覆盖 | 比率 |
|---|---:|---:|
| 目标函数行覆盖率 | 7,982 / 9,090 | 87.81% |
| 目标函数分支覆盖率 | 3,735 / 4,556 | 81.98% |

106 个目标的分母直接来自本次评估的 `coverage.target_function`。math-papers 中两个没有本次覆盖报告的目标，使用[同一源码镜像、同一 `instance_id` 的 Qwen 逐目标结果](../qwen3_8_flash_source_only_20261130/original/llmgen_py_math-papers/evaluated_results.json)补足分母：`navier_stokes_energy_evolution` 为 **66 行、14 分支**；`api_collatz_orbit` 为 **76 行、18 分支**。这里只借用可覆盖总数，**不借用 Qwen 的覆盖数**；这两个目标本次均按 0 覆盖。因此该表包含全部 108 个目标，与 Qwen 报告使用相同的 9,090 行、4,556 分支分母。

### 各项目结果

“收集”指至少收集到一条测试；行、分支列为“本次覆盖/可覆盖”。

| 项目 | 目标 | 收集阶段通过 | 收集 | 全通过 | 函数行 | 函数分支 |
|---|---:|---:|---:|---:|---:|---:|
| darts | 6 | 6 | 6 | 6 | 297/319（93.1%） | 160/180（88.9%） |
| dowhy | 6 | 6 | 6 | 6 | 317/363（87.3%） | 122/144（84.7%） |
| jc | 14 | 14 | 14 | 14 | 1,468/1,583（92.7%） | 558/644（86.6%） |
| llmgen_pdf_commenter | 1 | 1 | 1 | 0 | 76/78（97.4%） | 33/38（86.8%） |
| llmgen_py_math-papers | 10 | 9 | 8 | 7 | 711/854（83.3%） | 221/256（86.3%） |
| plotly | 12 | 12 | 12 | 12 | 1,143/1,440（79.4%） | 668/924（72.3%） |
| scikit | 43 | 43 | 43 | 42 | 2,948/3,254（90.6%） | 1,415/1,662（85.1%） |
| sktime | 14 | 14 | 14 | 8 | 916/1,052（87.1%） | 505/620（81.5%） |
| sqlglot | 1 | 1 | 1 | 1 | 83/124（66.9%） | 49/84（58.3%） |
| textual | 1 | 1 | 1 | 1 | 23/23（100.0%） | 4/4（100.0%） |
| **合计** | **108** | **107** | **106** | **97** | **7,982/9,090** | **3,735/4,556** |

## 每个任务的平均用时与花费

“生成用时”取最终生成结果的 `mini_swe_agent.time_seconds`，“评估用时”取 `evaluation.duration_seconds`；两者均为**每个函数任务的耗时均值**，不是整个批次的墙钟时间。API 花费取 `mini_swe_agent.model_cost`，该字段由 LiteLLM 以美元估算，再按运行配置的固定汇率 **1 美元 = 6.6527 元**换算。该配置按输入 **￥0.63/百万 tokens**、输出 **￥3.15/百万 tokens**计价。

| 项目 | 任务数 | 平均生成用时（秒） | 平均评估用时（秒） | 平均 API 花费（元/任务） | 记录的 API 花费合计（元） |
|---|---:|---:|---:|---:|---:|
| darts | 6 | 179.2 | 18.1 | 0.0500 | 0.3002 |
| dowhy | 6 | 193.0 | 24.6 | 0.0502 | 0.3011 |
| jc | 14 | 110.6 | 9.9 | 0.0281 | 0.3928 |
| llmgen_pdf_commenter | 1 | 114.9 | 20.7 | 0.0223 | 0.0223 |
| llmgen_py_math-papers | 10 | 145.4 | 13.8 | 0.0389 | 0.3886 |
| plotly | 12 | 233.1 | 14.3 | 0.0580 | 0.6963 |
| scikit | 43 | 142.9 | 19.2 | 0.0412 | 1.7724 |
| sktime | 14 | 192.4 | 17.8 | 0.0423 | 0.5919 |
| sqlglot | 1 | 166.3 | 15.1 | 0.0409 | 0.0409 |
| textual | 1 | 269.3 | 11.3 | 0.0727 | 0.0727 |
| **全部任务** | **108** | **161.3** | **16.9** | **0.0424** | **4.5792** |

最终生成记录中的美元费用合计为 **$0.6883**。这只统计**最终保存的 108 条生成记录**：plotly、scikit 此前各有一次格式错误并重试，先前未保存在最终结果中的尝试可能产生额外费用。因此 ￥4.5792 是记录值的估算，不能当作供应商账单的精确金额；评估阶段的 Docker 资源费用也未计入。

## 未通过目标与日志归因

下表只写现有日志能直接证明的现象。测试预期与原始源码不一致，并不能单独证明源码有缺陷；需要结合项目契约或独立参考测试复核。

| 项目与目标 | 阶段 | 日志所示现象 | 当前判断 |
|---|---|---|---|
| [pdf-commenter `LLMService.stream_chat`](original/llmgen_pdf_commenter/logs/0000_stream_chat_576d99fda1.log) | 测试 | 11 条用例中，`test_empty_stream_raises_provider_unavailable_error` 失败 1 条 | 空流行为预期待核实 |
| [math-papers `galois_group_polynomial`](original/llmgen_py_math-papers/logs/0001_galois_group_polynomial_bb29de968e.log) | 测试 | 23 条用例中，三次多项式有理根/判别式参数用例失败 1 条 | 分类预期待核实 |
| [math-papers `navier_stokes_energy_evolution`](original/llmgen_py_math-papers/logs/0003_navier_stokes_energy_evolution_182f465a7b.log) | 收集 | 生成测试模块在 pytest 收集阶段报错，未收集到用例；当前简化日志未保存完整异常链 | 生成测试或测试环境问题，未检验目标逻辑 |
| [math-papers `api_collatz_orbit`](original/llmgen_py_math-papers/logs/0009_api_collatz_orbit_f5cddc0319.log) | 跳过 | 测试模块被跳过，报告为 `1 skipped`、`no tests collected` | 未检验目标逻辑 |
| [scikit `LogisticRegressionCV.fit`](original/scikit/logs/0026_fit_b5a5d17511.log) | 测试 | 13 条用例中，非法 `l1_ratios` 的错误预期用例抛出 `TypeError`，失败 1 条 | 与 Qwen 报告中的同一边界行为一致；源代码异常格式化问题有独立证据 |
| [sktime `set_classifier`](original/sktime/logs/0000_set_classifier_6d5ea918ae.log) | 测试 | 63 条用例中，`ProximityStump` 配置用例失败 1 条 | 预期待核实 |
| [sktime `load_from_tsfile_to_dataframe`](original/sktime/logs/0003_load_from_tsfile_to_dataframe_de4521f414.log) | 测试 | 16 条用例中，未列出的类值是否应拒绝的用例失败 1 条 | 预期待核实 |
| [sktime `TinyTimeMixerForPrediction.forward`](original/sktime/logs/0005_forward_ddf22fdc9d.log) | 测试 | 11 条用例中，返回元组和预测长度/通道筛选用例失败 2 条 | 预期待核实 |
| [sktime `MIRAAttention.forward`](original/sktime/logs/0007_forward_686925e0e6.log) | 测试 | 12 条用例中，旋转位置编码、mask、cache 等用例失败 6 条 | 预期待核实 |
| [sktime `MIRAModel.forward`](original/sktime/logs/0008_forward_e22dce0907.log) | 测试 | 9 条用例中，默认输出、嵌入、cache 等用例失败 7 条 | 预期待核实 |
| [sktime `SundialForPrediction.forward`](original/sktime/logs/0010_forward_5dddaa4727.log) | 测试 | 14 条用例中，预测 horizon 和返回元组用例失败 2 条 | 预期待核实 |

这次评估的 11 个未通过目标包含 **9 个已运行但未全部通过、1 个测试收集失败、1 个测试模块跳过**。保留失败用例及原始日志后，才能进一步区分生成测试预期、环境问题与源码行为。报告没有把这些差异自动计为源码缺陷。
