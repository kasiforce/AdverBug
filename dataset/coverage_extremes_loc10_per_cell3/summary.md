# 覆盖率极值项目的新规则抽样

为提高旧评估结果的代表性，本次采用每个可用模型原评估目标不少于 10 个的项目，选择平均行覆盖率最低和最高的两个项目。平均值先在各模型内部按目标可覆盖行数加权，再在模型之间取算术平均。最新可比 source-only/original 批次和完整排名见 project_ranking.json。Python 有三个可用模型，JS/Java 有两个，各语言模型集合存在差异。

|项目|角色|原评估目标数|平均行覆盖率|新版候选数|入选数|
|---|---|---:|---:|---:|---:|
|imba（JavaScript）|低覆盖|10|36.80%|444|27|
|scikit-learn（Python）|高覆盖|43|95.42%|974|27|

scikit-learn 的 DeepSeek、Luna、Qwen 行覆盖率分别为 3139/3254（96.47%）、2948/3254（90.60%）、3228/3254（99.20%），三个模型均收集到了全部 43 个原评估目标的测试。imba 的 Luna 行覆盖率为 348/1496（23.26%），Qwen 为 753/1496（50.33%）；Luna 只有 5/10 个目标收集到测试，低分包含加载失败。

textual 的旧评估只有一个目标，已从当前两项目样本中替换，其候选、名单、清单和日志保存在 superseded_textual/。

新版候选条件为 LOC≥10、CC≥1、宽松项目内调用出度≥0。按项目分别计算两项指标的三分位点，每格抽 3 个，种子 42。imba 的 CC 分位点为 4、8，出度为 3、6；scikit-learn 的 CC 分位点为 3、6，出度为 3、7。两项目均九格各抽 3 个，总计 54 个目标。项目选择使用已有覆盖结果，项目内部的函数筛选和抽样仅依赖静态指标。

最终被测函数位于 sample/selected/js/imba.json 和 sample/selected/python/scikit.json。全部候选位于 candidates/，阈值和层标签位于 sample/*_manifest.json，提取日志位于 *_extraction.log。已核对新名单与原记录一致、目标无重复、同参数可复现。

复现提取和抽样的命令如下。

```bash
python extract_functions/js_extra.py --project-root projects/imba --output dataset/coverage_extremes_loc10_per_cell3/candidates/js/imba.json --selection-mode all --min-loc 10 --min-complexity 1 --min-outgoing-degree 0 --min-project-functions 1
python extract_functions/py_extra.py --project-root projects/scikit-learn --output dataset/coverage_extremes_loc10_per_cell3/candidates/python/scikit.json --selection-mode all --min-loc 10 --min-complexity 1 --min-outgoing-degree 0
python scripts/sample_static_complexity_grid.py --dataset-root dataset/coverage_extremes_loc10_per_cell3/candidates --languages js python --per-cell 3 --seed 42 --output-dir dataset/coverage_extremes_loc10_per_cell3/sample
```
