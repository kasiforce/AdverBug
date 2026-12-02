# Qwen 3.8 Flash Python 源码评估汇总

评估对象为 `results/qwen38_flash_source_only_python` 中的 108 个 Python 目标函数，在原始项目源码上运行生成的测试。sktime 使用单进程重评结果，覆盖率按目标函数统计。

## 总体结果

| 指标 | 结果 | 说明 |
|---|---:|---|
| 目标数 | 108 | 10 个项目 |
| 编译率 | 108/108（100%） | 测试可收集 |
| 执行率 | 103/108（95.4%） | 测试已启动且没有非断言运行时错误；5 个失败目标均抛出运行时异常 |
| 测试通过目标 | 103/108（95.4%） | 目标的测试全部通过 |
| 行覆盖率 | 8968/9090（98.7%） | 汇总各目标函数的覆盖行数与可覆盖行数 |
| 分支覆盖率 | 4410/4556（96.8%） | 汇总各目标函数的覆盖分支数与可覆盖分支数 |

## 各项目

| 项目 | 目标数 | 编译 | 执行 | 测试通过目标 | 行覆盖 | 分支覆盖 |
|---|---:|---:|---:|---:|---:|---:|
| darts | 6 | 6/6 | 6/6 | 6/6 | 319/319（100%） | 178/180（98.9%） |
| dowhy | 6 | 6/6 | 6/6 | 6/6 | 362/363（99.7%） | 138/144（95.8%） |
| jc | 14 | 14/14 | 13/14 | 13/14 | 1558/1583（98.4%） | 620/644（96.3%） |
| llmgen_pdf_commenter | 1 | 1/1 | 1/1 | 1/1 | 78/78（100%） | 38/38（100%） |
| llmgen_py_math-papers | 10 | 10/10 | 10/10 | 10/10 | 850/854（99.5%） | 250/256（97.7%） |
| plotly | 12 | 12/12 | 11/12 | 11/12 | 1400/1440（97.2%） | 879/924（95.1%） |
| scikit | 43 | 43/43 | 40/43 | 40/43 | 3228/3254（99.2%） | 1630/1662（98.1%） |
| sktime | 14 | 14/14 | 14/14 | 14/14 | 1029/1052（97.8%） | 593/620（95.6%） |
| sqlglot | 1 | 1/1 | 1/1 | 1/1 | 121/124（97.6%） | 80/84（95.2%） |
| textual | 1 | 1/1 | 1/1 | 1/1 | 23/23（100%） | 4/4（100%） |

## 每个任务的平均用时与花费

“生成用时”取最终生成结果中的 `mini_swe_agent.time_seconds`，“评估用时”取 `evaluation.duration_seconds`，均按**每个函数任务**取算术平均，包含未通过评估的目标；不是整个批次的墙钟时间。sktime 的评估用时取本报告采用的 `original/sktime_serial` 重评结果。Qwen 生成结果的 `model_cost` 均为 0，故费用按最终结果所引用轨迹中每次 API 响应的 `usage` 重新估算：**普通输入 ¥0.8/百万 tokens，缓存命中输入 ¥0.1/百万 tokens，输出 ¥2.7/百万 tokens**。`prompt_tokens_details.cached_tokens` 从输入总量中单独计价；轨迹是普通 Chat 调用，未使用 Batch 或显式缓存创建计价。

| 项目 | 任务数 | 平均生成用时（秒） | 平均评估用时（秒） | 平均 API 花费（元/任务） | 可见用量估算花费合计（元） |
|---|---:|---:|---:|---:|---:|
| darts | 6 | 874.3 | 52.5 | 0.6820 | 4.0919 |
| dowhy | 6 | 749.8 | 55.9 | 0.5236 | 3.1414 |
| jc | 14 | 519.6 | 22.7 | 0.3175 | 4.4449 |
| llmgen_pdf_commenter | 1 | 405.7 | 102.1 | 0.1378 | 0.1378 |
| llmgen_py_math-papers | 10 | 653.4 | 58.8 | 0.2793 | 2.7932 |
| plotly | 12 | 656.0 | 34.1 | 0.4821 | 5.7855 |
| scikit | 43 | 823.7 | 61.3 | 0.5604 | 24.0972 |
| sktime | 14 | 879.9 | 13.9 | 0.4805 | 6.7265 |
| sqlglot | 1 | 759.4 | 30.2 | 0.6450 | 0.6450 |
| textual | 1 | 590.7 | 17.4 | 0.3576 | 0.3576 |
| **全部任务** | **108** | **749.2** | **45.8** | **0.4835** | **52.2212** |

