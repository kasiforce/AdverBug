"""Python/pytest counterpart of AdverBug's dual-filter mutation workflow.

Local runs use disposable copies. Single-entry Docker runs can temporarily
patch /testbed and restore it after each filter.
"""
from __future__ import annotations

import argparse
import ast
import copy
import json
import importlib.util
import logging
import os
import shutil
import tempfile
import textwrap
import time
from dataclasses import dataclass
from pathlib import Path

try:
    from .llm_config import dual_model_config
    from .repair_guard import repair_violation
    from .usage_tracker import usage_tracker
except ImportError:
    from llm_config import dual_model_config
    from repair_guard import repair_violation
    from usage_tracker import usage_tracker
try:
    from .py_filter_agent import PythonBugAgent, PythonFilterAgent, PythonSemanticJudge, syntax_check
    from .py_runner import build_repair_feedback, parse_pytest_report, run_pytest
    from .py_source_tools import PythonSourceExplorer
except ImportError:
    from py_filter_agent import PythonBugAgent, PythonFilterAgent, PythonSemanticJudge, syntax_check
    from py_runner import build_repair_feedback, parse_pytest_report, run_pytest
    from py_source_tools import PythonSourceExplorer


MAX_TEST_REPAIRS = 5
MAX_FILTER_TEST_SUITES = 2
MAX_BUG_COMPILE_REPAIRS = 3


@dataclass
class Options:
    source_project_root: Path | None
    work_dir: Path
    bug_model: str
    judge_model: str
    filter_model_a: str
    filter_model_b: str
    attempts: int = 3
    suite_retries: int = 1
    repair_rounds: int = 5
    pytest_timeout: int = 120
    python_executable: str = "python"
    keep_workspaces: bool = False
    in_place: bool = False
    gpt_api_endpoint: str | None = None
    qwen_api_endpoint: str | None = None

    def __post_init__(self):
        if self.repair_rounds != MAX_TEST_REPAIRS:
            raise ValueError("Java parity requires five shared test repairs per suite")


logger = logging.getLogger(__name__)


