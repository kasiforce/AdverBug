"""Pair DeepSeek source and bug test runs and summarize bug detection."""

import csv
import json
import sys
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
import eval_java  # noqa: E402


PY_TESTS = ROOT / "results/lloc50_cross_language/deepseek_flash_src/python"
PY_BUGS = ROOT / "test_results/lloc50_cross_language/history/python/lloc50_all_20261213"
PY_SOURCE_EVAL = ROOT / "eval_results/lloc50_cross_language/deepseek_flash_src_src/python"
PY_BUG_EVAL = ROOT / "eval_results/lloc50_cross_language/deepseek_flash_src_bug/python"
JAVA_SOURCE_EVAL = ROOT / "eval_results/lloc50_cross_language/deepseek_flash_src_src/java"
JAVA_BUG_EVAL = ROOT / "eval_results/lloc50_cross_language/deepseek_flash_src_bug/java"
OUTPUT = ROOT / "eval_results/lloc50_cross_language/deepseek_flash_src_bug"
PY_PROJECTS = ("jc", "sqlglot", "plotly", "textual", "dowhy", "darts", "sktime", "scikit")


def py_key(item):
    return tuple(item.get(key) for key in ("src_file", "class_name", "name", "start_line", "code"))


def python_rows():
    rows = []
    for project in PY_PROJECTS:
        tests = json.loads((PY_TESTS / f"{project}.json").read_text())
        sources = json.loads((PY_SOURCE_EVAL / project / "evaluated_results.json").read_text())
        bugs = json.loads((PY_BUGS / project / "final_results.json").read_text())
        by_test = {py_key(item): item for item in tests}
        by_source = {py_key(item): item for item in sources}
        if len(by_test) != len(tests) or len(by_source) != len(sources):
            raise ValueError(f"Duplicate Python target in {project}")
        for index, bug in enumerate(bugs, 1):
            key = py_key(bug)
            if key not in by_test or key not in by_source:
                raise ValueError(f"Missing Python test or source result: {project}/{index}")
            test = by_test[key]
            source = by_source[key]
            result_path = PY_BUG_EVAL / project / f"bug_{index:03d}" / "result.json"
            result = json.loads(result_path.read_text())
            if result["src_file"] != bug["src_file"] or result["name"] != bug["name"]:
                raise ValueError(f"Python bug result target differs: {project}/{index}")
            if result.get("patch_applied") is not True:
                raise ValueError(f"Python bug patch not applied: {project}/{index}")
            source_eval = source.get("evaluation") or {}
            source_pass = source_eval.get("test_pass") is True
            bug_summary = result.get("test_summary") or {}
            if result.get("test_exit_code") == 0 and bug_summary.get("total", 0) > 0:
                outcome = "test_pass"
            elif result.get("test_exit_code") == 1 and bug_summary.get("failures", 0) > 0:
                outcome = "test_fail"
            elif result.get("test_exit_code") == 5:
                outcome = "all_skipped"
            else:
                outcome = "inconclusive"
            rows.append({
                "language": "python", "project": project,
                "bug_source": str((PY_BUGS / project / "final_results.json").relative_to(ROOT)),
                "bug_index": index, "src_file": bug["src_file"],
                "method_key": bug.get("class_name") or "", "name": bug["name"],
                "start_line": bug.get("start_line"), "test_file": test.get("test_file"),
                "source_test_instance": source_eval.get("instance_id"),
                "source_test_pass": source_pass,
                "source_test_total": (source_eval.get("test_summary") or {}).get("total"),
                "bug_test_outcome": outcome,
                "bug_test_total": bug_summary.get("total"),
                "detected": source_pass and outcome == "test_fail",
                "bug_result": str(result_path.relative_to(ROOT)),
            })
    return rows


