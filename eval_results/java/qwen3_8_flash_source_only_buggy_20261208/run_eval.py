"""Evaluate Qwen Java tests against the saved AdverBug mutations."""

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RUN_DIR = Path(__file__).resolve().parent
GENERATED = ROOT / "results/qwen38_flash_source_only"
BUGS = ROOT / "test_results/java"

PROJECTS = (
    ("flink", "flink", "remaining_luna_nano_serial_20261124", "flink", "adverbug-flink-check:latest"),
    ("ofdrw", "ofdrw", "ofdrw_specification_restricted_gpt_20261102", "ofdrw", "java-repo-ofdrw:latest"),
    ("parquet", "parquet-java", "parquet_specification_restricted_gpt_20261102", "parquet", "java-repo-parquet-java:latest"),
    ("thymeleaf", "thymeleaf", "adver_100", "leaf", "java-repo-thymeleaf:latest"),
    ("TwelveMonkeys", "TwelveMonkeys", "adver_100", "TwelveMonkeys", "java-repo-twelvemonkeys:latest"),
    ("undertow", "undertow", "remaining_luna_nano_20261123", "undertow", "java-repo-undertow:latest"),
)


def main() -> int:
    status = []
    for project, bug_project, bug_run, test_project, image in PROJECTS:
        data_file = GENERATED / f"{test_project}_with_tests.json"
        bug_file = BUGS / bug_project / bug_run / "final_results.json"
        tests = json.loads(data_file.read_text(encoding="utf-8"))
        bugs = json.loads(bug_file.read_text(encoding="utf-8"))
        by_target = {}
        for bug in bugs:
            key = (bug["src_file"], bug["full_class_name"], bug["method_key"])
            if key in by_target:
                raise ValueError(f"Duplicate bug target in {project}: {key}")
            by_target[key] = bug
        file_methods = {(bug["src_file"], bug["method_key"]) for bug in bugs}
        for test in tests:
            key = (test["src_file"], test["full_class_name"], test["method_key"])
            if (test["src_file"], test["method_key"]) in file_methods and key not in by_target:
                raise ValueError(f"Class mismatch in {project}: {key}")
        output_dir = RUN_DIR / project
        output_dir.mkdir(parents=True, exist_ok=True)
        command = [
            sys.executable, str(ROOT / "eval/eval_java.py"),
            "--data-file", str(data_file),
            "--bug-data-file", str(bug_file),
            "--image", image,
            "--output-dir", str(output_dir),
            "--workers", "2",
            "--timeout", "1200",
            "--keep-logs",
            "--resume",
        ]
        print(f"START {project}", flush=True)
        with (RUN_DIR / f"{project}.log").open("a", encoding="utf-8") as log:
            result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=False)
        record = {"project": project, "returncode": result.returncode, "command": command}
        summary_file = output_dir / "summary.json"
        if summary_file.is_file():
            record["summary"] = json.loads(summary_file.read_text(encoding="utf-8"))
        status.append(record)
        (RUN_DIR / "run_status.json").write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
        print(f"END {project}: {result.returncode}", flush=True)
    return int(any(item["returncode"] for item in status))


if __name__ == "__main__":
    raise SystemExit(main())