def atomic_json_dump(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def copy_project(source: Path, destination: Path):
    def ignore(directory, names):
        ignored = {".git", "__pycache__", ".pytest_cache", ".venv", "venv", "build", "dist"}
        return [name for name in names if name in ignored]
    shutil.copytree(source, destination, ignore=ignore, symlinks=True)


def resolve_source_root(entry: dict, explicit: Path | None):
    if explicit and explicit.is_dir():
        return explicit.resolve()
    recorded = entry.get("project_root")
    if recorded and Path(recorded).is_dir():
        return Path(recorded).resolve()
    return None


def validate_entry(entry: dict, source_root: Path):
    missing = [key for key in ("name", "src_file", "code") if not entry.get(key)]
    if missing:
        return False, f"missing input fields: {', '.join(missing)}"
    source_file = (source_root / entry["src_file"]).resolve()
    try:
        source_file.relative_to(source_root)
    except ValueError:
        return False, "source file escapes project root"
    if not source_file.is_file():
        return False, f"source file not found: {entry['src_file']}"
    return True, ""


def patch_function(source_file: Path, entry: dict, replacement: str):
    original = source_file.read_text(encoding="utf-8")
    lines = original.splitlines(keepends=True)
    expected = ast.parse(textwrap.dedent(entry.get("code", "")))
    mutated = ast.parse(textwrap.dedent(replacement))
    function_types = (ast.FunctionDef, ast.AsyncFunctionDef)
    if len(expected.body) != 1 or not isinstance(expected.body[0], function_types):
        raise ValueError("input code must contain one function")
    if (len(mutated.body) != 1 or not isinstance(mutated.body[0], function_types)
            or mutated.body[0].name != expected.body[0].name):
        raise ValueError("replacement must contain one function with the original name")
    def matching_dump(node):
        # Extraction dedents function source, changing indentation inside docstrings.
        # Normalize only docstring whitespace; executable code must still match.
        node = copy.deepcopy(node)
        for child in ast.walk(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                doc = ast.get_docstring(child, clean=False)
                if doc is not None:
                    child.body[0].value.value = " ".join(doc.split())
        return ast.dump(node, include_attributes=False)

    expected_dump = matching_dump(expected.body[0])
    candidates = []
    for node in ast.walk(ast.parse(original)):
        if isinstance(node, function_types) and matching_dump(node) == expected_dump:
            start = min([node.lineno] + [decorator.lineno for decorator in node.decorator_list])
            candidates.append((start, node.end_lineno))
    if len(candidates) > 1:
        # Line metadata may disambiguate identical methods, but never permits
        # patching source whose AST differs from the supplied original.
        candidates = [span for span in candidates if entry.get("start_line") in span[:1]
                      or span[0] <= (entry.get("start_line") or -1) <= span[1]
                      and entry.get("end_line") == span[1]]
    if len(candidates) != 1:
        raise ValueError(f"ambiguous function replacement ({len(candidates)} matching functions)")
    start, end = candidates[0]
    indent = lines[start - 1][:len(lines[start - 1]) - len(lines[start - 1].lstrip())]
    patched = ("".join(lines[:start - 1])
               + textwrap.indent(textwrap.dedent(replacement).strip(), indent) + "\n"
               + "".join(lines[end:]))
    compile(patched, str(source_file), "exec")
    source_file.write_text(patched, encoding="utf-8")
    Path(importlib.util.cache_from_source(str(source_file))).unlink(missing_ok=True)
    return {"method": "ast_match", "start_line": start, "end_line": end}


def clean_execution(run, summary):
    return (summary.clean and run.returncode == 0 and not run.timed_out
            and not run.infrastructure_error)


def generated_test_path(project: Path, entry: dict, model_label: str, attempt: int):
    safe_name = "".join(c if c.isalnum() or c in "._-" else "_" for c in entry["name"])
    return project / ".adverbug_generated" / model_label / f"test_{safe_name}_{attempt}.py"


def trivial_test_violation(tests):
    """Reject the Python equivalents of Java's obvious tautologies."""
    try:
        tree = ast.parse(tests)
    except SyntaxError:
        return None  # The compilation repair path handles syntax failures.
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            try:
                if bool(ast.literal_eval(node.test)):
                    return "constant truth assertion"
            except (ValueError, TypeError):
                pass
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            try:
                values = [ast.literal_eval(arg) for arg in node.args]
            except (ValueError, TypeError):
                continue
            if ((node.func.attr == "assertTrue" and values and values[0] is True)
                    or (node.func.attr == "assertFalse" and values and values[0] is False)
                    or (node.func.attr in {"assertEqual", "assertEquals"} and len(values) >= 2
                        and type(values[0]) is bool and values[0] is values[1])):
                return "constant truth assertion"
    return None


def compile_candidate(agent, entry, buggy, source_root, explorer):
    """Verify the complete patched module, with at most three model repairs."""
    history = []
    with tempfile.TemporaryDirectory(prefix="adverbug-compile-") as directory:
        source = Path(directory) / "target.py"
        original = (source_root / entry["src_file"]).read_bytes()
        for repair in range(MAX_BUG_COMPILE_REPAIRS + 1):
            source.write_bytes(original)
            valid, error = syntax_check(buggy)
            if valid:
                try:
                    patch_function(source, entry, buggy)
                    return True, buggy, "", history
                except SyntaxError as exc:
                    error = f"SyntaxError: {exc}"
                except ValueError as exc:
                    return False, buggy, f"patch_failed: {exc}", history
            if repair >= MAX_BUG_COMPILE_REPAIRS:
                break
            fixed = agent.fix_compile(buggy, error, explorer=explorer)
            history.append({"repair_attempt": repair + 1, "error": error,
                            "changed": bool(fixed and fixed != buggy)})
            if not fixed or fixed == buggy:
                break
            buggy = fixed
    return False, buggy, error, history


def run_filter(entry, original_code, buggy_code, source_project, model_label, agent, options, workspace,
               *, tool_trace=None, initial_tests=None):
    """Java's restricted filter policy, using Python compilation/collection and pytest."""
    workspace = workspace.resolve()
    in_place = getattr(options, "in_place", False)
    project = source_project if in_place else workspace / "project"
    if not in_place:
        copy_project(source_project, project)
    source = (project / entry["src_file"]).resolve()
    test = generated_test_path(project, entry, model_label, 0)
    if project.resolve() not in source.parents or project.resolve() not in test.resolve().parents:
        raise ValueError("Target outside project")
    original = source.read_bytes()
    previous = test.read_bytes() if test.exists() else None
    try:
        return _evaluate_suite(entry, original_code, buggy_code, project, model_label, agent,
                               options, workspace, tool_trace, initial_tests)
    finally:
        if in_place:
            source.write_bytes(original)
            if previous is None:
                test.unlink(missing_ok=True)
            else:
                test.write_bytes(previous)


def _evaluate_suite(entry, original_code, buggy_code, project, model_label, agent,
                    options, workspace, tool_trace, initial_tests):
    source_file = (project / entry["src_file"]).resolve()
    original_bytes = source_file.read_bytes()
    patch_info = patch_function(source_file, entry, buggy_code)
    candidate_bytes = source_file.read_bytes()
    explorer = PythonSourceExplorer(project, overrides={
        source_file.relative_to(project.resolve()).as_posix(): candidate_bytes.decode("utf-8"),
    })
    if tool_trace is not None:
        explorer.trace = tool_trace
    test_file = generated_test_path(project, entry, model_label, 0)
    test_file.parent.mkdir(parents=True, exist_ok=True)
    diagnostics, history = [], []
    total_repairs = 0
    tests = ""
    # As in Java, a supplied final suite has already consumed its fresh-suite budget.
    suite_count = (1 if initial_tests is not None else
                   min(MAX_FILTER_TEST_SUITES, max(1, int(options.suite_retries) + 1)))

    def run(label, *, collect_only=False):
        report = workspace / f"{model_label}_{label}_report.json"
        target = None
        if getattr(options, "in_place", False) and not collect_only:
            target = (str(source_file), ast.parse(textwrap.dedent(original_code)).body[0].name,
                      patch_info["start_line"])
        result = run_pytest(project, test_file, report, target=target,
                            python_executable=options.python_executable,
                            timeout_seconds=options.pytest_timeout, collect_only=collect_only)
        summary = parse_pytest_report(result.report, str(test_file.relative_to(project)))
        return result, summary

    def result(suite, repairs, note, *, detected=False, failed=False, buggy=None, original=None):
        return {"model": agent.model, "detected": detected, "suite_generation_failed": failed,
                "tool_trace": explorer.trace, "test_code": tests, "patch": patch_info,
                "suite": suite, "repair_attempts": repairs, "repair_rounds": total_repairs,
                "repair_history": history, "suite_diagnostics": diagnostics,
                "note": note, "buggy_run": buggy, "original_run": original}

    for suite in range(1, suite_count + 1):
        source_file.write_bytes(candidate_bytes)
        generation_error = ""
        try:
            tests = initial_tests if initial_tests is not None else agent.generate_tests(
                entry, original_code, buggy_code, explorer=explorer)
        except Exception as exc:
            # Java's generator returns an empty suite on request failure.
            generation_error = f"{type(exc).__name__}: {exc}"
            logger.warning("Test generation failed: %s", generation_error)
            tests = ""
        repairs = 0
        reason = "test_generation_empty"
        if not tests:
            diagnostics.append({"suite": suite, "repair_attempts": 0, "reason": reason,
                                "generation_error": generation_error})
            continue
        while True:
            violation = trivial_test_violation(tests)
            if violation:
                reason = f"rejected trivial test: {violation}"
                break
            compiled, feedback = syntax_check(tests)
            if compiled:
                test_file.write_text(tests, encoding="utf-8")
                collection_run, collection_summary = run("collection", collect_only=True)
                compiled = (collection_run.returncode in (0, 5)
                            and not collection_run.timed_out
                            and not collection_run.infrastructure_error
                            and collection_summary.report_present
                            and not collection_summary.collection_errors)
                if not compiled:
                    feedback = build_repair_feedback(collection_summary, collection_run)
            if not compiled:
                kind = "compile_or_collection"
                if repairs >= MAX_TEST_REPAIRS:
                    reason = feedback
                    break
                try:
                    fixed = agent.repair_tests(entry, original_code, buggy_code, tests, feedback,
                                               explorer=explorer)
                except Exception as exc:
                    logger.warning("Compilation repair failed: %s", exc)
                    fixed = ""
            else:
                buggy_run, buggy_summary = run("buggy")
                buggy_result = buggy_summary.to_dict() | {"process": buggy_run.to_dict()}
                if clean_execution(buggy_run, buggy_summary):
                    diagnostics.append({"suite": suite, "repair_attempts": repairs, "reason": "passed_on_buggy"})
                    return result(suite, repairs, "passed_on_buggy", buggy=buggy_result)
                # Any candidate failure needs an identical-suite differential rerun.
                try:
                    source_file.write_bytes(original_bytes)
                    test_file.write_text(tests, encoding="utf-8")
                    original_run, original_summary = run("original")
                finally:
                    source_file.write_bytes(candidate_bytes)
                original_result = original_summary.to_dict() | {"process": original_run.to_dict()}
                if clean_execution(original_run, original_summary):
                    diagnostics.append({"suite": suite, "repair_attempts": repairs, "reason": "differential_detection"})
                    return result(suite, repairs, "differentially_detected", detected=True,
                                  buggy=buggy_result, original=original_result)
                # Exactly Java's closed-book channel: no entry, spec, candidate or tools.
                feedback = build_repair_feedback(original_summary, original_run)
                kind = "runtime_false_positive"
                if repairs >= MAX_TEST_REPAIRS:
                    reason = feedback
                    break
                try:
                    fixed = agent.repair_false_positive(tests, feedback)
                except Exception as exc:
                    logger.warning("Closed-book repair failed: %s", exc)
                    fixed = ""
            violation = repair_violation("python", tests, fixed) if kind == "runtime_false_positive" else ""
            repairs += 1
            total_repairs += 1
            history.append({"suite": suite, "repair_attempt": repairs, "type": kind,
                            "feedback": feedback, "tests_before": tests, "tests_after": fixed or "",
                            "rejection_reason": violation,
                            "repair_succeeded": bool(not violation and fixed and fixed != tests)})
            if violation:
                reason = violation
                break
            if not fixed or fixed == tests:
                reason = "test repair returned no change"
                break
            tests = fixed
        diagnostics.append({"suite": suite, "repair_attempts": repairs, "reason": reason})
    return result(suite_count, repairs, "suite_generation_failed", failed=True)


def process_entry(entry, index, agents, options):
    source_root = resolve_source_root(entry, options.source_project_root)
    base = copy.deepcopy(entry)
    if source_root is None:
        return base | {"status": "source_project_not_found", "filter_attempts": 0}, {
            "name": entry.get("name", f"entry-{index}"), "status": "source_project_not_found"
        }
    valid, reason = validate_entry(entry, source_root)
    if not valid:
        return base | {"status": "invalid_input", "reason": reason, "filter_attempts": 0}, {
            "name": entry.get("name", f"entry-{index}"), "status": "invalid_input", "reason": reason
        }

    options.work_dir.mkdir(parents=True, exist_ok=True)
    traces = []
    original_code = entry["code"]
    previous = ""
    retry_kind = ""
    retry_feedback = ""
    summaries = []
    for attempt in range(1, options.attempts + 1):
        attempt_dir = options.work_dir / f"entry-{index:03d}-attempt-{attempt:02d}"
        attempt_dir.mkdir(parents=True, exist_ok=True)
        bug_explorer = PythonSourceExplorer(source_root)
        filter_tool_traces = {}
        filters = {}
        buggy = ""
        bug = {}
        try:
            feedback = json.dumps({"reason": retry_feedback, "earlier_summaries": summaries}, ensure_ascii=False)
            if not retry_kind:
                bug = agents["bug"].generate(entry, explorer=bug_explorer)
            elif retry_kind == "detected_by_filter":
                bug = agents["bug"].enhance(entry, previous, feedback, explorer=bug_explorer)
            else:
                bug = agents["bug"].retry(entry, previous, feedback, explorer=bug_explorer)
            buggy = bug.get("buggy_code", "").strip()
            if not buggy or buggy.strip() == original_code.strip():
                traces.append({"attempt": attempt, "outcome": "bug_generation_empty"})
                retry_kind = ""
                continue
            if bug.get("bug_summary"):
                summaries.append(bug["bug_summary"])
            compiled, buggy, compile_error, compile_repairs = compile_candidate(
                agents["bug"], entry, buggy, source_root, bug_explorer)
            if not compiled:
                traces.append({"attempt": attempt, "outcome": "compile_failed",
                               "error": compile_error, "compile_repairs": compile_repairs})
                previous = buggy
                retry_kind, retry_feedback = "compile_failed", compile_error
                continue
            for label, model_agent in (("model_a", agents["filter_a"]), ("model_b", agents["filter_b"])):
                filter_tool_traces[label] = []
                filters[label] = run_filter(
                    entry, original_code, buggy, source_root, label, model_agent, options,
                    attempt_dir / label,
                    tool_trace=filter_tool_traces[label],
                )
                if filters[label].get("suite_generation_failed") or filters[label].get("detected"):
                    break
            if len(filters) != 2 or any(filters[k].get("detected") or filters[k].get("suite_generation_failed") for k in filters):
                detected = any(info.get("detected") for info in filters.values())
                retry_kind = "detected_by_filter" if detected else "suite_generation_failed"
                traces.append({"attempt": attempt, "outcome": retry_kind, "filters": filters,
                               "compile_repairs": compile_repairs})
                retry_feedback = json.dumps({key: {field: info.get(field) for field in
                    ("note", "test_code", "buggy_run", "suite_diagnostics")}
                    for key, info in filters.items()}, ensure_ascii=False)
                previous = buggy
                continue
            tests = "\n\n".join(filters[k]["test_code"] for k in ("model_a", "model_b"))
            validation = agents["judge"].validate(entry, original_code, buggy, tests)
            if not isinstance(validation, dict) or validation.get("is_valid_bug") is not True:
                traces.append({"attempt": attempt, "outcome": "equivalent_mutation", "validation": validation})
                previous = buggy
                retry_kind, retry_feedback = "equivalent_mutation", json.dumps(validation, ensure_ascii=False)
                continue
            accepted = base | {
                "buggy_code": [buggy], "bug_summary": bug.get("bug_summary", ""),
                "tests": [filters["model_a"]["test_code"], filters["model_b"]["test_code"]],
                "flag": "dual_filter_pass", "status": "accepted",
                "filter_results": {k: {key: value for key, value in v.items() if key != "test_code"} for k, v in filters.items()},
                "validation_result": validation, "filter_attempts": attempt,
                "bug_tool_trace": bug_explorer.trace,
                "bug_compile_repairs": compile_repairs,
            }
            traces.append({"attempt": attempt, "outcome": "accepted", "validation": validation})
            return accepted, {"name": entry.get("name", ""), "status": "accepted", "attempts": traces}
        except Exception as exc:
            traces.append({"attempt": attempt, "outcome": "error", "error": f"{type(exc).__name__}: {exc}"})
        finally:
            if traces and traces[-1].get("attempt") == attempt:
                traces[-1]["bug_tool_trace"] = bug_explorer.trace
                if buggy:
                    traces[-1].update(bug_code=buggy, bug_summary=bug.get("bug_summary", ""))
                for label, info in filters.items():
                    traces[-1][label] = {k: v for k, v in info.items() if k != "test_code"}
                    traces[-1][label]["generated_tests"] = info.get("test_code", "")
                if "filters" not in traces[-1]:
                    traces[-1]["filter_tool_traces"] = filter_tool_traces
            if not options.keep_workspaces:
                shutil.rmtree(attempt_dir, ignore_errors=True)
    return base | {"status": "rejected", "filter_attempts": options.attempts}, {
        "name": entry.get("name", ""), "status": "rejected", "attempts": traces
    }


def build_agents(options):
    def config(model, *, filter_b=False):
        return dual_model_config(model, filter_b=filter_b, gpt_api_endpoint=options.gpt_api_endpoint,
                                 qwen_api_endpoint=options.qwen_api_endpoint)
    agents = {
        "bug": PythonBugAgent(config(options.bug_model)),
        "filter_a": PythonFilterAgent(config(options.filter_model_a), temperature=0.2),
        "filter_b": PythonFilterAgent(config(options.filter_model_b, filter_b=True), temperature=0.2),
        "judge": PythonSemanticJudge(config(options.judge_model)),
    }
    for agent in agents.values():
        agent.usage_tracker = usage_tracker
    return agents


def main():
    parser = argparse.ArgumentParser(description="Python/pytest dual-filter mutation generation")
    parser.add_argument("--data-path", default="AdverBug/plotly_top5_extracted.json")
    parser.add_argument("--source-project-root", type=Path)
    parser.add_argument("--work-dir", type=Path, default=Path("AdverBug/adver_dual_py_work"))
    parser.add_argument("--results-path", type=Path, default=Path("AdverBug/final_results_py.json"))
    parser.add_argument("--stats-path", type=Path, default=Path("AdverBug/filter_stats_py.json"))
    parser.add_argument("--bug-model", default="gpt-5.6-luna")
    parser.add_argument("--judge-model", default="gpt-5.6-luna")
    parser.add_argument("--filter-model-a", default="gpt-5-nano")
    parser.add_argument("--filter-model-b", default="gpt-5.6-luna")
    parser.add_argument("--gpt-api-endpoint")
    parser.add_argument("--qwen-api-endpoint")
    parser.add_argument("--test-agent", choices=("restricted",), default="restricted")
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--suite-retries", type=int, default=1, choices=(1,),
                        help="Java parity: initial suite plus one independent rewrite")
    parser.add_argument("--repair-rounds", type=int, default=5, choices=(5,),
                        help="Java parity: five shared compile/runtime repairs per suite")
    parser.add_argument("--pytest-timeout", type=int, default=120)
    parser.add_argument("--python-executable", default="python")
    parser.add_argument("--in-place", action="store_true")
    parser.add_argument("--keep-workspaces", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--start-index", type=int, default=0)
    args = parser.parse_args()
    if args.attempts < 1:
        parser.error("attempts must be >= 1")
    entries = json.loads(Path(args.data_path).read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise SystemExit("data-path must contain a JSON list")
    entries = entries[args.start_index:]
    if args.limit is not None:
        entries = entries[:args.limit]
    if any(not entry.get("specification") for entry in entries):
        raise SystemExit("Every target requires a behavioral specification before running the filters")
    if args.in_place and (len(entries) != 1 or args.source_project_root != Path("/testbed")
                          or not Path("/.dockerenv").exists() or Path("/testbed").is_mount()):
        parser.error("--in-place requires one entry and a disposable Docker /testbed")
    options = Options(
        in_place=args.in_place,
        source_project_root=args.source_project_root,
        work_dir=args.work_dir,
        bug_model=args.bug_model,
        judge_model=args.judge_model,
        filter_model_a=args.filter_model_a,
        filter_model_b=args.filter_model_b,
        attempts=args.attempts,
        suite_retries=args.suite_retries,
        repair_rounds=args.repair_rounds,
        pytest_timeout=args.pytest_timeout,
        python_executable=args.python_executable,
        keep_workspaces=args.keep_workspaces,
        gpt_api_endpoint=args.gpt_api_endpoint,
        qwen_api_endpoint=args.qwen_api_endpoint,
    )
    agents = build_agents(options)
    results, stats = [], []
    for index, entry in enumerate(entries, args.start_index):
        usage_tracker.reset()
        started = time.perf_counter()
        result, trace = process_entry(entry, index, agents, options)
        trace.setdefault("attempts", [])
        trace["elapsed_seconds"] = round(time.perf_counter() - started, 3)
        trace["llm_usage"] = usage_tracker.summary()
        if trace["status"] == "rejected" and trace.get("attempts"):
            trace["status"] = trace["attempts"][-1]["outcome"]
        stats.append(trace)
        if result.get("status") == "accepted":
            results.append(result)
        atomic_json_dump(args.results_path, results)
        atomic_json_dump(args.stats_path, stats)
        print(f"[{index}] {entry.get('name', '')}: {result.get('status')}", flush=True)


if __name__ == "__main__":
    main()
