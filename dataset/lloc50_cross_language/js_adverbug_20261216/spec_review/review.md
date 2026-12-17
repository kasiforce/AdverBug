# JavaScript 规格语义审查

逐条匹配 151 个函数在本地仓库的文件和行区间，筛查参数、返回字面量、异常和条件分支。对可疑项回读源码及相关实现，记录 15 条问题。未标记的记录仅表示本轮未确认问题。自动筛查可能包含嵌套函数和注释。已修订全部 15 条规格。以下引文保留修订前的文本，review.json 中的 corrected_spec_sha256 对应修订后的规格。

从仓库根目录执行 `node dataset/lloc50_cross_language/js_adverbug_20261216/spec_review/checks.cjs` 可复核 TIFF、cvar 和两项缓存行为。项目内索引从 0 开始。

## CyberChef [14] toHtml · 遗漏

源码 `projects/CyberChef/src/web/HTMLIngredient.mjs` 第 189, 218, 247, 280 行

> a dynamic event listener is added

只列出了两种 populate 下拉框，遗漏 editableOption 和 editableOptionShort 的 click 监听，以及 argSelector 的 change 监听。

建议文本（英文）

Also register click listeners for editableOption and editableOptionShort, and a change listener for argSelector.

## CyberChef [20] parseInput · 遗漏

源码 `projects/CyberChef/src/web/waiters/BindingsWaiter.mjs` 第 32–39, 151–156 行

> Control and either Meta or Alt

useMetaKey 选择唯一的组合键。组合条件不成立时 F1 才会阻止默认行为并调用 contextualHelp。

建议文本（英文）

Use ctrlKey && (useMetaKey ? metaKey : altKey) for shortcuts. Only the alternate branch handles F1 by preventing the default and opening contextual help.

## bitcoinjs-lib [11] p2tr · 错误

源码 `projects/bitcoinjs-lib/src/cjs/payments/p2tr.cjs` 第 129–130, 347 行

> the returned object has `name: 'p2tr'`

初始化值与最终值混淆。给有效输入附加自有可枚举的 name 属性，末尾 Object.assign 会覆盖初始名称。

建议文本（英文）

The initial name is 'p2tr'. Enumerable own properties of a override initial values in the returned object.

## engine [15] writeStandardMaterial · 错误

源码 `projects/engine/src/extras/exporters/gltf-exporter.js` 第 413–437 行

> will be populated with material properties

三个字段均有条件。白色、不透明、启用金属度且金属度和粗糙度均为 1 时，三个字段都不会写入。

建议文本（英文）

Write baseColorFactor only for a nonwhite base or opacity other than 1. In spec-gloss mode write metallicFactor = 0. In metallic mode write the supplied metalness only if it differs from 1. Write roughnessFactor only when computed roughness differs from 1.

## engine [16] update · 遗漏

源码 `projects/engine/src/framework/anim/controller/anim-controller.js` 第 198–210, 617–624 行

> `_activeStateDuration`

实际比较读取 activeStateDuration getter。缓存标脏时它先用活动剪辑的最大时长更新缓存；旧缓存为 0 并不意味着跳过时间更新。

建议文本（英文）

Compare against activeStateDuration, which recomputes the maximum active clip duration when dirty.

## engine [17] render · 错误

源码 `projects/engine/src/scene/lighting/world-clusters-debug.js` 第 192–216 行

> `_pendingMeshInstance` is set

两次赋值都在 if (cubes) 内。没有立方体时不会更新这两个字段。

建议文本（英文）

Only when cubes is truthy, assign _pendingMeshInstance and _layer.

## engine [21] cullShadowCastersOmni · 错误

源码 `projects/engine/src/scene/renderer/shadow-renderer.js` 第 298, 465 行

> Events `EVENT_PRECULL` and `EVENT_POSTCULL` are fired

两次调用均使用 scene?.fire。scene 为空时不会触发事件。

建议文本（英文）

Each event is fired only if renderer.scene is non-nullish at that call.

## imba [10] js · 错误

源码 `projects/imba/packages/imba/src/compiler/nodes.mjs` 第 7075–7096 行

> If memoization is not possible, a warning is logged

无效区间首次触发警告后会设置 _warned。重复生成不会再次警告，tsc 分支也直接返回。

建议文本（英文）

For an invalid body region, warn only if _warned is falsy and set it to true. The tsc path bypasses analysis.

## imba [16] js · 错误

源码 `projects/imba/packages/imba/src/compiler/nodes.mjs` 第 14373–14378, 14462 行

> No changes are made to the internal state of the `TagAttr` instance or any external state

进入属性分支且满足 Node 或 HTML 命名空间条件、无资源时，明确写入 STACK.meta().universal = false。

建议文本（英文）

On the non-asset isAttr path for Node or the html namespace, set STACK.meta().universal to false before returning the setAttribute expression.

## imba [25] rewrite · 错误

源码 `projects/imba/packages/imba/src/compiler/selparse.mjs` 第 67–76, 85–88 行

> the original rule is returned unchanged

selectors 容器返回相同引用，但其 ruleSet 子项先被递归改写，meta、scopeTo、media 和 container 会重置。

建议文本（英文）

For selectors, recursively rewrite children before returning the same container. Other non-ruleSet inputs return directly.

## imba [27] deflate · 错误

源码 `projects/imba/packages/imba/polyfills/zlib/zlib-lib/deflate.js` 第 1383–1393 行

> if validation fails because `avail_out === 0`

avail_out 为 0 本身不触发该校验。缺少 state 优先返回 Z_STREAM_ERROR；缺少 output 且 avail_out 为 0 时才在第二组校验中选 Z_BUF_ERROR。

建议文本（英文）

Missing state or invalid flush returns Z_STREAM_ERROR. If output is missing, input is missing with nonzero avail_in, or a finished stream receives a non-finish flush, return Z_BUF_ERROR when avail_out is zero and Z_STREAM_ERROR otherwise.

## opentype.js [3] applyTupleVariationStore · 错误

源码 `projects/opentype.js/src/variationprocessor.mjs` 第 249–253, 322–323, 343–345 行

> Array<Object> - Returns an array of transformed point objects

cvar 处理数值数组。已实测输入 [10]、权重 1、增量 2 返回 [12]。

建议文本（英文）

Use point objects for gvar and numeric arrays for cvar. For cvar round each adjusted value to the nearest integer.

## opentype.js [5] parseBuffer · 错误

源码 `projects/opentype.js/src/opentype.mjs` 第 172–174 行

> for WOFF2 without the external decompressor

wOF2 分支直接抛错，不检查是否安装解压库。

建议文本（英文）

A wOF2 signature always raises Error here. Decompress externally before parsing.

## pdf.js [8] readBlockTiff · 错误

源码 `projects/pdf.js/src/core/predictor_stream.js` 第 73–82 行

> the high bit of the resulting value becomes the carry

取当前结果最低位再左移 7 位。已实测原始字节 [1, 0] 解码成 [1, 255]。

建议文本（英文）

Use the low bit of c as the next carry, shifted into bit 7 via (c & 1) << 7.

## undici [8] parseCacheControlHeader · 错误

源码 `projects/undici/lib/util/cache.js` 第 392–396, 425–439, 566–568 行

> Invalid directives are omitted from the output

已实测 no-store=1 仍得到 true。重复 max-age 取最小值，min-fresh 取最大值。

建议文本（英文）

no-store sets true even with an argument. For repeated valid numeric directives retain the maximum min-fresh and the minimum for other numeric keys.
