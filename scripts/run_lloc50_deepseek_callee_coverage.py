"""Measure direct project-callee line and branch coverage for DeepSeek tests."""

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
import eval_java_dynamic_calls as java_calls  # noqa: E402
import eval_javascript_dynamic_calls as js_calls  # noqa: E402
import eval_python_dynamic_calls as py_calls  # noqa: E402
from summarize_lloc50_deepseek_source_metrics import (  # noqa: E402
    ENTRY_OVERRIDES, PROJECT_OVERRIDES, PROJECTS, RAW, select_project,
)


OUTPUT = ROOT / "eval_results/lloc50_cross_language/deepseek_flash_callee"


def image_for(language, project, index):
    source = ENTRY_OVERRIDES.get((language, project, index))
    if source is None:
        source = PROJECT_OVERRIDES.get((language, project), RAW / language / project)
    summary = json.loads((source / "summary.json").read_text())
    return summary["image"]


def instance_id(language, index, item):
    module = {"python": py_calls, "java": java_calls, "js": js_calls}[language]
    return module._instance_id(index, item)


def run_one(language, project, index, item, image, agent_jar):
    directory = OUTPUT / language / project
    run_dir = directory / "runs" / instance_id(language, index, item)
    result_path = run_dir / "result.json"
    if result_path.exists():
        return json.loads(result_path.read_text())
    run_dir.mkdir(parents=True, exist_ok=True)
    try:
        if language == "python":
            result = py_calls._evaluate_one(item, index, image, directory, 1200, None)
        elif language == "java":
            result = java_calls._evaluate_one(item=item, index=index, image=image,
                                              output_dir=directory, agent_jar=agent_jar,
                                              timeout=1800, trace_prefix=None)
        else:
            result = js_calls._evaluate_one(item, index, image, directory, 1200)
        result["run_status"] = "completed"
    except Exception as exc:
        result = {"instance_id": instance_id(language, index, item),
                  "src_file": item.get("src_file"), "target_function": item.get("name"),
                  "run_status": "error", "error": f"{type(exc).__name__}: {exc}"}
    result["language"] = language
    result["project"] = project
    result["target_index"] = index
    result["image"] = image
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    called = result.get("called_function_coverage") or {}
    print(f"{language}/{project}[{index}] {result['run_status']} "
          f"candidates={called.get('candidate_called_function_count')}", flush=True)
    return result


def bootstrap_pilot(language, project, items):
    directory = OUTPUT / language / project
    legacy = directory / "dynamic_call_results.json"
    if not legacy.exists():
        return
    saved = json.loads(legacy.read_text())
    if len(saved) != 1 or not items:
        return
    result = saved[0]
    expected = instance_id(language, 0, items[0])
    if result.get("instance_id") != expected:
        return
    path = directory / "runs" / expected / "result.json"
    if path.exists():
        return
    result.update(run_status="completed", language=language, project=project,
                  target_index=0, image=image_for(language, project, 0))
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


@lru_cache(maxsize=1)
def target_total():
    return sum(len(select_project(language, project)[1])
               for language, names in PROJECTS.items() for project in names)


def collect_progress():
    paths = (
        path
        for language, projects in PROJECTS.items()
        for project in projects
        for path in (OUTPUT / language / project / "runs").glob("*/result.json")
    )
    results = [json.loads(path.read_text()) for path in paths]
    counts = Counter(result.get("run_status") for result in results)
    report = {"target_total": target_total(),
              "completed": len(results), "statuses": dict(counts)}
    temporary = OUTPUT / f".progress.{os.getpid()}.json"
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(OUTPUT / "progress.json")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--language", choices=("python", "java", "js"))
    parser.add_argument("--project")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    agent_jar = None
    if args.language in (None, "java"):
        agent_root = OUTPUT / "java_agent"
        agent_jar = agent_root / "trace-agent.jar"
        if not agent_jar.is_file():
            agent_root.mkdir(parents=True, exist_ok=True)
            agent_jar = java_calls._build_agent(agent_root)
    done = 0
    for language, names in PROJECTS.items():
        if args.language and language != args.language:
            continue
        for project in names:
            if args.project and project != args.project:
                continue
            _, items = select_project(language, project)
            bootstrap_pilot(language, project, items)
            if items and language == "python":
                py_calls._project_symbols(Path(str(items[0]["project_root"])).resolve())
            elif items and language == "js":
                project_root = Path(str(items[0]["project_root"])).resolve()
                js_calls._repository_index(project_root)
                js_calls._project_function_locations(project_root)
            jobs = [(language, project, index, item, image_for(language, project, index), agent_jar)
                    for index, item in enumerate(items)]
            if args.limit is not None:
                jobs = jobs[:max(0, args.limit - done)]
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
                futures = [executor.submit(run_one, *job) for job in jobs]
                for future in concurrent.futures.as_completed(futures):
                    future.result()
                    collect_progress()
                    done += 1
            if language == "python":
                py_calls._project_symbols.cache_clear()
            elif language == "js":
                js_calls._repository_index.cache_clear()
                js_calls._project_function_locations.cache_clear()
            if args.limit is not None and done >= args.limit:
                break
        if args.limit is not None and done >= args.limit:
            break
    print(json.dumps(collect_progress(), ensure_ascii=False, indent=2))
    if args.language is None and args.project is None and args.limit is None:
        subprocess.run([sys.executable,
                        str(ROOT / "scripts/summarize_lloc50_deepseek_callee_coverage.py")],
                       check=True)


if __name__ == "__main__":
    main()
