# GraphHopper AdverBug

范围：`dataset/lloc50_cross_language/java/graphhopper.json` 全部 30 个函数。
输入：`dataset/lloc50_cross_language/graphhopper_adverbug_20261215/graphhopper_specification.json`，
已直接对照仓库源码复核。启动时校验原始数据、spec 摘要、原始字段及章节格式；
运行镜像再次核对全部目标源码文件摘要，并执行 Maven 基线 `test-compile`。

运行器为 `scripts/run_graphhopper_adverbug.py`，用户后台服务：
`adverbug-java-graphhopper-20261215.service`。并发 2，每个函数使用独立容器。

- bug 生成、语义判定：`gpt-5.6-luna`。
- 两个过滤模型：`gpt-5-nano`、`gpt-5.6-luna`。
- 使用现有 Java `adver_dual.py` restricted 模式，不使用 mini-SWE。
- 每个函数最多 3 个 bug 候选；每个过滤模型最多 2 套测试，每套共用 5 次修复。
- bug 侧每次请求最多 2 次只读探索，测试生成/常规修复最多 10 次。
- 运行脚本快照及 SHA-256、模型、策略和 spec SHA-256 保存在 `manifest.json`。

输出：

- `launcher_status.json`：镜像准备、运行、完成阶段。
- `progress.json`：逐函数状态。
- `final_results.json`：汇总通过过滤的 bug。
- `filter_stats.json`：汇总全部已完成函数的尝试记录。
- `entry_NNN/`：单个函数的输入、命令、日志、结果及状态。
- `launcher.log`：后台服务日志；`image/build.log`：依赖安装、源码验证和基线编译日志。

输入及状态写入使用原子替换并同步到磁盘；损坏的输入缓存保留备份后从复核输入重建。
恢复时跳过已完成状态或完整函数结果，已有运行容器则等待其完成。
使用文件锁防止重复调度，并保持运行脚本快照不变。

查看服务状态：

```bash
systemctl --user status adverbug-java-graphhopper-20261215.service
```

凭据由服务环境的 `GPT_API_KEY` 或已配置的本地凭据文件提供，不写入运行清单或命令。