def java_rows():
    rows = []
    manifest = json.loads((JAVA_BUG_EVAL / "manifest.json").read_text())
    source_cache = {}
    bug_cache = {}
    for record in manifest:
        project = record["project"]
        bug_path = ROOT / record["bug_file"]
        bug_cache.setdefault(bug_path, json.loads(bug_path.read_text()))
        bug = bug_cache[bug_path][record["bug_index"] - 1]
        if record["status"] == "matched":
            source_cache.setdefault(project, json.loads(
                (JAVA_SOURCE_EVAL / project / "evaluated_results.json").read_text()))
            candidates, _ = eval_java.attach_bug_patches(source_cache[project], [bug])
            exact = [item for item in candidates if item["code"] == bug["code"]]
            if len(exact) != 1:
                raise ValueError(f"Java source test match differs: {record['source']}/{record['bug_index']}")
            source = exact[0]
            result_path = JAVA_BUG_EVAL / record["source"] / f"bug_{record['bug_index']:03d}" / "result.json"
            result = json.loads(result_path.read_text())
            if result["src_file"] != bug["src_file"] or result["method_key"] != bug["method_key"]:
                raise ValueError(f"Java bug result target differs: {record['source']}/{record['bug_index']}")
            if result.get("bug_patch_exit_code") != 0:
                raise ValueError(f"Java bug patch not applied: {record['source']}/{record['bug_index']}")
            source_eval = source.get("evaluation") or {}
            source_pass = source_eval.get("test_pass") is True
            outcome = result["outcome"]
            test_file = source.get("test_file")
            source_instance = source_eval.get("instance_id")
            source_total = (source_eval.get("test_summary") or {}).get("total")
            bug_total = (result.get("test_summary") or {}).get("total")
            result_relative = str(result_path.relative_to(ROOT))
        else:
            source_pass = None
            outcome = "no_matching_test"
            test_file = source_instance = source_total = bug_total = result_relative = None
        rows.append({
            "language": "java", "project": project, "bug_source": record["bug_file"],
            "bug_index": record["bug_index"], "src_file": bug.get("src_file"),
            "method_key": bug.get("method_key"), "name": bug.get("name"),
            "start_line": bug.get("start_line"), "test_file": test_file,
            "source_test_instance": source_instance, "source_test_pass": source_pass,
            "source_test_total": source_total, "bug_test_outcome": outcome,
            "bug_test_total": bug_total,
            "detected": source_pass is True and outcome == "test_fail",
            "bug_result": result_relative,
        })
    return rows


def summarize(rows):
    counts = Counter()
    outcomes = Counter()
    for row in rows:
        counts["bug_total"] += 1
        if row["bug_test_outcome"] == "no_matching_test":
            counts["unmatched"] += 1
            continue
        counts["matched"] += 1
        counts["source_pass"] += row["source_test_pass"] is True
        counts["detected"] += row["detected"] is True
        outcomes[row["bug_test_outcome"]] += 1
    return {
        **dict(counts),
        "detection_rate_among_source_passing": counts["detected"] / counts["source_pass"] if counts["source_pass"] else None,
        "detection_rate_among_matched": counts["detected"] / counts["matched"] if counts["matched"] else None,
        "bug_outcomes": dict(outcomes),
    }


def main():
    rows = python_rows() + java_rows()
    if len(rows) != 229:
        raise ValueError(f"Expected 229 bug records, found {len(rows)}")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "target_results.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    with (OUTPUT / "target_results.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "definition": "source_test_pass == true and bug_test_outcome == test_fail",
        "denominator": "matched bug records whose DeepSeek test passes on source code",
        "overall": summarize(rows),
        "by_language": {language: summarize([row for row in rows if row["language"] == language])
                        for language in ("python", "java")},
        "by_project": {f"{language}/{project}": summarize([
            row for row in rows if row["language"] == language and row["project"] == project])
            for language, project in sorted({(row["language"], row["project"]) for row in rows})},
        "by_bug_source": {source: summarize([row for row in rows if row["bug_source"] == source])
                          for source in sorted({row["bug_source"] for row in rows})},
    }
    (OUTPUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
