"""Summarize DeepSeek source-code evaluation across Python, Java, and JavaScript."""

import json
import statistics
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
from summarize_java import _add_totals, _empty_totals, _execution_passed, render_metrics  # noqa: E402
from summarize_lloc50_deepseek_corrected import (  # noqa: E402
    PROJECTS, SOURCE, load_results,
)


def select_project(language, project):
    return load_results(SOURCE / language / project)


def totals_for(items):
    totals = _empty_totals()
    totals["targets"] = len(items)
    for item in items:
        evaluation = item.get("evaluation") or {}
        syntax = (evaluation.get("syntax") or item.get("syntax_evaluation") or {})
        totals["syntax_passed"] += syntax.get("correct") is True
        totals["compile_passed"] += evaluation.get("compile_pass") is True
        totals["execution_passed"] += _execution_passed(evaluation)
        totals["test_passed"] += evaluation.get("test_pass") is True
        if str(item.get("target_type") or "").lower() == "source_file":
            continue
        totals["function_targets"] += 1
        target = (evaluation.get("coverage") or {}).get("target_function") or {}
        if not target.get("matched_methods"):
            continue
        totals["function_reports"] += 1
        for kind in ("line", "branch"):
            metric = target.get(kind) or {}
            total = int(metric.get("total", 0))
            covered = int(metric.get("covered", 0))
            if not 0 <= covered <= total:
                raise ValueError(f"Invalid {kind} coverage: {item.get('src_file')} {item.get('name')}")
            totals[f"function_{kind}_total"] += total
            totals[f"function_{kind}_covered"] += covered
    return totals


def task_mean_coverage(items):
    rates = {"line": [], "branch": []}
    zero_imputed = {"line": 0, "branch": 0}
    zero_denominator_excluded = {"line": 0, "branch": 0}
    for item in items:
        evaluation = item.get("evaluation") or {}
        target = ((evaluation.get("coverage") or {})
                  .get("target_function") or {})
        test_summary = evaluation.get("test_summary") or {}
        usable = (evaluation.get("compile_pass") is True
                  and test_summary.get("total", 0) > 0
                  and bool(target.get("matched_methods")))
        if not usable:
            for kind in rates:
                rates[kind].append(0.0)
                zero_imputed[kind] += 1
            continue
        for kind in rates:
            metric = target.get(kind) or {}
            total = metric.get("total")
            covered = metric.get("covered")
            if isinstance(total, (int, float)) and total > 0 and isinstance(covered, (int, float)):
                rates[kind].append(covered / total)
            elif total == 0:
                zero_denominator_excluded[kind] += 1
            else:
                rates[kind].append(0.0)
                zero_imputed[kind] += 1
    return {kind: {"tasks": len(values), "mean_rate": statistics.mean(values) if values else None,
                   "zero_imputed": zero_imputed[kind],
                   "zero_denominator_excluded": zero_denominator_excluded[kind]}
            for kind, values in rates.items()}


def main(source=SOURCE):
    output = source / "source_metrics.json"
    corrected_totals = _empty_totals()
    corrected_entries = []
    languages = {}
    projects = {}
    for language, names in PROJECTS.items():
        language_totals = _empty_totals()
        language_entries = []
        for project in names:
            selected = load_results(source / language / project)
            corrected_entries.extend(selected)
            language_entries.extend(selected)
            project_totals = totals_for(selected)
            _add_totals(language_totals, project_totals)
            projects[f"{language}/{project}"] = {
                **render_metrics(project_totals, include_file_coverage=False),
                "task_mean_coverage": task_mean_coverage(selected),
            }
        _add_totals(corrected_totals, language_totals)
        languages[language] = {
            **render_metrics(language_totals, include_file_coverage=False),
            "task_mean_coverage": task_mean_coverage(language_entries),
        }
    report = {
        "scope": f"{source.name} generated tests on original source code, evaluated targets only",
        "definitions": {
            "compilation": "evaluation.compile_pass is true",
            "execution": "compiled, produced a parseable test report, and had zero runtime errors; assertion failures are allowed",
            "tests": "evaluation.test_pass is true",
            "function_coverage": "Target function micro-average: sum(covered lines or branches) / sum(total lines or branches) for targets with matched coverage reports",
            "task_mean_coverage": "Arithmetic mean of each target's covered/total rate; missing tests, compilation or execution failures, and missing or unusable reports count as zero; known zero-denominator targets are excluded for that metric",
            "corrections": "Only evaluations matched to current generated tests are included",
        },
        "granularity": "function",
        "called_function_coverage": {
            "status": "not_measured",
            "line": None,
            "branch": None,
            "reason": "These source evaluation records contain target-function coverage only",
        },
        "coverage_policy": {
            "within_task": "Union coverage from all generated test files; count each covered line or branch once",
            "within_granularity": "Arithmetic mean of task coverage rates",
            "across_granularity": "Equal-weight arithmetic mean of available function, file, and module granularity rates",
            "no_test_or_no_execution": "Zero for applicable coverage metrics",
            "assertion_failure_with_valid_report": "Use measured coverage",
            "zero_branch_denominator": "Exclude from branch mean",
            "no_called_functions": "Exclude from called-function coverage means; determine from source call inventory, not a missing report",
        },
        "overall": {**render_metrics(corrected_totals, include_file_coverage=False),
                    "task_mean_coverage": task_mean_coverage(corrected_entries)},
        "languages": languages,
        "projects": projects,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"overall": report["overall"],
                      "languages": languages}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
    main(SOURCE.parent / "gpt_6_luna_src_src")
