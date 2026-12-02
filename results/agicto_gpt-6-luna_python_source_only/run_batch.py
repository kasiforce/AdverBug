"""Generate Python tests from source code with Agicto gpt-6-luna."""

import json
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).resolve().parent
DATASET = ROOT / "dataset/loc_ge_100_out_3_loose/python"
PYTHON = Path("/tmp/adver-testgen-venv/bin/python")
RUNNER = ROOT / "mini-swe-agent/src/minisweagent/run/benchmarks/testgen.py"
BASE_CONFIG = ROOT / "mini-swe-agent/src/minisweagent/config/benchmarks/testgen_target_scoped.yaml"
MODEL_CONFIG = ROOT / "mini-swe-agent/agicto.yaml"
PROJECTS = {
    "llmgen_pdf_commenter": "adverbug-python-pdf-commenter:source-only",
    "sqlglot": "adverbug-sqlglot-check:latest",
    "textual": "adverbug-textual-check:latest",
    "darts": "adverbug-python-darts:loc100",
    "dowhy": "adverbug-python-dowhy:loc100",
    "llmgen_py_math-papers": "adverbug-python-math-papers:source-only",
    "plotly": "adverbug-plotly-check:latest",
    "jc": "adverbug-jc-check:latest",
    "sktime": "adverbug-sktime-check:latest",
    "scikit": "adverbug-python-scikit:loc100",
}


def save_status(status: dict) -> None:
    path = OUTPUT / "status.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(status, indent=2, ensure_ascii=False) + "\n")
    temporary.replace(path)


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    status = {
        "model": "gpt-6-luna",
        "input_scenario": "source-code-only",
        "started_at": timestamp(),
        "projects": {},
    }
    save_status(status)
    for name, image in PROJECTS.items():
        dataset = DATASET / f"{name}_specification.json"
        if not dataset.exists():
            dataset = DATASET / f"{name}.json"
        target_count = len(json.loads(dataset.read_text()))
        result_path = OUTPUT / f"{name}.json"
        command = [
            str(PYTHON), str(RUNNER),
            "--dataset", str(dataset),
            "--image", image,
            "--input-scenario", "source-code-only",
            "--workers", "2",
            "--output-dataset", str(result_path),
            "--output", str(OUTPUT / f"{name}_run"),
            "--config", str(BASE_CONFIG),
            "--config", str(MODEL_CONFIG),
            "--config", "environment.pull_timeout=600",
        ]
        (OUTPUT / f"{name}_command.json").write_text(json.dumps(command, indent=2) + "\n")
        status["projects"][name] = {
            "state": "running", "targets": target_count, "image": image,
            "command": command, "started_at": timestamp(),
        }
        save_status(status)
        print(f"START {name} ({target_count} functions)", flush=True)
        started = time.monotonic()
        with (OUTPUT / f"{name}_launcher.log").open("a") as log:
            result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=False)
        rows = json.loads(result_path.read_text()) if result_path.exists() else []
        counts = Counter(
            (row.get("mini_swe_agent") or {}).get("exit_status") or "pending"
            for row in rows
        )
        status["projects"][name].update(
            state="finished" if result.returncode == 0 else "failed",
            returncode=result.returncode,
            finished_at=timestamp(),
            elapsed_seconds=round(time.monotonic() - started, 1),
            statuses=dict(counts),
        )
        save_status(status)
        print(f"END {name}: exit={result.returncode}, statuses={dict(counts)}", flush=True)
    status["state"] = "finished" if all(
        item["state"] == "finished" for item in status["projects"].values()
    ) else "finished_with_errors"
    status["finished_at"] = timestamp()
    save_status(status)


if __name__ == "__main__":
    main()
