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


def slug(value):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value)


def save_status(status):
    path = OUTPUT / "js_status.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(status, indent=2) + "\n")
    temporary.replace(path)


def identity(row):
    return (row.get("src_file"), row.get("name"), row.get("start_line"), row.get("method_key"))


def merge_rows(base, updates):
    positions = {identity(row): i for i, row in enumerate(base)}
    for row in updates:
        if row.get("mini_swe_agent", {}).get("exit_status") is None:
            continue
        i = positions.get(identity(row))
        if i is not None:
            base[i] = row
    return base


def statuses(rows):
    return Counter(row.get("mini_swe_agent", {}).get("exit_status") or "pending" for row in rows)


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

    status = json.loads((OUTPUT / "js_status.json").read_text())
    status.update(state="running", resumed_at=timestamp(), note="menace-classic skipped; resuming unfinished targets")
    save_status(status)

    for item in status["projects"]:
        project = item["project"]
        slugged = slug(project)
        item["state"] = "running"
        item["started_at"] = timestamp()
        source = DATASETS / f"{project}_specification.json"
        if not source.exists():
            source = DATASETS / f"{project}.json"
        originals = json.loads(source.read_text())
        result_path = OUTPUT / f"{slugged}_with_tests.json"
        partial_path = OUTPUT / f"{slugged}_partial_with_tests.json"
        canonical = json.loads(result_path.read_text()) if result_path.exists() else originals.copy()
        if partial_path.exists():
            canonical = merge_rows(canonical, json.loads(partial_path.read_text()))
        if len(canonical) != len(originals):
            raise RuntimeError(f"Target count mismatch for {project}: {len(canonical)} vs {len(originals)}")

        pending_indices = [i for i, row in enumerate(canonical) if row.get("mini_swe_agent", {}).get("exit_status") is None]
        item["targets"] = len(originals)
        item["completed_before_run"] = len(originals) - len(pending_indices)
        if not pending_indices:
            item.update(state="finished", returncode=0, finished_at=timestamp(), exit_statuses=dict(statuses(canonical)), targets_with_tests=sum(bool(r.get("generated_test_files")) for r in canonical))
            save_status(status)
            print(f"{timestamp()} SKIP {project}: already complete", flush=True)
            continue

        pending_path = OUTPUT / f"{slugged}_pending_dataset.json"
        pending_path.write_text(json.dumps([originals[i] for i in pending_indices], indent=2) + "\n")
        run_suffix = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_path = OUTPUT / f"{slugged}_resume_{run_suffix}_run"
        command = [
            sys.executable, "-m", "minisweagent.run.benchmarks.testgen",
            "--dataset", str(pending_path), "--image", item["image"],
            "--model", "openai/qwen3.8-flash", "--input-scenario", "source-code-only",
            "--workers", "1", "--output-dataset", str(partial_path), "--output", str(run_path),
            "-c", str(ROOT / "mini-swe-agent/src/minisweagent/config/benchmarks/testgen_target_scoped.yaml"),
            "-c", f"model.model_kwargs.api_base={api_base}",
        ]
        item.update(state="running", remaining_targets=len(pending_indices), dataset=str(source), image=item["image"])
        save_status(status)
        print(f"{timestamp()} START {project} ({len(pending_indices)} unfinished targets)", flush=True)
        with (OUTPUT / f"{slugged}_batch.log").open("a") as log:
            child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            item["pid"] = child.pid
            save_status(status)
            returncode = child.wait()

        if partial_path.exists():
            canonical = merge_rows(canonical, json.loads(partial_path.read_text()))
            result_path.write_text(json.dumps(canonical, indent=2) + "\n")
        counts = statuses(canonical)
        item.update(
            state="finished" if returncode == 0 and counts.get("pending", 0) == 0 else "failed",
            returncode=returncode,
            finished_at=timestamp(),
            exit_statuses=dict(counts - Counter({"pending": 0})),
            targets_with_tests=sum(bool(row.get("generated_test_files")) for row in canonical),
            remaining_targets=counts.get("pending", 0),
        )
        save_status(status)
        print(f"{timestamp()} END {project}: {item}", flush=True)

    status.update(state="finished", finished_at=timestamp())
    save_status(status)


if __name__ == "__main__":
    main()
