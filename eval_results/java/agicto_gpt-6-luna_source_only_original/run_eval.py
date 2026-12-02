"""Evaluate Agicto gpt-6-luna Java tests against original project source."""

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RUN_ROOT = Path(__file__).resolve().parent
OUTPUT = RUN_ROOT / "original"
GENERATED = ROOT / "results/agicto_gpt-6-luna_java_source_only"
PROJECTS = {
    "parquet": "java-repo-parquet-java:latest",
    "ofdrw": "java-repo-ofdrw:latest",
    "leaf": "java-repo-thymeleaf:latest",
    "resforge": "adverbug-java-resforge:source-only",
    "netbeans": "adverbug-java-netbeans-claude-gui:source-only",
    "TwelveMonkeys": "java-repo-twelvemonkeys:latest",
    "undertow": "java-repo-undertow:latest",
    "flink": "adverbug-flink-check:latest",
}


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_status(status: dict) -> None:
    path = RUN_ROOT / "status.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(status, indent=2, ensure_ascii=False) + "\n")
    temporary.replace(path)


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    status = {"model": "gpt-6-luna", "code_variant": "original", "started_at": timestamp(), "projects": {}}
    save_status(status)
    for project, image in PROJECTS.items():
        data = GENERATED / f"{project}.json"
        items = json.loads(data.read_text())
        assert items and all((item.get("mini_swe_agent") or {}).get("exit_status") == "Submitted" for item in items)
        command = [
            sys.executable,
            str(ROOT / "eval/eval_java.py"),
            "--data-file", str(data),
            "--image", image,
            "--output-dir", str(OUTPUT / project),
            "--workers", "1",
            "--timeout", "1200",
            "--only-successfully-generated",
            "--keep-logs",
            "--keep-individual-xml",
            "--resume",
        ]
        status["projects"][project] = {"state": "running", "targets": len(items), "image": image, "command": command, "started_at": timestamp()}
        save_status(status)
        print(f"START {project} ({len(items)} targets)", flush=True)
        with (RUN_ROOT / f"{project}_eval.log").open("a") as log:
            result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=False)
        summary_path = OUTPUT / project / "summary.json"
        summary = json.loads(summary_path.read_text()) if summary_path.exists() else None
        status["projects"][project].update(
            state="finished" if result.returncode == 0 else "failed",
            returncode=result.returncode,
            finished_at=timestamp(),
            summary=summary,
        )
        save_status(status)
        print(f"END {project}: exit={result.returncode}", flush=True)
    fields = ("target_count", "evaluated_count", "compile_pass_count", "test_pass_count", "exec_count")
    totals = {field: sum((item.get("summary") or {}).get(field, 0) for item in status["projects"].values()) for field in fields}
    (RUN_ROOT / "summary.json").write_text(json.dumps({"code_variant": "original", "totals": totals, "projects": status["projects"]}, indent=2, ensure_ascii=False) + "\n")
    status.update(state="finished" if all(item["state"] == "finished" for item in status["projects"].values()) else "finished_with_errors", finished_at=timestamp(), totals=totals)
    save_status(status)


if __name__ == "__main__":
    main()
