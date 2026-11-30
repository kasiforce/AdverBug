import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
GENERATED = ROOT / "results/qwen38_flash_source_only_python"
OUTPUT = Path(__file__).resolve().parent / "original"
STATUS = Path(__file__).resolve().parent / "eval_status.json"


def now():
    return datetime.now(timezone.utc).isoformat()


def save(data):
    temporary = STATUS.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.replace(STATUS)


def main():
    source_status = json.loads((GENERATED / "python_status.json").read_text())
    projects = []
    for source in source_status["projects"]:
        if source["state"] != "finished":
            raise RuntimeError(f"Generation has not finished: {source['project']}")
        dataset = GENERATED / f"{source['project']}_with_tests.json"
        rows = json.loads(dataset.read_text())
        if len(rows) != source["targets"]:
            raise RuntimeError(f"Target count mismatch: {source['project']}")
        projects.append({
            "project": source["project"],
            "targets": len(rows),
            "image": source["image"],
            "input": str(dataset),
            "state": "pending",
        })
    OUTPUT.mkdir(parents=True, exist_ok=True)
    status = {
        "pid": os.getpid(),
        "started_at": now(),
        "state": "running",
        "code_variant": "original",
        "model_source": "qwen3.8-flash",
        "input_scenario": "source-code-only",
        "projects": projects,
    }
    save(status)
    for item in projects:
        project = item["project"]
        item.update(state="running", started_at=now())
        save(status)
        print(f"{now()} START {project} ({item['targets']} targets)", flush=True)
        command = [
            sys.executable, str(ROOT / "eval/eval_py.py"),
            "--data-file", item["input"],
            "--image", item["image"],
            "--output-dir", str(OUTPUT / project),
            "--workers", "2",
            "--timeout", "1200",
            "--test-timeout", "60",
            "--resume",
            "--keep-logs",
        ]
        with (OUTPUT / f"{project}_batch.log").open("a") as log:
            child = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            item["pid"] = child.pid
            save(status)
            returncode = child.wait()
        item.update(state="finished" if returncode == 0 else "failed", returncode=returncode, finished_at=now())
        summary_path = OUTPUT / project / "summary.json"
        if summary_path.exists():
            summary = json.loads(summary_path.read_text())
            item["evaluated"] = summary.get("evaluated_count")
            item["compile_pass"] = summary.get("compile_pass_count")
            item["test_pass"] = summary.get("test_pass_count")
        save(status)
        print(f"{now()} END {project}: {item['state']}", flush=True)
    status.update(state="finished", finished_at=now())
    save(status)


if __name__ == "__main__":
    main()