可见的 5,606 次 API 响应共报告输入 **294,376,393 tokens**，其中缓存命中 **283,142,912**、普通输入 **11,233,481**；输出 **5,525,960 tokens**。按上述单价计算的 API 费用合计为 **¥52.2212**，平均每任务 **¥0.4835**。任务元数据共计 5,607 次 API 调用，比可见 `usage` 记录多 1 次；本表未推测这次调用的用量。断点续跑前未保存在最终轨迹中的尝试，以及评估阶段的 Docker 资源费用，也未计入。这些数字是**按给定单价和可见用量计算的估算值**，不是供应商账单。

## 未通过目标

5 个目标的失败用例均实际运行并收集到覆盖率，但抛出了非断言运行时异常：

- `jc.parse`
- `plotly.make_trace_kwargs`
- `scikit.CalibratedClassifierCV.fit`
- `scikit.LogisticRegressionCV.fit`
- `scikit.PolynomialFeatures.transform`

## 逐函数失败原因与归因

| 函数 | 失败现象 | 归因 |
|---|---|---|
| `jc.parsers.rsync.parse` | 小写 `l` 的符号链接输入触发 `KeyError` | 源码映射缺少小写 `l`；测试揭示源码边界缺陷 |
| `plotly.express._core.make_trace_kwargs` | `color_discrete_map="identity"` 在 Pie 分支触发字符串 `.copy()` 的 `AttributeError` | 源码没有处理文档允许的特殊值；测试揭示源码缺陷 |
| `CalibratedClassifierCV.fit` | `temperature` 方法对非默认索引的 pandas Series 使用 `y[0]`，触发 `KeyError: 0` | 源码把标签索引当作位置索引；测试揭示源码边界缺陷 |
| `LogisticRegressionCV.fit` | 多个越界的 `l1_ratios` 触发错误消息格式化的 `TypeError`，而测试期望 `ValueError` | 源码在抛出预期异常前先格式化失败；测试揭示源码缺陷 |
| `PolynomialFeatures.transform` | 零输出特征配置的稀疏输入触发 `IndexError`，测试期望 `(n_samples, 0)` 稀疏矩阵 | 源码稀疏分支未处理零列；属可能的源码边界缺陷，预期行为仍需按项目契约确认 |

**jc。** 解析正则接受小写 `l` 作为文件类型，文档也列出 `symlink`，但 `projects/jc/jc/parsers/rsync.py` 的 `file_type` 查找表只定义大写 `L`。失败用例位于 `original/jc/logs/0009_parse_58dd1c809d.log`，该目标 92/93 条测试通过。

**plotly。** `projects/plotly.py/plotly/express/_doc.py` 允许 `color_discrete_map="identity"`；`projects/plotly.py/plotly/express/_core.py` 的分区图分支直接对该字符串调用 `.copy()`。公开的 `px.pie()` 调用也能复现同一错误。日志：`original/plotly/logs/0002_make_trace_kwargs_338b111b42.log`，92/93 条通过。

**scikit 校准。** `projects/scikit-learn/sklearn/calibration.py` 的 `temperature` 分支用 `y[0]` 探测首个标签；对字符串索引的 pandas Series，这是按标签而非位置取值。日志：`original/scikit/logs/0000_fit_800fd1b1f1.log`，66/67 条通过。

**scikit 逻辑回归。** `projects/scikit-learn/sklearn/linear_model/_logistic.py` 构造错误消息时执行 `"...%r" % l1_ratios`；当 `l1_ratios` 有多个元素时先抛 `TypeError: not all arguments converted during string formatting`。日志：`original/scikit/logs/0026_fit_b5a5d17511.log`，76/77 条通过。

**scikit 多项式特征。** `projects/scikit-learn/sklearn/preprocessing/_polynomial.py` 对产生零个输出特征的输入，密集路径可返回空输出；稀疏且次数大于 3 的路径抛 `IndexError: index 0 is out of bounds for axis 1 with size 0`。这支持稀疏边界处理不一致的判断，但零列输出是否属于正式契约仍需确认。日志：`original/scikit/logs/0039_transform_2b78fb16c6.log`，537/538 条通过。

sktime 的最终数据来自 `original/sktime_serial`；此前并行评估的 sktime 结果已移除。
