# LLOC50 AdverBug 结果

每个项目的最终结果位于 `{java,js,python}/<项目>/final_results.json`，按当前数据集顺序排列。没有通过筛选的项目保存空数组。每条记录保留原始源码、变异代码、两套测试和判定信息。

- Java 从历史批次中选择已接受的记录，按项目、路径、函数名、起止行和源码精确匹配。Java 未参与本次 Python 和 JS 的重放。
- Python 和 JS 使用 `replay/` 中样本级 decision.json 已确认的候选。covered 表示重放时两套测试均在原版和变异版报告目标调用。仅筛选有覆盖证据的重放结果时，请要求 covered 为 true。Java 无此字段。
- `summary.json` 按语言和项目统计。replay_covered 仅统计 Python 和 JS。
- `manifest.json` 记录所有函数。target_index 是数据集下标，result_index 是项目最终结果下标，source_index 是原始结果下标，均从 0 开始。source 相对于本目录。
- `missing_targets.json` 列出没有入选结果的目标，包含未确认或没有候选的函数。`excluded.json` 列出无法匹配当前数据集的历史记录。
- `history/` 保存原始运行批次。已有 DeepSeek Bug 评测沿用历史输入和原有编号，不能按新结果下标直接关联。旧运行日志和命令保留生成时路径。

在仓库根目录运行 `python scripts/consolidate_lloc50_adverbug.py` 可从本地历史批次和重放结论重新生成汇总。此操作不会调用模型或启动测试。

## JavaScript 模块加载修正后的重放

运行 `python scripts/replay_lloc50_saved.py run --js-setup --workers 8`，使用断网容器对同一份历史测试分别执行原版和变异版。程序从已有生成结果读取候选，不调用模型。使用 `python scripts/replay_lloc50_saved.py summary --js-setup` 可重新统计。结果写入 `replay_js_setup/`，与原 `replay/` 独立。每套测试的 test_file 指向实际使用的文件名，prepared_tests 仅在正文发生自动修正时保存。

`summary.json` 按候选尝试统计。missing_suite 表示仍需第二套测试，needs_judge 表示待语义判定。单套测试通过不能计为有效 Bug。若要继续补全，可使用 `python scripts/complete_lloc50_replay.py --js-setup --run`，此步骤会调用模型并产生费用。编译及模块加载修复沿用 Java 策略，运行时误报修复检查受保护的测试行为。

## JavaScript 缺失测试补全与语义判定

运行 `python scripts/complete_js_missing_suites.py` 会调用模型并产生费用。它为历史未确认函数的 missing_suite 候选补测，对 needs_judge 候选进行语义判定，并在同一函数首次确认后停止。只要两套测试均在原版和变异版上通过，才进入语义判定。repair 候选不在本批次内。

`replay_js_setup/summary.json` 是补测前的离线重放统计。补测的模型输出和执行记录在各候选的 incremental 目录。decision.json 保存确认结论，missing_suite_decision.json 表示本轮缺失套件补测未确认该函数，不排除其他候选后续通过。补测后运行 `python scripts/consolidate_lloc50_adverbug.py`，汇总优先保留 `replay/` 已确认的样本，其余函数采用 `replay_js_setup/` 新确认的结果。

## JavaScript 原版测试失败修复

运行 `python scripts/repair_js_baselines.py` 检查待处理函数。加上 `--run --workers 16` 会调用模型并使用断网容器复测，产生模型费用。已确认函数跳过，同一函数首次确认后停止。两版均未注册 Jest 用例的空套件重新生成。运行时修复仍检查断言和输入。

用 `python scripts/summarize_js_baseline_repairs.py` 审核候选并生成 `replay_js_setup/baseline_repair_summary.json` 和 `replay_js_setup/baseline_repair_attempts.json`，再用 `python scripts/consolidate_lloc50_adverbug.py` 更新项目结果。统计单位为候选尝试，previously_confirmed 和 another_candidate_confirmed 均表示同一函数已有确认结果而跳过本候选。

## JavaScript 运行时异常重试

运行 `python scripts/repair_js_baselines.py --retry-runtime` 预检。增加 `--run` 会调用模型并产生费用。该模式仅选择上轮因保护规则被拦截或未解决、且原版和变异版都明确报告运行时异常的候选，沿用最后执行过的测试，跳过已有确认结果的函数。独立输出在 `replay_js_runtime/`。使用 `python scripts/consolidate_lloc50_adverbug.py` 合并时，历史已确认函数优先。

编译和双方模块加载失败沿用原有修复策略。运行时修复只给模型提供测试和原版诊断，允许初始化、Mock 和等价匹配器调整。断言失败、混合错误和无法明确分类的错误继续走严格误报修复。静态检查使用词法规则，不能证明语义等价。

## JavaScript 已保存测试的离线复测

运行 `python scripts/replay_js_runtime_offline.py --run --workers 8`，只读取已保存的 Bug 和测试，使用断网 Docker 容器执行，不调用模型。基线使用上次运行时修复中最后执行的测试。备选版本仅来自同一候选、同一测试模型保存的代码，去重并检查测试内容和断言后复测。重跑时复用输入摘要一致的结果。

独立目录 `replay_js_runtime_offline/` 中的 summary.json 统计执行版本，outcomes.json 按候选列出每个版本的结论，passing_versions.json 列出已有套件在原版和变异版上均通过的版本。missing_suite 缺第二套测试，needs_judge 待语义判定。不同版本不能当作独立模型生成的两套测试，以上两种状态均不计入已确认 Bug。

完成上述离线复测后，运行 `python scripts/replay_js_saved_pairs.py` 可查找同一候选此前保存的另一套独立测试，并在断网容器中配对复测。配对结果单列在 pair_checks.json。
