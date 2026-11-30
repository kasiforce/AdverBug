import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "results/qwen38_flash_source_only_js"
DATASETS = ROOT / "dataset/loc_ge_100_out_3_loose/js"
PROJECTS = [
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


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def save_status(status):
    path = OUTPUT / "js_status.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(status, indent=2) + "\n")
    temporary.replace(path)


def slug(value):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value)


def main():
    os.chdir(ROOT)
    load_dotenv(ROOT / ".env.qwen")
    if not os.getenv("QWEN_API_KEY"):
        raise RuntimeError("QWEN_API_KEY is missing from .env.qwen")
    os.environ["OPENAI_API_KEY"] = os.environ["QWEN_API_KEY"]
    os.environ["MSWEA_GLOBAL_CONFIG_DIR"] = "/tmp/adver-qwen-config"
    os.environ["MSWEA_COST_TRACKING"] = "ignore_errors"
    os.environ["PYTHONPATH"] = str(ROOT / "mini-swe-agent/src")
    api_base = os.getenv("QWEN_API_BASE") or os.getenv("QWEN_BASE_URL") or "https://dashscope.aliyuncs.com/compatible-mode/v1"

    projects = []
    for project, image in PROJECTS:
        dataset = DATASETS / f"{project}_specification.json"
        if not dataset.exists():
            dataset = DATASETS / f"{project}.json"
        entries = json.loads(dataset.read_text())
        subprocess.run(["docker", "image", "inspect", image], stdout=subprocess.DEVNULL, check=True)
        projects.append({"project": project, "dataset": str(dataset), "image": image, "targets": len(entries), "state": "pending"})

    status = {
        "pid": os.getpid(),
        "model": "qwen3.8-flash",
        "input_scenario": "source-code-only",
        "excluded_project": "llmgen_js_menace-classic",
        "started_at": timestamp(),
        "state": "running",
        "projects": projects,
    }
    save_status(status)

    for item in status["projects"]:
        project = item["project"]
        item.update(state="running", started_at=timestamp())
        save_status(status)
        print(f"{timestamp()} START {project} ({item['targets']} targets)", flush=True)
        name = slug(project)
        result_path = OUTPUT / f"{name}_with_tests.json"
        command = [
            sys.executable,
            "-m",
            "minisweagent.run.benchmarks.testgen",
            "--dataset",
            item["dataset"],
            "--image",
            item["image"],
            "--model",
            "openai/qwen3.8-flash",
            "--input-scenario",
            "source-code-only",
            "--workers",
            "1",
            "--output-dataset",
            str(result_path),
            "--output",
            str(OUTPUT / f"{name}_run"),
            "-c",
            str(ROOT / "mini-swe-agent/src/minisweagent/config/benchmarks/testgen_target_scoped.yaml"),
            "-c",
            f"model.model_kwargs.api_base={api_base}",
        ]
        with (OUTPUT / f"{name}_batch.log").open("a") as log:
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
