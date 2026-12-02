"""Run the unique JavaScript function datasets with Agicto gpt-6-luna."""

import json
import subprocess
import time
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).resolve().parent
DATASET = ROOT / "dataset/loc_ge_100_out_3_loose/js"
PYTHON = Path("/tmp/adver-testgen-venv/bin/python")
RUNNER = ROOT / "mini-swe-agent/src/minisweagent/run/benchmarks/testgen.py"
BASE_CONFIG = ROOT / "mini-swe-agent/src/minisweagent/config/benchmarks/testgen_target_scoped.yaml"
MODEL_CONFIG = ROOT / "mini-swe-agent/agicto.yaml"
PROJECTS = {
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


def run_project(name: str, image: str) -> tuple[int, float]:
    dataset = DATASET / f"{name}_specification.json"
    if not dataset.exists():
        dataset = DATASET / f"{name}.json"
    command = [
        str(PYTHON), str(RUNNER),
        "--dataset", str(dataset),
        "--image", image,
        "--input-scenario", "source-code-only",
        "--workers", "2",
        "--output-dataset", str(OUTPUT / f"{name}.json"),
        "--output", str(OUTPUT / f"{name}_run"),
        "--config", str(BASE_CONFIG),
        "--config", str(MODEL_CONFIG),
        "--config", "environment.pull_timeout=600",
    ]
    (OUTPUT / f"{name}_command.json").write_text(json.dumps(command, indent=2))
    started = time.monotonic()
    with (OUTPUT / f"{name}_launcher.log").open("a") as log:
        result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=False)
    return result.returncode, time.monotonic() - started


def main() -> None:
    for name, image in PROJECTS.items():
        dataset = DATASET / f"{name}_specification.json"
        if not dataset.exists():
            dataset = DATASET / f"{name}.json"
        total = len(json.loads(dataset.read_text()))
        print(f"START {name} ({total} functions)", flush=True)
        returncode, elapsed = run_project(name, image)
        output = json.loads((OUTPUT / f"{name}.json").read_text())
        statuses = Counter((row.get("mini_swe_agent") or {}).get("exit_status") or "pending" for row in output)
        print(f"END {name}: exit={returncode}, seconds={elapsed:.1f}, statuses={dict(statuses)}", flush=True)


if __name__ == "__main__":
    main()
