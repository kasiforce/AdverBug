# Python AdverBug 只读探索

`adver_dual_py.py` 默认启用受限生产源码探索，不使用 mini-SWE。

| 阶段 | 每次生成/修复的探索预算 | 可见目标实现 |
| --- | --- | --- |
| bug 生成、增强、重新生成、编译修复 | 2 次 | 原版 |
| 测试生成、语法/收集/导入错误修复 | 10 次 | 候选 bug |
| 原版也失败时的测试修复 | 不开放工具 | 仅测试代码和原版运行错误，无 spec/目标源码 |
| 语义判定 | 不开放工具 | 提示词中的原版和候选 bug |

控制流程对齐 `adver_dual.py` 的 restricted 分支：

- 每个过滤模型最多两套独立生成的测试，每套最多五次模型修复；编译、收集和运行误报共用额度。
- 修复返回空内容或未改变测试时，结束当前套件，仍可尝试下一套独立测试；空测试或明显恒真断言不进入修复循环。
- 每轮先做语法及 pytest 收集校验，再运行候选 bug。候选通过且实际执行了测试，便判定未检出，不运行原版。
- 候选的任何运行失败都用同一套测试重跑原版；原版通过才判为检出，包括运行异常和进程失败。原版也失败则进入闭卷修复，再回到候选上校验。
- bug 编译失败最多修复三次，最后一次修复仍须验证完整目标模块。
- A 检出或套件生成失败后不再运行 B；只有 A、B 都未检出才进入语义判定，只有 JSON 布尔值 `true` 可接受。
- 检出后走增强分支；套件生成失败、编译失败或等效变异走重新生成分支，并携带历史缺陷摘要。
- 默认三个不同 bug 候选。CLI 固定 `--suite-retries 1 --repair-rounds 5`，批量脚本已同步。

Python 使用完整模块的语法校验及 pytest 收集替代 Java 的 Maven 编译；
运行后端、生产源码目录和语言专用处理按 Python 项目适配。

工具名为 `production_bash`，只解析白名单命令，不执行 shell：

```text
find . -name '*.py'
grep -R -n -F 'ClassName' .
sed -n '1,200p' package/module.py
head -n 40 package/module.py
tail -n 40 package/module.py
```

支持使用 `&&` 连接最多 10 条查询。grep 按字面匹配，最多返回 50 条结果；
单次读取最多 600 行，工具输出最多 12000 字符，文件大小上限 2 MB。
只能访问项目内的 `.py`/`.pyi` 生产源码；测试、文档、示例、构建目录、
隐藏文件、符号链接和项目外路径均不可访问。写入、管道、重定向、解释器和网络命令不可用。

测试代理使用独立项目副本，并通过覆盖读取视图查看包含候选 bug 的完整目标文件。
即使 pytest 正在磁盘上执行正确原版，工具读取和搜索仍返回候选版本。
两个过滤代理各有独立副本及工具记录。原始项目不被修改。

支持 OpenAI 格式的 `tools` / `tool_calls`，也识别 Java 实现支持的 Qwen XML 工具请求。
服务端明确拒绝 tools 参数时，与 Java 一样记录警告并退回无工具请求；其他错误按请求重试策略处理。
达到预算后移除工具定义并要求最终答案，继续请求工具则终止该次尝试，避免无限循环。

结果的 `bug_tool_trace`、`filter_results.*.tool_trace` 记录工具查询与输出；
过滤失败的查询记录位于统计文件的 `attempts.*.filters.*.tool_trace`。
批量脚本同步新的运行文件，并使用 `20261213-readonly-v1` 镜像标签重新执行源码校验。
函数定位及容器校验仅忽略 docstring 空白差异，其余 AST 必须匹配。

离线回归验证（不调用模型 API）：

```bash
python -m pytest tests/test_python_source_tools.py tests/test_adver_python_workflow.py tests/test_python_java_filter_parity.py tests/test_adver_dual_differential.py -q
```
