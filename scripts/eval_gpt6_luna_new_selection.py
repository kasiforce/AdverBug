"""Evaluate the new nonoverlapping gpt-6-luna tests on original source."""

import concurrent.futures
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "results/agicto_gpt-6-luna_new_nonoverlap_source_only"
OUTPUT = ROOT / "eval_results/gpt-6-luna_new_nonoverlap_source_only_original"
EVALUATORS = {"python": "eval_py.py", "js": "eval_js.py", "java": "eval_java.py"}


def run_project(language: str, command_file: Path) -> tuple[str, str, int]:
    project = command_file.name.removesuffix("_command.json")
    generation_command = json.loads(command_file.read_text(encoding="utf-8"))
    image = generation_command[generation_command.index("--image") + 1]
    data_file = INPUT / language / f"{project}.json"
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
    jobs = []
    for language in EVALUATORS:
        for command_file in sorted((INPUT / language).glob("*_command.json")):
            project = command_file.name.removesuffix("_command.json")
            if not (INPUT / language / f"{project}.json").is_file():
                raise ValueError(f"Missing generated-test data for {language}/{project}")
            jobs.append((language, command_file))
    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        for future in concurrent.futures.as_completed(
            [executor.submit(run_project, *job) for job in jobs]
        ):
            language, project, code = future.result()
            print(f"{language}/{project}: exit {code}", flush=True)
            if code:
                failures.append(f"{language}/{project}")
    print(f"Projects evaluated: {len(jobs) - len(failures)}/{len(jobs)}", flush=True)
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
