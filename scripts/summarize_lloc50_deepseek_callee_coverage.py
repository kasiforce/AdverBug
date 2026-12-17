"""Task-macro line and branch coverage of direct same-project callees."""

import csv
import json
import sys
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
from run_lloc50_deepseek_callee_coverage import instance_id, OUTPUT  # noqa: E402
from summarize_lloc50_deepseek_source_metrics import PROJECTS, select_project  # noqa: E402


def score(item, result, kind):
    called = result.get("called_function_coverage") or {}
    candidates = int(called.get("candidate_called_function_count") or 0)
    static_known = int(item.get("resolved_project_callee_count") or 0)
    if candidates == 0 and static_known == 0 and result.get("compile_pass") is True:
        return None, "no_called_functions"
    if result.get("compile_pass") is not True or result.get("timeout") or result.get("run_status") == "error":
        return 0.0, "compile_or_execution_failed"
    metric = called.get(kind) or {}
    total = metric.get("total")
    covered = metric.get("covered")
    matched = int(called.get("matched_function_count") or 0)
    unmatched = int(called.get("unmatched_function_count") or 0)
    if isinstance(total, (int, float)) and total > 0 and isinstance(covered, (int, float)):
        return covered / total, "partial_report" if unmatched else "measured"
    if total == 0 and matched > 0 and unmatched == 0:
        return None, "no_coverable_lines_or_branches"
    return 0.0, "no_valid_coverage_report"


def summarize(rows):
    result = {"targets": len(rows), "completed": sum(row["status"] != "pending" for row in rows),
              "candidate_called_functions": sum(row["candidate_called_functions"] or 0 for row in rows),
              "matched_called_functions": sum(row["matched_called_functions"] or 0 for row in rows),
              "unmatched_called_functions": sum(row["unmatched_called_functions"] or 0 for row in rows)}
    for kind in ("line", "branch"):
        eligible = [row[f"{kind}_rate"] for row in rows if row[f"{kind}_rate"] is not None]
        result[kind] = {
            "eligible_tasks": len(eligible),
            "mean_rate": sum(eligible) / len(eligible) if eligible else None,
            "status_counts": dict(Counter(row[f"{kind}_status"] for row in rows)),
        }
    return result


def main():
    rows = []
    for language, projects in PROJECTS.items():
        for project in projects:
            _, items = select_project(language, project)
            for index, item in enumerate(items):
                result_path = OUTPUT / language / project / "runs" / instance_id(language, index, item) / "result.json"
                result = json.loads(result_path.read_text()) if result_path.exists() else None
                called = (result or {}).get("called_function_coverage") or {}
                row = {
                    "language": language, "project": project, "target_index": index,
                    "src_file": item.get("src_file"), "name": item.get("name"),
                    "status": "pending" if result is None else result.get("run_status", "completed"),
                    "static_resolved_callees": item.get("resolved_project_callee_count"),
                    "candidate_called_functions": called.get("candidate_called_function_count"),
                    "matched_called_functions": called.get("matched_function_count"),
                    "unmatched_called_functions": called.get("unmatched_function_count"),
                    "result_file": str(result_path.relative_to(ROOT)) if result_path.exists() else None,
                }
                for kind in ("line", "branch"):
                    rate, status = score(item, result, kind) if result is not None else (None, "pending")
                    row[f"{kind}_rate"] = rate
                    row[f"{kind}_status"] = status
                rows.append(row)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "task_coverage.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    with (OUTPUT / "task_coverage.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = {
        "definition": "Within task, covered/total over uniquely matched direct same-project callees; across tasks, arithmetic mean",
        "partial_reports": "Use measured callees only and report unmatched callee count separately",
        "overall": summarize(rows),
        "languages": {language: summarize([row for row in rows if row["language"] == language])
                      for language in PROJECTS},
        "projects": {f"{language}/{project}": summarize([
            row for row in rows if row["language"] == language and row["project"] == project])
            for language, projects in PROJECTS.items() for project in projects},
    }
    (OUTPUT / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"overall": report["overall"], "languages": report["languages"]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
