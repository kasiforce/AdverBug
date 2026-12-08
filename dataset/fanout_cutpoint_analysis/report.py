import csv
from pathlib import Path

OUT=Path(__file__).resolve().parent
def read(name):
    with (OUT/name).open(encoding="utf-8-sig") as f:return list(csv.DictReader(f))
def table(headers,rows):
    return "\n".join(["|"+"|".join(headers)+"|","|"+"|".join(["---"]*len(headers))+"|",*["|"+"|".join(map(str,r))+"|" for r in rows]])
parts=["# 调用出度固定切点的静态分布分析",
"候选来自旧实验相同项目的当前生产源码，按 LOC≥10、CC≥1、宽松出度≥0 重新提取。JS 沿用既定范围排除 menace-classic。只读取源码和静态提取结果。具体命令、项目提交与结果哈希见 extraction_manifest.json。提取器的生产范围、可访问性及访问器排除规则保持现有实现。生成或第三方代码沿用当前排除规则，未另行人工清理。",
"严格出度统计能唯一解析并去重的项目内直接被调函数。宽松出度等于严格出度加上存在项目内候选但未能唯一解析的调用点数。宽松值可能因同名候选或动态调用增加，不能解释为已确认的不同依赖数。"]
for prefix,label in [("strict_","严格"),("loose_","宽松")]:
    rs=read(prefix+"language_distribution.csv")
    parts+=["## "+label+"口径",table(["语言","项目数","函数数","零值比例","中位数","1/3分位","2/3分位","P90","最大值"],
        [[r["language"],r["projects"],r["functions"],f'{int(r["zero"])/int(r["functions"])*100:.1f}%',r["median"],r["q33"],r["q67"],r["p90"],r["max"]] for r in rs])]
    cs=read(prefix+"fixed_cut_comparison.csv")
    pairs= [(0,2),(1,3),(2,5),(3,8)] if prefix=="strict_" else [(1,4),(2,5),(3,8),(3,10)]
    parts.append(table(["语言","切点上界","低/中/高函数占比","每档覆盖项目数","九格空格率","九格不足3项比例","项目等权低/中/高占比"],
        [[r["language"],f'({r["low_max"]},{r["middle_max"]})',
          "/".join(f'{int(r["functions_"+str(j)])/int(r["functions"])*100:.1f}%' for j in range(3)),
          "/".join(r["projects_"+str(j)] for j in range(3)),
          f'{float(r["grid_empty_pct"]):.1f}%',f'{float(r["grid_lt3_pct"]):.1f}%',
          "/".join(f'{float(r["project_equal_share_"+str(j)])*100:.1f}%' for j in range(3))]
         for r in cs if (int(r["low_max"]),int(r["middle_max"])) in pairs]))
parts+=["## 如何选择",
"切点 (a,b) 定义低档 0≤出度≤a，中档 a<出度≤b，高档 出度>b。九格与固定 CC 档 1–10、11–20、≥21 交叉，空格率分母是各语言项目数×9；不足3项比例包括空格。项目覆盖只看出度三个档，与九宫格占用率不同。项目等权比例先在每项目求档内占比，再跨项目求均值。分位点采用 nearest-rank，不能拆分相同值。",
"宽松口径优先考察 (1,4) 与 (2,5)。前者通常在 Python、JS 上更均衡，后者便于统一三语言时保留 Java 低档，并可能降低九宫格缺额。Java 的整体出度更高，需同时查看项目等权分布，避免仅按合并函数数量选择。严格口径的零值较多，应优先考虑 (0,2) 与 (1,3)，(2,5) 的高档在 Python 较少。",
"本分析比较的是静态样本覆盖与可抽样性。均衡的三档与低空格率无法单独证明难度区分度。选定切点后应冻结规则，模型结果用于后续验证。完整八项以上切点对照、每项目分位数及直方图均保存在同目录 CSV。"]
(OUT/"summary.md").write_text("\n\n".join(parts)+"\n")
