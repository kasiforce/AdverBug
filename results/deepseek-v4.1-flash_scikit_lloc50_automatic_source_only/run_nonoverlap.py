"""Run new LLOC>=50 targets and merge identical existing DeepSeek tests."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).resolve().parent
BASE = ROOT / "analysis_artifacts/lloc50_python_pilot/automatic_policy/scikit.json"
PREVIOUS = [ROOT / f"results/{name}/scikit.json" for name in (
    "deepseek-v4.1-flash_scikit_lloc30_automatic_source_only",
    "deepseek-v4.1-flash_scikit_lloc30_source_only",
)]
FIELDS = ("generated_tests", "generated_test_files", "generated_config_files", "mini_swe_agent")


def key(row):
    return row["src_file"], row.get("class_name") or "", row["name"], row["start_line"]


def merge():
    rows = json.loads(BASE.read_text())
    previous = {}
    for path in PREVIOUS:
        for row in json.loads(path.read_text()):
            if row.get("generated_tests") and (row.get("mini_swe_agent") or {}).get("exit_status") == "Submitted":
                previous.setdefault(key(row), []).append((row, path))
    fresh_path = OUTPUT / "new_functions.json"
    fresh = {key(r): r for r in json.loads(fresh_path.read_text())} if fresh_path.exists() else {}
    reused = 0
    for row in rows:
        matches = [(r, p) for r, p in previous.get(key(row), []) if r["code"] == row["code"]]
        if matches:
            result, path = matches[0]
            row["generation_reuse"] = {"source": str(path), "identical_code": True}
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
