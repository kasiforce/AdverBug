"""Evaluate the Qwen source-only JavaScript runs against original source."""

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUTPUT = Path(__file__).resolve().parent
INPUT = ROOT / "results/qwen38_flash_source_only_js"
IMAGES = [
    ("CyberChef", "adverbug-js-cyberchef:check"),
    ("bitcoinjs-lib", "adverbug-js-bitcoinjs-lib:loc100"),
    ("engine", "adverbug-js-engine:check"),
    ("eslint", "adverbug-js-eslint:check"),
    ("imba", "adverbug-js-imba:check"),
    ("llmgen_js_VibedGames-benchmark", "adverbug-js-vibedgames:source-only"),
    ("llmgen_js_greendefense", "adverbug-js-greendefense:source-only"),
    ("llmgen_js_imadragon_onepromptcode_game", "adverbug-js-imadragon:source-only"),
    ("opentype.js", "adverbug-js-opentype:check"),
    ("parse-server", "adverbug-js-parse-server:loc100"),
    ("pdf.js", "adverbug-js-pdfjs:loc100"),
    ("three.js", "adverbug-js-three:loc100"),
    ("undici", "adverbug-js-undici:check"),
]


def now():
    return datetime.now(timezone.utc).isoformat()


def save(status):
    temp = OUTPUT / "eval_status.tmp"
    temp.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n")
    temp.replace(OUTPUT / "eval_status.json")


def main():
    os.chdir(ROOT)
    status_path = OUTPUT / "eval_status.json"
    if status_path.exists():
        status = json.loads(status_path.read_text())
    else:
        projects = []
        for name, image in IMAGES:
            file_name = "eslint_merged_with_tests.json" if name == "eslint" else f"{name}_with_tests.json"
            data_file = INPUT / file_name
            projects.append({
                "project": name,
                "image": image,
                "input": str(data_file),
                "targets": len(json.loads(data_file.read_text())),
                "state": "pending",
            })
        status = {
            "model": "qwen3.8-flash",
            "input_scenario": "source-code-only",
            "code_variant": "original",
            "excluded_project": "llmgen_js_menace-classic",
            "started_at": now(),
            "state": "running",
            "projects": projects,
        }
    status["pid"] = os.getpid()
    status["state"] = "running"
    save(status)

    for item in status["projects"]:
        if item["state"] == "finished":
            continue
        name = item["project"]
        out = OUTPUT / "original" / name
        out.mkdir(parents=True, exist_ok=True)
        cmd = [
            sys.executable, "eval/eval_js.py",
            "--data-file", item["input"],
            "--image", item["image"],
            "--output-dir", str(out),
            "--workers", "2",
            "--resume", "--keep-logs",
        ]
        item.update(state="running", started_at=now())
        save(status)
        print(f"{now()} START {name} ({item['targets']} targets)", flush=True)
        with (OUTPUT / f"{name}_batch.log").open("a") as log:
            proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)
        item.update(state="finished" if proc.returncode == 0 else "failed", returncode=proc.returncode, finished_at=now())
        summary_file = out / "summary.json"
        if summary_file.exists():
            summary = json.loads(summary_file.read_text())
            item.update({key: summary.get(key) for key in (
                "evaluated_count", "compile_pass_count", "exec_count", "test_pass_count"
            )})
        save(status)
        print(f"{now()} END {name}: {item['state']}", flush=True)

    status["state"] = "finished" if all(x["state"] == "finished" for x in status["projects"]) else "failed"
    status["finished_at"] = now()
    save(status)


if __name__ == "__main__":
    main()
