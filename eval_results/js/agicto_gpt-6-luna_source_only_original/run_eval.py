"""Evaluate Agicto gpt-6-luna JavaScript tests against original source."""

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RUN_ROOT = Path(__file__).resolve().parent
GENERATED = ROOT / "results/agicto_gpt-6-luna_js_source_only"
OUTPUT = RUN_ROOT / "original"
IMAGES = {
    "undici": "adverbug-js-undici:check",
    "llmgen_js_VibedGames-benchmark": "adverbug-js-vibedgames:source-only",
    "llmgen_js_greendefense": "adverbug-js-greendefense:source-only",
    "eslint": "adverbug-js-eslint:check",
    "opentype.js": "adverbug-js-opentype:check",
    "parse-server": "adverbug-js-parse-server:loc100",
    "bitcoinjs-lib": "adverbug-js-bitcoinjs-lib:loc100",
    "llmgen_js_imadragon_onepromptcode_game": "adverbug-js-imadragon:source-only",
    "CyberChef": "adverbug-js-cyberchef:check",
    "imba": "adverbug-js-imba:check",
    "engine": "adverbug-js-engine:check",
    "three.js": "adverbug-js-three:loc100",
    "pdf.js": "adverbug-js-pdfjs:loc100",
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
            "excluded_project": "menace-classic",
            "started_at": timestamp(),
            "projects": {},
        }
    status["state"] = "running"
    save_status(status)

    for name, image in IMAGES.items():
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
            str(ROOT / "eval/eval_js.py"),
            "--data-file", str(data_file),
            "--image", image,
            "--output-dir", str(OUTPUT / name),
            "--workers", "2",
            "--timeout", "1200",
            "--resume",
            "--keep-logs",
        ]
        status["projects"][name] = {
            "state": "running", "targets": len(rows), "image": image,
            "command": command, "started_at": timestamp(),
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
        state="finished" if len(status["projects"]) == len(IMAGES) and all(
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
