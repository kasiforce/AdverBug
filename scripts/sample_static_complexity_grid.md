# 按项目进行静态分层抽样

## 格内 LOC 三分位分层（当前规则）

最低 LOC 为 10。启用 `--loc-stratified` 后，每个项目的 CC × 宽松出度单元内，按候选 LOC 的最近秩 1/3、2/3 分位点划分相对短、中、长三层，再等额抽样。相同 LOC 保持同层，切点可以相同。每格 3 项时每层优先取 1 项；层内不足则从本格剩余候选均匀无放回补足；本格总量不足则全部保留。补额可能使最终长度比例偏离 1:1:1。manifest 的 `loc_cells` 保存每格的 LOC 切点、各层实际范围、候选数、初次入选数、补额来源数和最终数。配额须为 3 的正整数倍。

```bash
python scripts/sample_static_complexity_grid.py --dataset-root dataset/fanout_cutpoint_analysis/candidates --languages python js java --stratification fixed --loc-stratified --per-cell 3 --seed 42 --output-dir dataset/fixed_cc10_20_loose_out2_5_loc_terciles_per_cell3
```

## 已确定的固定九宫格

2026-12-08 采用固定 CC 档 1–10、11–20、≥21，以及宽松项目内调用出度档 0–2、3–5、≥6。各项目独立按格抽样，每格 3 项，种子 42，通过 `--stratification fixed` 启用。原项目内三分位模式保留为默认值，以兼容历史调用。

```bash
python scripts/sample_static_complexity_grid.py --dataset-root dataset/fanout_cutpoint_analysis/candidates --languages python js java --stratification fixed --per-cell 3 --seed 42 --output-dir dataset/fixed_cc10_20_loose_out2_5_per_cell3
```

该候选池当前已完成 Python 10、JS 13、Java 7 个项目。Flink 尚在提取，本次抽样为这 30 个项目的快照。项目新增后重跑命令可补入结果，各既有项目使用独立随机流。

以下为原项目内三分位模式说明。

从已提取的候选 JSON 中读取静态指标，不读取模型结果，不调用模型或评估器。

```bash
python scripts/sample_static_complexity_grid.py \
  --dataset-root dataset/candidates_loc_ge_10 \
  --languages python java js \
  --per-cell 6 \
  --seed 42 \
  --output-dir dataset/project_stratified_sample
```

输入结构为 `<dataset-root>/<language>/*.json`，文件内容为提取器输出的函数列表。
`*_specification.json` 不参与读取，以免与原始候选重复。
每个记录需要 `project_root`、`src_file`、`name`、`loc`、`complexity` 和
`loose_project_outgoing_degree`；建议保留起止行、类名和签名，以可靠标识目标。
本脚本不重新提取源码，也不修改提取器默认阈值；候选提取应另行指定
`--selection-mode all --min-loc 10 --min-complexity 1 --min-outgoing-degree 0`。

## 分层与抽样规则

- 每种语言内部按完整 `project_root` 分组，同一项目跨输入文件的记录合并后计算。
- 分别对 CC 和宽松项目内调用出度排序，采用 nearest-rank 分位点：排序后取
  第 `ceil(n/3)` 和 `ceil(2n/3)` 个值（从 1 开始编号）。
- 低层 `x <= q1`，中层 `q1 < x <= q2`，高层 `x > q2`。
  同值不拆层；两个分位点相同时允许出现空层。
- 每项目每格均匀、无放回抽取至多 `--per-cell` 个函数。
  空格保留为空，样本不足则全部保留；不从其他格补齐，不重复抽样。
- 配额默认 6，仅为可调整的运行参数，并非已验证的最优样本量。
  每项目最多选 54 个，不保证最终数量相等。
- 随机流由种子和项目根路径共同确定；在候选内容、记录顺序和根路径不变时，
  同参数结果可复现，增加其他项目不改变已有项目的分层和抽样。
- 标签表示项目内部的相对静态复杂度，不代表不同项目具有相同绝对难度。

## 输出

- `<language>_manifest.json`：输入 SHA-256、算法口径、随机种子，以及每项目的分位点、
  九格候选数、选中数、空缺、全部候选的层标签和抽样名单。
  矩阵行为 CC 层，列为出度层，顺序均为 low、medium、high。
- `selected/<language>/<原文件名>.json`：选中的原始函数记录，保留原字段，
  可交给后续规格/测试生成流程；标签放在 manifest 中。输入文件不会被覆盖。

现有数据上的试运行位于
`eval_results/benchmark_difficulty_analysis/project_grid_example/`。
它仍使用 `loc_ge_100_out_3_loose` 的旧候选池，仅验证按项目的实现，
不是下一版 LOC≥10 数据集；未运行 mini-swe-agent 或评估。
