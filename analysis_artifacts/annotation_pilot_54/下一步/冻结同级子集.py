"""按用户选定口径冻结37项并汇总已有单模型结果。"""
import csv
import hashlib
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[3]
PILOT = ROOT / "analysis_artifacts/annotation_pilot_54"
OUT = PILOT / "final_consensus_37"


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(name, rows):
    with (OUT / name).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    OUT.mkdir(exist_ok=True)
    all_rows = read_csv(PILOT / "下一步/54项工作标签.csv")
    chosen = [r for r in all_rows if r["A等级"] == r["B文字倾向"]]
    assert len(chosen) == 37
    labels, details, exports = [], [], {}
    for project, language, stem in [("imba", "js", "imba"), ("scikit-learn", "python", "scikit")]:
        src = ROOT / f"dataset/coverage_extremes_loc10_per_cell3/sample/selected/{language}/{stem}.json"
        original = json.loads(src.read_text())
        evpath = ROOT / f"eval_results/{language}/deepseek-v4.1-flash_coverage_extremes_source_only_original_20261207/original/{stem}/evaluated_results.json"
        evaluations = json.loads(evpath.read_text())
        selected = []
        for r in chosen:
            if r["项目"] != project:
                continue
            key = (r["源文件"], int(r["起始行"]))
            record = next(x for x in original if (x["src_file"], x["start_line"]) == key)
            evaluated = next(x for x in evaluations if (x["src_file"], x["start_line"]) == key)
            assert record["code"] == evaluated["code"]
            level = r["A等级"]
            selected.append({**record, "difficulty_annotation": {
                "task_id": r["编号"], "level": level, "status": "final",
                "rule": "A等级与B明确等级或文字倾向同级，用户选定该37项为最终子集",
                "b_original_level": r["B原等级"], "b_text_tendency": r["B文字倾向"]}})
            labels.append({**r, "最终等级": level, "状态": "最终标注"})
            e = evaluated["evaluation"]
            tests = e.get("test_summary") or {}
            ran = tests.get("total", 0) > tests.get("skipped", 0)
            cov = (e.get("coverage") or {}).get("target_function") or {}
            d = {"编号":r["编号"],"项目":project,"等级":level,"函数":r["函数"],
                 "编译通过":bool(e.get("compile_pass")),"运行用例":ran,
                 "套件全通过":bool(e.get("test_pass")) and ran,
                 "评估秒":e.get("duration_seconds"),
                 "生成秒":(evaluated.get("mini_swe_agent") or {}).get("time_seconds"),
                 "结果路径":str(evpath.relative_to(ROOT))}
            for m in ["line", "branch"]:
                counts = cov.get(m) or {}
                total, covered = counts.get("total"), counts.get("covered")
                rate = covered/total*100 if total and covered is not None else None
                d[m+"_total"],d[m+"_covered"],d[m+"_pct"]=total,covered,rate
                d[m+"_effective_pct"]=rate if d["套件全通过"] else (0 if total else None)
            details.append(d)
        file = OUT / (stem+".json")
        file.write_text(json.dumps(selected,ensure_ascii=False,indent=2)+"\n")
        exports[file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
    write_csv("最终37项标签.csv",labels)
    write_csv("已有试点逐函数结果.csv",details)
    stats=[]
    for project in ["全部","imba","scikit-learn"]:
        for level in ["基础","进阶","挑战"]:
            group=[r for r in details if (project=="全部" or r["项目"]==project) and r["等级"]==level]
            stats.append({"项目":project,"等级":level,"任务数":len(group),
                "编译通过数":sum(r["编译通过"] for r in group),
                "套件全通过数":sum(r["套件全通过"] for r in group),
                **{m:median(vals) if (vals:=[r[m] for r in group if r[m] is not None]) else None
                   for m in ["line_pct","branch_pct","branch_effective_pct","生成秒","评估秒"]}})
    write_csv("已有试点分层统计.csv",stats)
    (OUT/"manifest.json").write_text(json.dumps({
        "decision_date":"2026-12-08","selection":"仅双方同级37项，采用B明确等级或理由中的倾向",
        "counts":{"基础":3,"进阶":31,"挑战":3},"selected":37,"excluded":17,
        "files_sha256":exports,
        "annotation_inputs_sha256":{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(PILOT.glob("标注者*/标注*.csv"))}},ensure_ascii=False,indent=2)+"\n")
    assert len(labels)==len(details)==37
    print(json.dumps(stats,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
