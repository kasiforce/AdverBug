"""Compare the buggy runs with the existing Qwen original-source evaluations."""

import json
from pathlib import Path


RUN_DIR = Path(__file__).resolve().parent
ORIGINAL = RUN_DIR.parent / "qwen3_8_flash_source_only_20261125" / "original"
PROJECTS = {
    "flink": "flink",
    "ofdrw": "ofdrw",
    "parquet": "parquet",
    "thymeleaf": "leaf",
    "TwelveMonkeys": "TwelveMonkeys",
    "undertow": "undertow",
}


def main() -> None:
    projects = {}
    for project, original_project in PROJECTS.items():
        buggy_file = RUN_DIR / project / "evaluated_results.json"
        summary_file = RUN_DIR / project / "summary.json"
        original_file = ORIGINAL / original_project / "evaluated_results.json"
        if not summary_file.exists():
            raise FileNotFoundError(f"Evaluation is not complete: {project}")
        buggy = json.loads(buggy_file.read_text(encoding="utf-8"))
        summary = json.loads(summary_file.read_text(encoding="utf-8"))
        original = json.loads(original_file.read_text(encoding="utf-8"))
        original_by_id = {
            item["mini_swe_agent"]["instance_id"]: item for item in original
        }
        targets = []
        for item in buggy:
            instance_id = item["mini_swe_agent"]["instance_id"]
            evaluation = item.get("evaluation") or {}
            original_evaluation = original_by_id[instance_id].get("evaluation") or {}
            outcome = evaluation.get("mutation_outcome")
            targets.append({
                "instance_id": instance_id,
                "src_file": item["src_file"],
                "class_name": item["full_class_name"],
                "method_key": item["method_key"],
                "bug_applied": evaluation.get("bug_applied"),
                "buggy_outcome": outcome,
                "original_compile_pass": original_evaluation.get("compile_pass"),
                "original_test_pass": original_evaluation.get("test_pass"),
                "confirmed_detection": outcome == "killed" and original_evaluation.get("test_pass") is True,
            })
        projects[project] = {
            "matched": summary["target_count"],
            "evaluated": summary["evaluated_count"],
            "mutation_outcomes": summary["mutation_outcomes"],
            "confirmed_detections": sum(item["confirmed_detection"] for item in targets),
            "baseline_failed_kills": sum(
                item["buggy_outcome"] == "killed" and not item["original_test_pass"]
                for item in targets
            ),
            "unclassified": sum(item["buggy_outcome"] is None for item in targets),
            "targets": targets,
        }
    output = {
        "definition": "Confirmed detection: original-source test passed and buggy-source test failed after the bug patch was applied.",
        "projects": projects,
        "totals": {
            key: sum(project[key] for project in projects.values())
            for key in ("matched", "evaluated", "confirmed_detections", "baseline_failed_kills", "unclassified")
        },
    }
    (RUN_DIR / "comparison_summary.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(output["totals"], ensure_ascii=False, indent=2))
    for name, project in projects.items():
        print(name, project["mutation_outcomes"], "confirmed", project["confirmed_detections"])


if __name__ == "__main__":
    main()
