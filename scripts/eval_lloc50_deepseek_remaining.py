"""Evaluate DeepSeek tests for the 16 remaining LLOC50 projects."""

import concurrent.futures
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "results/lloc50_cross_language/deepseek_flash_src"
OUTPUT = ROOT / "eval_results/lloc50_cross_language/deepseek_flash_src_src"
EVALUATORS = {"python": "eval_py.py", "java": "eval_java.py", "js": "eval_js.py"}
PROJECTS = [
    ("python", "darts", "adverbug-python-darts:loc100"),
    ("python", "dowhy", "adverbug-python-dowhy:loc100"),
    ("python", "jc", "adverbug-jc-check:latest"),
    ("python", "plotly", "adverbug-plotly-check:latest"),
    ("python", "sktime", "adverbug-sktime-check:latest"),
    ("python", "textual", "adverbug-textual-check:latest"),
    ("java", "flink", "adverbug-flink-check:latest"),
    ("java", "graphhopper", "adverbug-graphhopper:lloc50"),
    ("java", "leaf", "adverbug-leaf-check:latest"),
    ("java", "ofdrw", "adver-ofdrw:test"),
    ("java", "parquet", "adver-parquet:test"),
    ("js", "CyberChef", "adverbug-js-cyberchef:check"),
    ("js", "bitcoinjs-lib", "adverbug-js-bitcoinjs-lib:loc100"),
    ("js", "opentype.js", "adverbug-js-opentype:check"),
    ("js", "pdf.js", "adverbug-js-pdfjs:loc100"),
    ("js", "undici", "adverbug-js-undici:check"),
]


def run_project(language: str, project: str, image: str) -> tuple[str, str, int]:
    data_file = INPUT / language / f"{project}.json"
    if not data_file.is_file():
        raise FileNotFoundError(data_file)
    output_dir = OUTPUT / language / project
    output_dir.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        str(ROOT / "eval" / EVALUATORS[language]),
        "--data-file", str(data_file),
        "--image", image,
        "--output-dir", str(output_dir),
        "--workers", "1",
        "--resume",
    ]
    (output_dir / "command.json").write_text(
        json.dumps(command, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with (output_dir / "launcher.log").open("a", encoding="utf-8") as log:
        result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=False)
    return language, project, result.returncode


def main() -> int:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(run_project, *project) for project in PROJECTS]
        for future in concurrent.futures.as_completed(futures):
            language, project, return_code = future.result()
            print(f"{language}/{project}: exit {return_code}", flush=True)
            if return_code:
                failures.append(f"{language}/{project}")
    print(f"Projects evaluated: {len(PROJECTS) - len(failures)}/{len(PROJECTS)}", flush=True)
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
