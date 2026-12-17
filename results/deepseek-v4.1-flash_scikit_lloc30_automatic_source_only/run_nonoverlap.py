"""Generate only new targets and reuse identical previously generated functions."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).resolve().parent
BASE = ROOT / "analysis_artifacts/lloc30_python_pilot/automatic_policy/scikit.json"
PREVIOUS = ROOT / "results/deepseek-v4.1-flash_scikit_lloc30_source_only/scikit.json"
FIELDS = ("generated_tests", "generated_test_files", "generated_config_files", "mini_swe_agent")


def key(row):
    return row["src_file"], row.get("class_name") or "", row["name"], row["start_line"]


def merge():
    rows = json.loads(BASE.read_text())
    previous = {key(row): row for row in json.loads(PREVIOUS.read_text())}
    fresh_path = OUTPUT / "new_functions.json"
    fresh = {key(row): row for row in json.loads(fresh_path.read_text())} if fresh_path.exists() else {}
    reused = 0
    for row in rows:
        old = previous.get(key(row))
        if (old and old["code"] == row["code"] and old.get("generated_tests")
                and (old.get("mini_swe_agent") or {}).get("exit_status") == "Submitted"):
            result = old
            row["generation_reuse"] = {"source": str(PREVIOUS), "identical_code": True}
            reused += 1
        else:
            result = fresh.get(key(row), {})
        for field in FIELDS:
            if field in result:
                row[field] = result[field]
    temp = OUTPUT / "scikit.json.tmp"
    temp.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(OUTPUT / "scikit.json")
    print(f"Merged {len(rows)} targets; reused {reused}; processed "
          f"{sum(isinstance(r.get('mini_swe_agent'), dict) for r in rows)}", flush=True)


if __name__ == "__main__":
    merge()
    command = [
        sys.executable, str(ROOT / "mini-swe-agent/src/minisweagent/run/benchmarks/testgen.py"),
        "--dataset", str(OUTPUT / "new_targets.json"),
        "--image", "adverbug-python-scikit:loc100",
        "--language", "python", "--input-scenario", "source-code-only",
        "--workers", "4", "--model", "deepseek/deepseek-flash", "--model-class", "litellm",
        "--output-dataset", str(OUTPUT / "new_functions.json"),
        "--output", str(OUTPUT / "run"),
        "--config", str(ROOT / "mini-swe-agent/src/minisweagent/config/benchmarks/testgen_target_scoped.yaml"),
        "--config", "environment.pull_timeout=600",
    ]
    (OUTPUT / "command.json").write_text(json.dumps(command, indent=2) + "\n", encoding="utf-8")
    try:
        result = subprocess.run(command, cwd=ROOT)
    finally:
        merge()
    sys.exit(result.returncode)
