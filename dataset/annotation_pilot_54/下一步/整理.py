"""从首次人工标注重建工作标签、静态分布和待验证清单。"""
import csv
import json
from collections import Counter
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write(name, rows):
    with (OUT / name).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    source = read(ROOT / "协调者/两人原始提交逐项核对.csv")
    static = {r["编号"]: r for r in read(ROOT / "协调者/54项总表.csv")}
    assert len(source) == len({r["编号"] for r in source}) == 54
    work, review, distribution = [], [], []
    selected = {"imba": [], "scikit": []}
    for r in source:
        a, b = r["A等级"], r["B探索性等级（含理由倾向）"]
        agreed = a == b
        status = "暂定同级" if agreed else ("A缺项" if not a else "等级分歧")
        candidate_challenge = "挑战" in (a, b)
        s = static[r["编号"]]
        item = {k: s[k] for k in ("编号", "阶段", "语言", "项目", "提交", "源文件", "起始行", "结束行", "函数", "LOC", "CC", "严格项目内出度", "试点宽松出度", "原CC格", "原宽松出度格")}
        item.update(A等级=a, B原等级=r["B等级"], B文字倾向=b,
                    工作等级=a if agreed else "", 工作状态=status,
                    挑战候选="是" if candidate_challenge else "否",
                    A重要行为=r["A行为"], B重要行为=r["B行为"],
                    A遗漏错误=r["A遗漏的错误"], B遗漏错误=r["B遗漏的错误"],
                    A理由=r["A理由"], B理由=r["B理由"],
                    证据验证状态="待验证")
        work.append(item)
        if candidate_challenge or not agreed:
            review.append({**item,
                "验证优先级": "1" if not agreed else "2",
                "实际调用入口": "", "最小输入与前置状态": "",
                "预期结果的独立依据": "",
                "需要验证的错误": r["B遗漏的错误"] or r["A遗漏的错误"],
                "参考测试位置": "", "运行命令": "", "实际观测": "",
                "目标行为触达证据": "", "验证后建议等级": "", "验证后理由": ""})
        if agreed:
            project = "imba" if s["项目"] == "imba" else "scikit"
            lang = s["语言"]
            path = ROOT.parent / "coverage_extremes_loc10_per_cell3/sample/selected" / lang / (project+".json")
            records = json.loads(path.read_text())
            record = next(x for x in records if x["src_file"] == s["源文件"] and str(x["start_line"]) == s["起始行"])
            selected[project].append({**record, "difficulty_annotation": {
                "task_id": r["编号"], "working_level": a,
                "status": status, "evidence_status": "待验证",
                "annotator_b_original_level": r["B等级"],
                "annotator_b_text_tendency": b}})
    for project in ("imba", "scikit-learn"):
        group = [r for r in work if r["项目"] == project]
        for level in ("基础", "进阶", "挑战", "待裁决"):
            part = [r for r in group if (r["工作等级"] or "待裁决") == level]
            distribution.append({"项目": project, "工作等级": level, "函数数": len(part),
                **{m+"中位数": median(int(r[m]) for r in part) if part else ""
                   for m in ("LOC", "CC", "严格项目内出度", "试点宽松出度")}})
    write("54项工作标签.csv", work)
    write("优先验证清单.csv", sorted(review, key=lambda x: (x["验证优先级"], x["编号"])))
    write("分层静态统计.csv", distribution)
    for project, records in selected.items():
        (OUT / (project+"_暂定同级.json")).write_text(json.dumps(records, ensure_ascii=False, indent=2)+"\n")
    print(Counter(r["工作状态"] for r in work))
    print(Counter(r["工作等级"] or "待裁决" for r in work))
    print("验证队列",len(review),"挑战候选",sum(r["挑战候选"]=="是" for r in work))


if __name__ == "__main__":
    main()
