# 模块级未通过测试原因

88 个模块中 77 个通过，11 个未通过。10 个模块包含失败测试，1 个模块（darts）因缺少可选依赖，测试全部跳过。没有模块级超时记录。

统计口径：一个模块内任一测试失败，就会令该模块 test_pass=false；这不等于该模块所有用例失败。例如 TwelveMonkeys 的模块有 87/88 个用例通过。

| 语言/项目 | 模块 | 用例通过/总数 | 日志证据与失败场景 |
|---|---|---:|---|
| java/TwelveMonkeys | `imageio/imageio-pcx/src/main/java/com/twelvemonkeys/imageio/plugins/pcx` | 87/88 | PCX 两平面图像读取测试断言不一致：首个像素期望 1，实际 0。 [日志](/data/home/cjy/Adver_bug/eval_results/module_level/java/TwelveMonkeys/logs/0000_method_0515e985da.log) |
| java/parquet | `parquet-column/src/main/java/org/apache/parquet/column/values/bloomfilter` | 35/36 | BloomFilter 大基数边界测试：期望位数 1073741824，实际 1073742079。 [日志](/data/home/cjy/Adver_bug/eval_results/module_level/java/parquet/logs/0002_method_0515e985da.log) |
| java/parquet | `parquet-hadoop/src/main/java/org/apache/parquet/hadoop/metadata` | 97/98 | ColumnChunkProperties 测试要求编码顺序不同的等价参数返回同一对象，实际未满足对象同一性断言。 [日志](/data/home/cjy/Adver_bug/eval_results/module_level/java/parquet/logs/0007_method_0515e985da.log) |
| java/undertow | `servlet/src/main/java/io/undertow/servlet/compat/rewrite` | 75/78 | 3 个失败用例：重定向期望 301，实际 302；短标志 NC、NE 未满足大小写忽略及不转义的期望。 [日志](/data/home/cjy/Adver_bug/eval_results/module_level/java/undertow/logs/0004_method_0515e985da.log) |
| js/engine | `src/scene/particle-system` | 65/66 | ParticleCPUUpdater 调用 Vec3.mulScalar 时尝试修改只读 x 属性，抛出 TypeError；生成测试期望不抛异常。 [日志](/data/home/cjy/Adver_bug/eval_results/module_level/js/engine/logs/0006_function_98c4b7d37a.log) |
| python/darts | `darts/utils/data/torch_datasets` | 0/0 | 4 个测试文件均通过 importorskip 跳过，0 个测试被收集，pytest 退出码为 5。已直接检查镜像：torch、pytorch_lightning 均未安装。这是依赖/无测试执行问题。 [日志](/data/home/cjy/Adver_bug/eval_results/module_level/python/darts/logs/0004_function_98c4b7d37a.log) |
| python/dowhy | `dowhy/causal_refuters/overrule` | 49/51 | 失败场景：set_params 后外层参数、内部估计器及 FeatureBinarizer 参数同步；get_params(deep=True) 返回内部参数。日志未保存 traceback，不能仅据失败测试名确认具体失败表达式。 [日志](/data/home/cjy/Adver_bug/eval_results/module_level/python/dowhy/logs/0001_function_98c4b7d37a.log) |
| python/sktime | `sktime/libs/granite_ttm` | 63/64 | 失败场景：group_sigmoid 和 GLU 门控注意力的分组及输出形状。日志未保存 traceback，具体异常及失败断言未确认。 [日志](/data/home/cjy/Adver_bug/eval_results/module_level/python/sktime/logs/0001_function_98c4b7d37a.log) |
| python/sktime | `sktime/libs/mira` | 56/57 | 失败场景：MIRA 模型关闭 KV cache 的前向传播。日志未保存 traceback，具体异常及失败断言未确认。 [日志](/data/home/cjy/Adver_bug/eval_results/module_level/python/sktime/logs/0003_function_98c4b7d37a.log) |
| python/sktime | `sktime/libs/timer_s1` | 75/77 | 2 个失败场景：跨生成步骤累积 MTP 隐状态；输入标准化后恢复原始尺度。日志未保存 traceback，具体异常及失败断言未确认。 [日志](/data/home/cjy/Adver_bug/eval_results/module_level/python/sktime/logs/0005_function_98c4b7d37a.log) |
| python/textual | `src/textual/document` | 143/147 | 4 个失败场景：回车编辑隔离 undo batch；wrapped 属性的两组布尔期望；越界行索引的 location_to_offset 钳制。源码可见 wrapped 判断和行索引上界存在可疑实现，仍需 traceback/复现核对。 [日志](/data/home/cjy/Adver_bug/eval_results/module_level/python/textual/logs/0000_function_98c4b7d37a.log) |

Java/JS 的日志保存了具体错误。Python 的 pytest 使用 --tb=no，除 darts 的缺依赖确认外，多数只能定位失败测试场景，无法从现有日志确定具体异常。

这些测试针对原始项目代码；生成测试预期错误、测试 fixture 问题、依赖版本差异与项目缺陷均需进一步区分，不能把 test_pass=false 直接计为已发现项目 bug。JS/Python 本次重跑的各项目通过数与重跑前一致。
