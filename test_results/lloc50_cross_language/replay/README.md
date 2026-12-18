# LLOC50 历史 Bug 重放

输入来自 test_results/lloc50_cross_language/history/python/lloc50_all_20261213 和 test_results/lloc50_cross_language/history/javascript/lloc50_reviewed_20261216。按历史样本索引和 attempt 配对，原始结果只读。Python 使用 86 个已接受样本。JavaScript 使用 150 个样本的 425 次有测试的尝试。未保存配对数据的 68 条 Python 和 1 条 JavaScript 不在本次重放范围内。

## 离线阶段

每次候选在断网 Docker 容器内执行，两版使用相同测试。每个 attempt 目录下的 replay.json 保存测试结果，replay.log 保存容器日志。summary.json 在批次结束时更新。progress.json 由补全进程在等待期间每分钟更新。统计单位为候选尝试。

- confirmed 表示历史 Judge 有效且两版均通过两套测试。
- detected 表示原版通过，变异版失败。需要结合错误信息排查运行时故障。
- repair 表示原版测试未通过。
- missing_suite 表示缺少一套过滤测试。
- needs_judge 表示两套测试均通过，需要语义判定。
- covered 要求所有已执行测试套件在两版中均报告目标调用。false 包括零调用和无法定位。该字段不参与原有判定。

## 增量阶段

每个函数优先复用已确认的候选，缺失或无效的套件才调用模型，修复不得修改受保护断言。新增或修复的套件会在断网容器复跑。已有有效语义判定会复用，缺少判定才提交 Judge。每个函数至多保留一个候选。未生成新 Bug。

每次尝试的 incremental 目录保存修复、补充和复测记录。每个 entry 目录下的 decision.json 是样本级结论，final_results.json 保存确认结果。没有 decision.json 的条目尚未完成或运行异常。incremental.log 记录补全进度。

## 复现

从仓库根目录运行，使用已安装依赖的项目镜像和 JS_ADVER_DEPS 指定的 Python 3.11 依赖目录。第二条命令需要 Agicto 凭据并产生 API 费用。已有结果会复用，避免并行重复启动。

```bash
python scripts/replay_lloc50_saved.py run --workers 10
python scripts/complete_lloc50_replay.py --run
```
