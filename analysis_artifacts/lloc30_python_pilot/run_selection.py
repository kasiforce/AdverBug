"""Reproduce the five-project LLOC pilot selection."""
import concurrent.futures
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "analysis_artifacts/lloc50_python_pilot/automatic_policy"
PROJECTS = {
    "jc": "jc",
    "sqlglot": "sqlglot",
    "scikit": "scikit-learn",
    "plotly": "plotly.py",
    "textual": "textual",
}


def run_project(name, repository, min_lloc=50, output_dir=None):
    output_dir = Path(output_dir) if output_dir is not None else OUTPUT
    command = [
        sys.executable, str(ROOT / "extract_functions/python_extract.py"),
        "--project-root", str(ROOT / "projects" / repository),
        "--output", str(output_dir / f"{name}.json"),
        "--min-lloc", str(min_lloc), "--samples-per-tier", "10", "--seed", "42",
    ]
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / f"{name}.command.json").write_text(
        json.dumps(command, indent=2) + "\n", encoding="utf-8"
    )
    with (output_dir / f"{name}.log").open("w", encoding="utf-8") as log:
        result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    print(f"{name}: exit {result.returncode}", flush=True)
    return result.returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--min-lloc", type=int, default=50)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    output_dir = args.output_dir or ROOT / f"dataset/lloc{args.min_lloc}_python_pilot/automatic_policy"
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda item: run_project(*item, min_lloc=args.min_lloc, output_dir=output_dir), PROJECTS.items()))
    sys.exit(int(any(results)))
