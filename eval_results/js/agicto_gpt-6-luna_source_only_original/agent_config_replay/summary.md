# 重放 agent 原始 Jest 配置

测试内容和保存的生成配置与原始生成结果逐字段一致。仅重放轨迹中最后一次成功验证命令的 Jest 运行配置及 --no-cache；没有执行轨迹中的 formatter，没有新增 mock、改写导入或断言。继续使用同一评估镜像、Jest runner 和 Babel 覆盖采集。

| 目标 | 测试通过 | 行覆盖 | 分支覆盖 |
|---|---:|---:|---:|
| getDocument | 2/2 | 58/80 | 61/119 |
| setHash | 17/17 | 44/47 | 56/62 |

配置来源：`results/agicto_gpt-6-luna_js_source_only/pdf.js_run/trajectories.json`，getDocument 的 `pdf.js__getDocument__229__24` 消息 40，setHash 的 `pdf.js__setHash__358__30` 消息 48（从零计数）。完整命令和提取参数见 [inputs.json](inputs.json)，逐项结果、输入测试 SHA-256 见 [results.json](results.json)，日志和覆盖数据见 pdf.js/logs/、pdf.js/exec/。

结论：两个原始加载失败均可通过重放模型自己使用的运行配置恢复，不需要修改生成测试。此前原始评估没有重放临时 CLI 配置，导致模块别名无法解析。此前人工修复测试的诊断结果已作废并删除。

若仅替换这两项，其余 122 项保留原始结果：加载通过 110/124，收集测试 108/124，全部通过 92/124；行覆盖 9,071/13,632（66.54%），分支覆盖 6,413/10,748（59.67%）。主汇总已采用这两项重评结果。

复现：`python eval_results/js/agicto_gpt-6-luna_source_only_original/agent_config_replay/run.py`。脚本从轨迹提取参数，不依赖作废的人工测试修复目录。
