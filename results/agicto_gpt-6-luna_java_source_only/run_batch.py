"""Run one source-code-only test generation job for each Java project."""

import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).resolve().parent
DATASET = ROOT / "dataset/loc_ge_100_out_3_loose/java"
PYTHON = Path("/tmp/adver-testgen-venv/bin/python")
RUNNER = ROOT / "mini-swe-agent/src/minisweagent/run/benchmarks/testgen.py"
BASE_CONFIG = ROOT / "mini-swe-agent/src/minisweagent/config/benchmarks/testgen_target_scoped.yaml"
MODEL_CONFIG = ROOT / "mini-swe-agent/agicto.yaml"
RETRY_CONFIG = OUTPUT / "retry_config.yaml"
PROJECTS = {
    "parquet": ("parquet_specification.json", "adver-parquet:test"),
    "ofdrw": ("ofdrw_specification.json", "adver-ofdrw:test"),
    "leaf": ("leaf_specification.json", "adver-thymeleaf:test"),
    "resforge": ("llmgen_java_resforge.json", "adverbug-java-resforge:source-only"),
    "netbeans": ("llmgen_java_netbeans_claude_code_gui.json", "adverbug-java-netbeans-claude-gui:source-only"),
    "TwelveMonkeys": ("TwelveMonkeys_specification.json", "adverbug-twelvemonkeys-check:latest"),
    "undertow": ("undertow_specification.json", "adverbug-undertow-check:latest"),
    "flink": ("flink_specification.json", "adverbug-flink-check:latest"),
}


def run_project(name: str, dataset: str, image: str) -> tuple[str, int, float]:
    command = [
        str(PYTHON), str(RUNNER),
        "--dataset", str(DATASET / dataset),
        "--image", image,
        "--input-scenario", "source-code-only",
        "--workers", "1",
        "--output-dataset", str(OUTPUT / f"{name}.json"),
        "--output", str(OUTPUT / f"{name}_run"),
        "--config", str(BASE_CONFIG),
        "--config", str(MODEL_CONFIG),
        "--config", str(RETRY_CONFIG),
    ]
    (OUTPUT / f"{name}_command.json").write_text(json.dumps(command, indent=2))
    started = time.monotonic()
    with (OUTPUT / f"{name}_launcher.log").open("a") as log:
        result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=False)
    return name, result.returncode, time.monotonic() - started


def main() -> None:
    with ThreadPoolExecutor(max_workers=1) as pool:
        jobs = [pool.submit(run_project, name, *args) for name, args in PROJECTS.items()]
        for job in as_completed(jobs):
            name, returncode, elapsed = job.result()
            print(f"{name}: exit={returncode}, seconds={elapsed:.1f}", flush=True)


if __name__ == "__main__":
    main()
