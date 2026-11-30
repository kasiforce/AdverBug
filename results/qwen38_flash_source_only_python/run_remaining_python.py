import json
import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "results/qwen38_flash_source_only_python"
DATASETS = ROOT / "dataset/loc_ge_100_out_3_loose/python"
PROJECTS = [
    ("llmgen_pdf_commenter", "adverbug-python-pdf-commenter:source-only"),
    ("sqlglot", "adverbug-sqlglot-check:latest"),
    ("textual", "adverbug-textual-check:latest"),
    ("llmgen_py_math-papers", "adverbug-python-math-papers:source-only"),
    ("darts", "adverbug-python-darts:loc100"),
    ("dowhy", "adverbug-python-dowhy:loc100"),
    ("jc", "adverbug-jc-check:latest"),
    ("plotly", "adverbug-plotly-check:latest"),
    ("sktime", "adverbug-sktime-check:latest"),
    ("scikit", "adverbug-python-scikit:loc100"),
]


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def save_status(status):
    path = OUTPUT / "python_status.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(status, indent=2) + "\n")
    temporary.replace(path)


def main():
    os.chdir(ROOT)
    load_dotenv(ROOT / ".env.qwen")
    os.environ["OPENAI_API_KEY"] = os.environ["QWEN_API_KEY"]
    os.environ["MSWEA_GLOBAL_CONFIG_DIR"] = "/tmp/adver-qwen-config"
    os.environ["MSWEA_COST_TRACKING"] = "ignore_errors"
    os.environ["PYTHONPATH"] = str(ROOT / "mini-swe-agent/src")
    api_base = os.getenv("QWEN_API_BASE") or os.getenv("QWEN_BASE_URL") or "https://dashscope.aliyuncs.com/compatible-mode/v1"
    status = {"pid": os.getpid(), "model": "qwen3.8-flash", "input_scenario": "source-code-only", "started_at": timestamp(), "state": "running", "projects": []}
    for project, image in PROJECTS:
        dataset = DATASETS / f"{project}_specification.json"
        if not dataset.exists():
            dataset = DATASETS / f"{project}.json"
        entries = json.loads(dataset.read_text())
        subprocess.run(["docker", "image", "inspect", image], stdout=subprocess.DEVNULL, check=True)
        status["projects"].append({"project": project, "dataset": str(dataset), "image": image, "targets": len(entries), "state": "pending"})
    save_status(status)
    for item in status["projects"]:
        project = item["project"]
        item.update(state="running", started_at=timestamp())
        save_status(status)
        print(f"{timestamp()} START {project} ({item['targets']} targets)", flush=True)
        result_path = OUTPUT / f"{project}_with_tests.json"
        command = [sys.executable, "-m", "minisweagent.run.benchmarks.testgen", "--dataset", item["dataset"], "--image", item["image"], "--model", "openai/qwen3.8-flash", "--input-scenario", "source-code-only", "--workers", "1", "--output-dataset", str(result_path), "--output", str(OUTPUT / f"{project}_run"), "-c", str(ROOT / "mini-swe-agent/src/minisweagent/config/benchmarks/testgen_target_scoped.yaml"), "-c", f"model.model_kwargs.api_base={api_base}"]
        with (OUTPUT / f"{project}_batch.log").open("a") as log:
            child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            item["pid"] = child.pid
            save_status(status)
            returncode = child.wait()
        item.update(state="finished" if returncode == 0 else "failed", returncode=returncode, finished_at=timestamp())
        if result_path.exists():
            results = json.loads(result_path.read_text())
            item["exit_statuses"] = dict(Counter(e.get("mini_swe_agent", {}).get("exit_status", "pending") for e in results))
            item["targets_with_tests"] = sum(bool(e.get("generated_test_files")) for e in results)
        save_status(status)
        print(f"{timestamp()} END {project}: {item}", flush=True)
    status.update(state="finished", finished_at=timestamp())
    save_status(status)


if __name__ == "__main__":
    main()
