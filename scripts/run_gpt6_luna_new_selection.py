"""Run mini-SWE-agent on the selected functions absent from the old dataset."""

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "analysis_artifacts/fixed_cc10_20_loose_out2_5_loc_terciles_per_cell3/selected_nonoverlap_old"
OUTPUT = ROOT / "results/agicto_gpt-6-luna_new_nonoverlap_source_only"
AGENT = ROOT / "mini-swe-agent/src/minisweagent/run/benchmarks/testgen.py"
CONFIG = ROOT / "mini-swe-agent/src/minisweagent/config/benchmarks/testgen_target_scoped.yaml"
MODEL_CONFIG = ROOT / "mini-swe-agent/agicto.yaml"
PYTHON = Path("/tmp/adver-testgen-venv/bin/python")

IMAGES = {
    "python": {
        "dowhy": "adverbug-python-dowhy:loc100",
        "jc": "adverbug-jc-check:latest",
        "plotly": "adverbug-plotly-check:latest",
        "sktime": "adverbug-sktime-check:latest",
        "sqlglot": "adverbug-sqlglot-check:latest",
    },
    "js": {
        "engine": "adverbug-js-engine:check",
        "imba": "adverbug-js-imba:check",
        "opentype.js": "adverbug-js-opentype:check",
        "pdf.js": "adverbug-js-pdfjs:loc100",
        "undici": "adverbug-js-undici:check",
    },
    "java": {
        "TwelveMonkeys": "adverbug-twelvemonkeys-check:latest",
        "llmgen_java_resforge": "adverbug-java-resforge:source-only",
        "ofdrw": "adver-ofdrw:test",
        "parquet": "adver-parquet:test",
    },
}


def run_project(language: str, project: str, image: str) -> tuple[str, str, int]:
    dataset = INPUT / language / f"{project}.json"
    output = OUTPUT / language
    output.mkdir(parents=True, exist_ok=True)
    command = [
        str(PYTHON), str(AGENT),
        "--dataset", str(dataset),
        "--image", image,
        "--input-scenario", "source-code-only",
        "--workers", "1",
        "--output-dataset", str(output / f"{project}.json"),
        "--output", str(output / f"{project}_run"),
        "--config", str(CONFIG),
        "--config", str(MODEL_CONFIG),
        "--config", "environment.pull_timeout=600",
    ]
    (output / f"{project}_command.json").write_text(
        json.dumps(command, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with (output / f"{project}_launcher.log").open("a", encoding="utf-8") as log:
        result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=False)
    return language, project, result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-projects", type=int, default=2)
    args = parser.parse_args()
    if args.max_projects < 1:
        parser.error("--max-projects must be positive")
    if not os.environ.get("OPENAI_API_KEY"):
        parser.error("OPENAI_API_KEY is not set in this process")
    if not PYTHON.is_file():
        parser.error(f"Python environment is missing: {PYTHON}")

    jobs = []
    for language, images in IMAGES.items():
        for project, image in images.items():
            dataset = INPUT / language / f"{project}.json"
            if not dataset.is_file():
                parser.error(f"Dataset is missing: {language}/{project}.json")
            result_file = OUTPUT / language / f"{project}.json"
            if result_file.is_file():
                results = json.loads(result_file.read_text(encoding="utf-8"))
                if len(results) != len(json.loads(dataset.read_text(encoding="utf-8"))):
                    parser.error(f"Existing result length differs from dataset: {result_file}")
                if all(
                    record.get("generated_tests")
                    and isinstance(record.get("mini_swe_agent"), dict)
                    and record["mini_swe_agent"].get("exit_status") == "Submitted"
                    and record["mini_swe_agent"].get("test_file_created") is True
                    and not record["mini_swe_agent"].get("policy_violations")
                    and record["mini_swe_agent"].get("input_scenario") == "source-code-only"
                    for record in results
                ):
                    print(f"{language}/{project}: already complete", flush=True)
                    continue
            jobs.append((language, project, image))

    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.max_projects) as executor:
        futures = [executor.submit(run_project, *job) for job in jobs]
        for future in concurrent.futures.as_completed(futures):
            language, project, code = future.result()
            print(f"{language}/{project}: exit {code}", flush=True)
            if code:
                failures.append(f"{language}/{project}")
    print(f"Projects complete: {len(jobs) - len(failures)}/{len(jobs)}", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
