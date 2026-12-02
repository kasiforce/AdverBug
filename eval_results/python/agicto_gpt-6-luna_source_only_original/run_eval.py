"""Evaluate Agicto gpt-6-luna Python tests against original source."""

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RUN_ROOT = Path(__file__).resolve().parent
GENERATED = ROOT / "results/agicto_gpt-6-luna_python_source_only"
OUTPUT = RUN_ROOT / "original"
PROJECTS = {
    "llmgen_pdf_commenter": ("adverbug-python-pdf-commenter:source-only", 2),
    "sqlglot": ("adverbug-sqlglot-check:latest", 2),
    "textual": ("adverbug-textual-check:latest", 2),
    "darts": ("adverbug-python-darts:loc100", 2),
    "dowhy": ("adverbug-python-dowhy:loc100", 2),
    "llmgen_py_math-papers": ("adverbug-python-math-papers:source-only", 2),
    "plotly": ("adverbug-plotly-check:latest", 2),
    "jc": ("adverbug-jc-check:latest", 2),
    "sktime": ("adverbug-sktime-eval-dl-serial:latest", 1),
    "scikit": ("adverbug-python-scikit:loc100", 2),
}
METRICS = ("target_count", "evaluated_count", "compile_pass_count", "test_pass_count", "exec_count")


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_status(status: dict) -> None:
    path = RUN_ROOT / "status.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    status_path = RUN_ROOT / "status.json"
    if status_path.exists():
        status = json.loads(status_path.read_text())
    else:
        status = {
            "model": "gpt-6-luna",
            "input_scenario": "source-code-only",
            "code_variant": "original",
            "started_at": timestamp(),
            "projects": {},
        }
    status["state"] = "running"
    save_status(status)

    for name, (image, workers) in PROJECTS.items():
        data_file = GENERATED / f"{name}.json"
        rows = json.loads(data_file.read_text())
        assert rows and all(
            (row.get("mini_swe_agent") or {}).get("exit_status") == "Submitted"
            for row in rows
        ), f"Incomplete generated tests for {name}"
        prior = status["projects"].get(name, {})
        summary_path = OUTPUT / name / "summary.json"
        if prior.get("state") == "finished" and summary_path.exists():
            continue
        command = [
            sys.executable,
            str(ROOT / "eval/eval_py.py"),
            "--data-file", str(data_file),
            "--image", image,
            "--output-dir", str(OUTPUT / name),
            "--workers", str(workers),
            "--timeout", "1200",
            "--test-timeout", "60",
            "--resume",
            "--keep-logs",
        ]
        status["projects"][name] = {
            "state": "running", "targets": len(rows), "image": image,
            "workers": workers, "command": command, "started_at": timestamp(),
        }
        save_status(status)
        print(f"START {name} ({len(rows)} targets)", flush=True)
        with (RUN_ROOT / f"{name}_eval.log").open("a") as log:
            result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=False)
        summary = json.loads(summary_path.read_text()) if summary_path.exists() else None
        status["projects"][name].update(
            state="finished" if result.returncode == 0 and summary else "failed",
            returncode=result.returncode,
            finished_at=timestamp(),
            summary=summary,
        )
        save_status(status)
        print(f"END {name}: exit={result.returncode}", flush=True)

    totals = {
        field: sum((project.get("summary") or {}).get(field, 0) for project in status["projects"].values())
        for field in METRICS
    }
    status.update(
        state="finished" if len(status["projects"]) == len(PROJECTS) and all(
            project["state"] == "finished" for project in status["projects"].values()
        ) else "finished_with_errors",
        finished_at=timestamp(),
        totals=totals,
    )
    save_status(status)
    (RUN_ROOT / "summary.json").write_text(
        json.dumps({"model": "gpt-6-luna", "code_variant": "original", "totals": totals}, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
