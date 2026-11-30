import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RUN_ROOT = Path(__file__).resolve().parent
OUTPUT = RUN_ROOT / "original"
GENERATED = ROOT / "results/qwen38_flash_source_only"


def now():
    return datetime.now(timezone.utc).isoformat()


def save(status):
    path = RUN_ROOT / "qwen_eval_status.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(status, indent=2) + "\n")
    temporary.replace(path)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    generation = json.loads((GENERATED / "remaining_java_status.json").read_text())
    projects = [{"project": "parquet", "image": "java-repo-parquet-java:latest"}] + generation["projects"]
    status = {"model": "qwen3.8-flash", "code_variant": "original", "pid": os.getpid(), "state": "running", "started_at": now(), "projects": []}
    for item in projects:
        project = item["project"]
        data = GENERATED / f"{project}_with_tests.json"
        entries = json.loads(data.read_text())
        subprocess.run(["docker", "image", "inspect", item["image"]], stdout=subprocess.DEVNULL, check=True)
        status["projects"].append({"project": project, "image": item["image"], "input": str(data), "output": str(OUTPUT / project), "targets": len(entries), "state": "pending"})
    save(status)
    for item in status["projects"]:
        project = item["project"]
        item.update(state="running", started_at=now())
        command = [sys.executable, str(ROOT / "eval/eval_java.py"), "--data-file", item["input"], "--image", item["image"], "--output-dir", item["output"], "--workers", "1", "--timeout", "1200", "--keep-logs", "--keep-individual-xml", "--resume"]
        item["command"] = command
        print(f"{now()} START {project}: {item['targets']} targets, original source", flush=True)
        with (RUN_ROOT / f"qwen_{project}_eval.log").open("a") as log:
            child = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            item["pid"] = child.pid
            save(status)
            returncode = child.wait()
        item.update(state="finished" if returncode == 0 else "failed", returncode=returncode, finished_at=now())
        summary = Path(item["output"]) / "summary.json"
        if summary.exists():
            item["summary"] = json.loads(summary.read_text())
        save(status)
        print(f"{now()} END {project}: returncode={returncode}", flush=True)
    totals = {key: sum(item.get("summary", {}).get(key, 0) for item in status["projects"]) for key in ["target_count", "evaluated_count", "compile_pass_count", "test_pass_count", "exec_count"]}
    (RUN_ROOT / "qwen_evaluation_summary.json").write_text(json.dumps({"model": "qwen3.8-flash", "code_variant": "original", "totals": totals, "projects": status["projects"]}, indent=2) + "\n")
    status.update(state="finished" if all(item["state"] == "finished" for item in status["projects"]) else "finished_with_errors", finished_at=now(), totals=totals)
    save(status)


if __name__ == "__main__":
    main()
