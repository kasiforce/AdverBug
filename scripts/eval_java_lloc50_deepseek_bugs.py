"""Run saved Java bugs against matching DeepSeek LLOC50 tests without coverage."""

import argparse
import concurrent.futures
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
import eval_java  # noqa: E402


TESTS = ROOT / "results/lloc50_cross_language/deepseek_flash_src/java"
BUGS = ROOT / "test_results/lloc50_cross_language/history/java"
OUTPUT = ROOT / "eval_results/lloc50_cross_language/deepseek_flash_src_bug/java"
RUNNER = ROOT / "scripts/java_lloc50_deepseek_bug_test.sh"
IMAGES = {
    "flink": "adverbug-flink-check:latest",
    "graphhopper": "adverbug-graphhopper:lloc50",
    "leaf": "adverbug-leaf-check:latest",
    "ofdrw": "adver-ofdrw:test",
    "parquet": "adver-parquet:test",
    "TwelveMonkeys": "adverbug-twelvemonkeys-check:latest",
    "undertow": "adverbug-undertow-check:latest",
}
SOURCES = [
    ("flink_remaining", "flink", BUGS / "flink/remaining_luna_nano_serial_20261124/final_results.json"),
    ("graphhopper_reviewed", "graphhopper", BUGS / "graphhopper/lloc50_reviewed_spec_20261215/final_results.json"),
    ("ofdrw_restricted", "ofdrw", BUGS / "ofdrw/ofdrw_specification_restricted_gpt_20261102/final_results.json"),
    ("parquet_restricted", "parquet", BUGS / "parquet-java/parquet_specification_restricted_gpt_20261102/final_results.json"),
    ("thymeleaf_adver100", "leaf", BUGS / "thymeleaf/adver_100/final_results.json"),
    ("TwelveMonkeys_adver100", "TwelveMonkeys", BUGS / "TwelveMonkeys/adver_100/final_results.json"),
    ("undertow_remaining", "undertow", BUGS / "undertow/remaining_luna_nano_20261123/final_results.json"),
    *[(f"missing_nonoverlap_{project}", project,
       BUGS / "lloc50_missing_nonoverlap_corrected_spec_20261212" / project / "final_results.json")
      for project in ("TwelveMonkeys", "flink", "leaf", "ofdrw", "parquet", "undertow")],
]


def prepare():
    jobs = []
    manifest = []
    for label, project, bug_path in SOURCES:
        tests = json.loads((TESTS / f"{project}.json").read_text())
        bugs = json.loads(bug_path.read_text())
        matched_count = 0
        for index, bug in enumerate(bugs):
            candidates, _ = eval_java.attach_bug_patches(tests, [bug])
            exact = [item for item in candidates if item["code"] == bug["code"]]
            record = {"source": label, "project": project,
                      "bug_file": str(bug_path.relative_to(ROOT)), "bug_index": index + 1,
                      "src_file": bug.get("src_file"), "method_key": bug.get("method_key"),
                      "test_matches": len(exact)}
            if len(exact) == 1:
                jobs.append((record, exact[0]))
                record["status"] = "matched"
                matched_count += 1
            else:
                record["status"] = "no_exact_test" if not exact else "ambiguous_test"
            manifest.append(record)
        print(f"{label}: matched {matched_count}/{len(bugs)}", flush=True)
    source_order = {label: position for position, (label, _, _) in enumerate(SOURCES)}
    jobs.sort(key=lambda job: (job[0]["bug_index"], source_order[job[0]["source"]]))
    eval_java._atomic_json_dump(OUTPUT / "manifest.json", manifest)
    return jobs, manifest


def run_one(job, timeout):
    meta, item = job
    destination = OUTPUT / meta["source"] / f"bug_{meta['bug_index']:03d}"
    result_path = destination / "result.json"
    if result_path.exists():
        return json.loads(result_path.read_text())
    destination.mkdir(parents=True, exist_ok=True)
    result = dict(meta)
    with tempfile.TemporaryDirectory(prefix="java-deepseek-bug-input-") as stage_name, tempfile.TemporaryDirectory(prefix="java-deepseek-bug-output-") as run_name:
        stage = Path(stage_name)
        run = Path(run_name)
        try:
            eval_java._stage_item(item, stage)
            name = f"java-deepseek-bug-{meta['source']}-{meta['bug_index']}"[:120]
            command = ["docker", "run", "--rm", "--name", name,
                       "-v", f"{stage}:/eval-input:ro", "-v", f"{run}:/results",
                       "-v", f"{RUNNER}:/eval/run_bug_test.sh:ro",
                       "-v", f"{eval_java.BUG_PATCH_SCRIPT}:/eval/java_apply_bug.pl:ro",
                       IMAGES[meta["project"]], "bash", "/eval/run_bug_test.sh"]
            try:
                completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
                result["container_exit_code"] = completed.returncode
                if completed.stdout or completed.stderr:
                    (destination / "docker.log").write_text(completed.stdout + completed.stderr)
            except subprocess.TimeoutExpired:
                subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)
                result["error"] = f"timeout after {timeout}s"
            result["bug_patch_exit_code"] = eval_java._read_int(run / "bug_patch_exit_code.txt")
            result["test_exit_code"] = eval_java._read_int(run / "test_exit_code.txt")
            junit = eval_java.parse_junit_reports(run / "reports", run / "test.log")
            result["test_summary"] = junit
            if result["bug_patch_exit_code"] != 0:
                result["outcome"] = "patch_failed"
            elif junit["total"] == 0:
                result["outcome"] = "build_or_collection_failed" if result["test_exit_code"] else "no_tests"
            elif result["test_exit_code"] == 0 and junit["failures"] == 0 and junit["errors"] == 0:
                result["outcome"] = "test_pass"
            elif junit["failures"] or junit["errors"]:
                result["outcome"] = "test_fail"
            else:
                result["outcome"] = "inconclusive"
            for filename in ("bug_patch.log", "test.log", "module_dir.txt"):
                source = run / filename
                if source.exists():
                    (destination / filename).write_bytes(source.read_bytes())
            reports = run / "reports"
            if reports.exists():
                target = destination / "reports"
                target.mkdir(exist_ok=True)
                for report in reports.glob("TEST-*.xml"):
                    (target / report.name).write_bytes(report.read_bytes())
        except Exception as exc:
            result["outcome"] = "infrastructure_error"
            result["error"] = f"{type(exc).__name__}: {exc}"
    eval_java._atomic_json_dump(result_path, result)
    print(f"{meta['source']} {meta['bug_index']}: {result['outcome']}", flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    jobs, manifest = prepare()
    if args.limit is not None:
        jobs = jobs[:args.limit]
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = [executor.submit(run_one, job, args.timeout) for job in jobs]
        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())
            summary = {"bug_total": len(manifest), "matched": sum(x["status"] == "matched" for x in manifest),
                       "completed": len(results), "outcomes": dict(Counter(x.get("outcome") for x in results))}
            eval_java._atomic_json_dump(OUTPUT / "progress.json", summary)
    if args.limit is None:
        eval_java._atomic_json_dump(OUTPUT / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
