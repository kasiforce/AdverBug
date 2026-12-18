"""Run DeepSeek Python tests against accepted LLOC50 AdverBug mutations."""

import argparse
import concurrent.futures
import json
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
import eval_py  # noqa: E402


TESTS = ROOT / "results/lloc50_cross_language/deepseek_flash_src/python"
BUGS = ROOT / "test_results/lloc50_cross_language/history/python/lloc50_all_20261213"
BASELINE = ROOT / "eval_results/lloc50_cross_language/deepseek_flash_src_src/python"
OUTPUT = ROOT / "eval_results/lloc50_cross_language/deepseek_flash_src_bug/python"
PATCHER = ROOT / "scripts/python_lloc50_deepseek_bug_container.py"
TEST_RUNNER = ROOT / "scripts/python_lloc50_deepseek_bug_test.sh"
PROJECTS = ("jc", "sqlglot", "plotly", "textual", "dowhy", "darts", "sktime", "scikit")


def identity(item):
    return (item.get("src_file"), item.get("class_name"), item.get("name"), item.get("start_line"))


def prepare():
    jobs = []
    for project in PROJECTS:
        tests = json.loads((TESTS / f"{project}.json").read_text())
        bugs = json.loads((BUGS / project / "final_results.json").read_text())
        baseline_path = BASELINE / project / "evaluated_results.json"
        baseline = json.loads(baseline_path.read_text()) if baseline_path.exists() else []
        by_key = {identity(item): item for item in tests}
        by_baseline = {identity(item): item.get("evaluation", {}) for item in baseline}
        if len(by_key) != len(tests):
            raise ValueError(f"Duplicate test target: {project}")
        for index, bug in enumerate(bugs):
            key = identity(bug)
            if key not in by_key or bug["code"] != by_key[key]["code"]:
                raise ValueError(f"Test and bug target differ: {project} {key}")
            if not isinstance(bug.get("buggy_code"), list) or len(bug["buggy_code"]) != 1:
                raise ValueError(f"Expected one mutation: {project} {key}")
            jobs.append((project, index, bug, by_key[key], by_baseline.get(key, {})))
    jobs.sort(key=lambda job: (job[1], PROJECTS.index(job[0])))
    return jobs


def run_one(job, timeout):
    project, index, bug, test, baseline = job
    destination = OUTPUT / project / f"bug_{index + 1:03d}"
    result_path = destination / "result.json"
    if result_path.exists():
        previous = json.loads(result_path.read_text())
        if previous.get("test_exit_code") is not None or previous.get("error"):
            previous["test_pass"] = previous.get("test_exit_code") == 0 and previous.get("test_summary", {}).get("total", 0) > 0
            if "test_pass" not in json.loads(result_path.read_text()):
                eval_py._atomic_json_dump(result_path, previous)
            return previous
    destination.mkdir(parents=True, exist_ok=True)
    record = {"project": project, "bug_index": index + 1, "src_file": bug["src_file"],
              "name": bug["name"], "start_line": bug.get("start_line"),
              "baseline_test_pass": baseline.get("test_pass")}
    with tempfile.TemporaryDirectory(prefix="deepseek-bug-input-") as input_name, tempfile.TemporaryDirectory(prefix="deepseek-bug-output-") as output_name:
        stage = Path(input_name)
        run = Path(output_name)
        try:
            eval_py._stage_item(test, stage)
            (stage / "bug.json").write_text(json.dumps({
                "src_file": bug["src_file"], "start_line": bug["start_line"],
                "end_line": bug["end_line"], "code": bug["code"],
                "buggy_code": bug["buggy_code"][0]}, ensure_ascii=False))
            command = ["docker", "run", "--rm", "-v", f"{stage}:/eval-input:ro",
                       "-v", f"{run}:/results", "-v", f"{PATCHER}:/eval/patch_bug.py:ro",
                       "-v", f"{TEST_RUNNER}:/eval/run_bug_test.sh:ro",
                       f"adverbug-python-{project}-dual:20261213-readonly-v1", "bash", "/eval/run_bug_test.sh"]
            completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
            record["container_exit_code"] = completed.returncode
            record["patch_applied"] = (run / "patch.log").exists() and bool((run / "patch.log").read_text().strip().startswith("{"))
            record["test_exit_code"] = eval_py._read_int(run / "test_exit_code.txt")
            record["test_summary"] = eval_py.parse_pytest_report(run / "report.json")
            summary = record["test_summary"]
            record["test_pass"] = bool(record["patch_applied"] and record["test_exit_code"] == 0
                                       and summary["total"] > 0)
            record["bug_detected"] = bool(record["patch_applied"] and record["test_exit_code"] == 1
                                          and summary["failures"] > 0)
            record["valid_detection"] = bool(record["baseline_test_pass"] and record["bug_detected"])
            for name in ("patch.log", "dependencies.log", "compile.log", "test.log", "report.json"):
                source = run / name
                if source.exists():
                    (destination / name).write_bytes(source.read_bytes())
            if completed.stdout or completed.stderr:
                (destination / "docker.log").write_text(completed.stdout + completed.stderr)
        except subprocess.TimeoutExpired as exc:
            record["error"] = f"Container exceeded {timeout} seconds: {exc}"
        except Exception as exc:
            record["error"] = f"{type(exc).__name__}: {exc}"
    eval_py._atomic_json_dump(result_path, record)
    print(f"{project} {index + 1}: {'pass' if record.get('test_pass') else 'fail'}", flush=True)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=1200)
    args = parser.parse_args()
    jobs = prepare()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
        results = list(executor.map(lambda job: run_one(job, args.timeout), jobs))
    summary = {"total": len(results), "baseline_pass": sum(x["baseline_test_pass"] is True for x in results),
               "patch_applied": sum(x.get("patch_applied") is True for x in results),
               "test_pass": sum(x.get("test_pass") is True for x in results),
               "test_fail": sum(x.get("test_exit_code") == 1 and x.get("test_summary", {}).get("failures", 0) > 0 for x in results),
               "all_skipped": sum(x.get("test_exit_code") == 5 for x in results),
               "not_run": sum(x.get("test_exit_code") is None for x in results),
               "bug_detected": sum(x.get("bug_detected") is True for x in results),
               "valid_detection": sum(x.get("valid_detection") is True for x in results),
               "projects": {project: {"total": sum(x["project"] == project for x in results),
                                      "test_pass": sum(x["project"] == project and x.get("test_pass") is True for x in results),
                                      "test_fail": sum(x["project"] == project and x.get("test_exit_code") == 1 and x.get("test_summary", {}).get("failures", 0) > 0 for x in results),
                                      "all_skipped": sum(x["project"] == project and x.get("test_exit_code") == 5 for x in results),
                                      "valid_detection": sum(x["project"] == project and x.get("valid_detection") is True for x in results)}
                            for project in PROJECTS}}
    eval_py._atomic_json_dump(OUTPUT / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
