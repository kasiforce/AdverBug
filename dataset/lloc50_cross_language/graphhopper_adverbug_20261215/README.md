# GraphHopper specification

为 `dataset/lloc50_cross_language/java/graphhopper.json` 的全部 30 个函数补齐 spec。
输出为 `graphhopper_specification.json`，保留原记录顺序及全部原始字段，仅增加
`specification` 和 `specification_status`。

本次由助手直接读取 `projects/graphhopper` 源码编写并逐函数复核，没有调用模型 API。
格式及证据规则遵循 `gen_specification.py` 当前提示词：
Functional Description、Args、Returns、Preconditions、Postconditions、Invariants、Exception
七节按顺序输出；以原实现为准，不把注释、惯例或可能的空指针/索引错误写成输入契约。

复核涵盖参数作用、早返回、边界比较、异常捕获/包装、状态写入及必要辅助方法。
特别保留实时公交新增站点使用 arrival 事件计算 departure、矩阵空值/尺寸检查的条件、
流式 CSV 的延迟执行、路径错误作为返回元数据、几何简化的单次回退等行为。

`specification_validation.json` 记录 30/30 输入字段保留、源码定位匹配、七节格式校验和
逐函数复核记录，包含源码/输出 SHA-256。原始数据集未修改。
可复现生成脚本及复核记录位于 `analysis_artifacts/graphhopper_spec_20261215/`。

从仓库直接抽取 `fillGaps`、`checkArraySizes` 方法体，配以最小日志/尺寸查询桩，
完成 8 项定点 Java 边界校验；这不是全项目集成测试。结果见上述目录的
`semantic_checks.json`，复现命令：

```bash
python analysis_artifacts/graphhopper_spec_20261215/verify_examples.py
python analysis_artifacts/graphhopper_spec_20261215/build_specs.py
```

本目录独立于此前六项目的 73 条 Java 补跑数据，不改写其历史统计。
本次仅准备 spec，尚未启动 GraphHopper AdverBug。
