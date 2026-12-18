"""Dual-filter adversarial bug generation for JavaScript/Jest projects.

The Java implementation in :mod:`adver_dual` edits a Maven project in place.
This version uses a disposable project copy or an isolated Docker /testbed, because JavaScript projects often
have a mixture of Jest, ESM and CommonJS configuration and are unsafe to
mutate in the source checkout.  For every candidate it:

1. asks the shared bug-generation model for a JavaScript mutation;
2. removes existing tests in test-like directories;
3. asks each filter for independent Jest suites until a filter rejects;
4. checks the original only when a suite fails on the mutation;
5. keeps a mutation only when the semantic judge considers it a real bug and
   both suites miss it.

Example::

    python AdverBug/adver_dual_js.py --data-path dataset/js/CyberChef.json \
      --results-path results/js_dual.json --stats-path results/js_stats.json

The project root can be supplied with ``--project-root``; otherwise the
``project_root`` field in each dataset entry is used.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bug_generation_agent import BugGenerationAgent  # noqa: E402
from js_test_setup import prepare_suite, relative_import
from repair_guard import js_failure_kind, js_repair_kind, repair_violation
from usage_tracker import usage_tracker
from py_filter_agent import _LLMAgent
from py_source_tools import PythonSourceExplorer, INSTRUCTIONS, TOOLS
from llm_config import dual_model_config  # noqa: E402
from screen_js_repo import detect_build, find_jest_binary, setup_deps  # noqa: E402


def _load_test_cleaner():
    """Load the repository's canonical JavaScript test deletion routine."""
    try:
        from gen_test.gen_javascript_testfiles import delete_test_files_in_test_dirs
        return delete_test_files_in_test_dirs
    except (ImportError, AttributeError):
        return _fallback_delete_tests


def _fallback_delete_tests(project_root):
    """Conservative fallback matching the generator's test-directory policy."""
    test_names = {"test", "tests", "__test__", "__tests__", "testing"}
    ignored = {".git", "node_modules", "dist", "build", "coverage"}
    deleted = []
    root = Path(project_root)
    for directory, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ignored]
        if Path(directory).name.lower() not in test_names:
            continue
        for name in files:
            if Path(name).suffix.lower() in {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}:
                path = Path(directory) / name
                try:
                    path.unlink()
                    deleted.append(str(path))
                except OSError:
                    pass
    return deleted


delete_test_files_in_test_dirs = _load_test_cleaner()


def _parse_json(text):
    decoder = json.JSONDecoder()
    text = (text or "").strip()
    candidates = [text]
    fenced = re.search(r"```(?:json)?\s*\n?(.*?)```", text, re.I | re.S)
    if fenced:
        candidates.insert(0, fenced.group(1).strip())
    for candidate in candidates:
        try:
            value, _ = decoder.raw_decode(candidate)
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass
    start = text.find("{")
    while start >= 0:
        try:
            value, _ = decoder.raw_decode(text[start:])
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            start = text.find("{", start + 1)
        else:
            break
    return {}


def _extract_code(text):
    text = (text or "").strip()
    match = re.search(r"```(?:javascript|js|jsx|mjs|typescript|ts)?\s*\n?(.*?)```", text, re.I | re.S)
    if match:
        text = match.group(1).strip()
    return text.replace("```javascript", "").replace("```js", "").replace("```", "").strip()


def _tail(proc, limit=500):
    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    return output.strip()[-limit:]


class JavaScriptSourceExplorer(PythonSourceExplorer):
    extensions = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}
    excluded = PythonSourceExplorer.excluded | {
        "node_modules", "__tests__", "__test__", "__mocks__", "fixtures", "coverage", "spec", "specs",
    }

    def _files(self, name="."):
        return [path for path in super()._files(name)
                if not re.search(r"(?:^|[._-])(?:test|tests|spec)(?:[._-]|$)", path.stem, re.I)]


class _JSLLMAgent(_LLMAgent):
    usage_tracker = usage_tracker
    instructions = INSTRUCTIONS.replace("Python", "JavaScript")
    tools = [{"type": "function", "function": {
        **TOOLS[0]["function"],
        "description": TOOLS[0]["function"]["description"].replace("Python", "JavaScript").replace(".py", ".js"),
    }}]
    explorer = None


def function_context(entry, original_code, buggy_code=""):
    specification = entry.get("specification") or "Infer behavior from the specification and its surrounding module."
    if isinstance(specification, list):
        specification = "\n\n".join(map(str, specification))
    reference = f"Original function:\n{original_code}\n" if original_code else ""
    return f"""Function name: {entry.get('name', '')}
Source file: {entry.get('src_file', '')}
Test file: {entry.get('test_file', '')}
Class: {entry.get('class_name') or 'standalone function'}
Exported name: {entry.get('exported_name') or entry.get('class_exported_name') or ''}
Export kind: {entry.get('export_kind') or entry.get('class_export_kind') or 'unknown'}
Module imports recorded by the extractor: {entry.get('imports', [])}

{reference}
Supplied implementation:
```javascript
{buggy_code}
```

Behavioral context:
{specification}
"""


class JavaScriptFilterAgent(_JSLLMAgent):
    """Generate and repair complete Jest test files."""
    def generate_tests(self, entry, original_code, buggy_code):
        module_path = relative_import(entry["src_file"], entry["test_file"])
        prompt = f"""Generate a complete JavaScript unit-test file for Jest.
Return only source code, never Markdown or an explanation. The file must be
collectable by the project's existing Jest setup and must pass against the
original implementation. Follow the module system shown by the source file
(ESM import/export or CommonJS require/module.exports), use only dependencies
already available in the project, and import the specified source file by
relative path from the test file. Avoid package entry points that resolve to
a stale build, dist bundle, or a different CJS/ESM implementation. Use describe/test(or it)/expect. Cover normal,
boundary, invalid-input, and relevant state/dependency behavior. Do not read
or reuse any pre-existing test file. Derive assertions from the specification,
not from the potentially defective implementation. Avoid empty tests, tautologies,
and catch-and-ignore blocks.
The exact target module specifier is {module_path!r}. Use this path for the target.
Use Jest globals, never node:test. In ESM, import {{ jest }} from '@jest/globals'
when using jest APIs. Use import or await import() for ESM dependencies.
Register test cases synchronously even when module loading is asynchronous.

{function_context(entry, "", buggy_code)}"""
        return _extract_code(self.call([
            {"role": "system", "content": "You are a careful JavaScript test engineer working with Jest. Return only the requested test source."},
            {"role": "user", "content": prompt},
        ], explorer=self.explorer))

    def fix_compile(self, tests, feedback):
        return _extract_code(self.call([
            {"role": "system", "content": "Repair Jest syntax, imports and module loading. Preserve inputs and assertions. Return only the complete source."},
            {"role": "user", "content": f"{tests}\nNode syntax diagnostics:\n{feedback}"},
        ], explorer=self.explorer))

    def repair_runtime(self, tests, feedback):
        return _extract_code(self.call([
            {"role": "system", "content": "Repair Jest runtime errors using only the supplied test and diagnostics."},
            {"role": "user", "content": f"""Fix the failing fixture, dependency mock, constructor or API usage.
Keep test cases, inputs, expected values and assertion behavior unchanged. For obsolete Jest
matchers use only exact aliases such as toThrowError to toThrow. Never mock the target,
skip a case, catch an assertion or replace the implementation. If no safe repair is possible,
return the original suite. Return only the complete JavaScript file.
Tests:
{tests}
Original Jest diagnostics:
{feedback}"""},
        ]))

    def repair_false_positive(self, tests, feedback):
        # Closed-book repair, matching the Java differential protocol.
        return _extract_code(self.call([
            {"role": "system", "content": "Return only a complete Jest test file."},
            {"role": "user", "content": f"""This suite failed on the correct original implementation.
Use only the tests and output below. Fix imports, setup, construction or API usage.
Preserve all assertions, expected values, inputs and test counts. Never skip tests or
swallow exceptions. For assertion mismatches return the suite unchanged.
Tests:
{tests}
Original Jest output:
{feedback}"""},
        ]))


class JavaScriptSemanticJudge(_JSLLMAgent):
    def __init__(self, config, **kwargs):
        super().__init__(config, temperature=0.2, max_tokens=4096, **kwargs)

    def validate(self, entry, original_code, buggy_code, tests):
        prompt = f"""Decide whether the candidate mutation is a real,
reachable JavaScript semantic bug. Ignore formatting, renaming, unreachable
code, equivalent rewrites, and syntax-only changes. Return JSON only:
{{\"is_valid_bug\": true/false, \"reason\": \"brief explanation\"}}.

{function_context(entry, original_code, buggy_code)}
Candidate Jest tests:
```javascript
{tests}
```"""
        value = _parse_json(self.call([
            {"role": "system", "content": "You are a conservative semantic bug judge for JavaScript."},
            {"role": "user", "content": prompt},
        ]))
        return value if isinstance(value.get("is_valid_bug"), bool) else {
            "is_valid_bug": False, "reason": "unparseable judge response"
        }


def js_specification(entry):
    """Add module metadata to the shared multi-language bug prompt."""
    return "\n".join([
        str(entry.get("specification") or "Infer behavior from code."),
        f"Module path: {entry.get('src_file', '')}",
        f"Recorded imports: {entry.get('imports', [])}",
        f"Export metadata: {entry.get('export_kind') or entry.get('class_export_kind') or 'unknown'} / {entry.get('exported_name') or entry.get('class_exported_name') or ''}",
    ])


def copy_project(source, destination):
    ignored_names = {".git", "dist", "build", "coverage", ".nyc_output", ".adverbug_jest_smoke"}
    def ignore(_directory, names):
        if "node_modules" in Path(_directory).relative_to(source).parts:
            return []
        return [name for name in names if name in ignored_names]
    shutil.copytree(source, destination, ignore=ignore, symlinks=True)


def resolve_source_root(entry, explicit):
    if explicit and explicit.is_dir():
        return explicit.resolve()
    recorded = entry.get("project_root")
    if recorded and Path(recorded).is_dir():
        return Path(recorded).resolve()
    return None


def patch_function(source_file, entry, replacement):
    """Replace the extractor's line span, falling back to unique exact text."""
    original = source_file.read_text(encoding="utf-8", errors="ignore")
    lines = original.splitlines(keepends=True)
    start, end = entry.get("start_line"), entry.get("end_line")
    old = str(entry.get("code") or "")
    if isinstance(start, int) and isinstance(end, int) and 1 <= start <= end <= len(lines):
        selected = "".join(lines[start - 1:end])
        if old and selected.count(old) == 1:
            patched = selected.replace(old, replacement.rstrip("\n") + ("\n" if old.endswith("\n") else ""), 1)
            source_file.write_text("".join(lines[:start - 1]) + patched + "".join(lines[end:]), encoding="utf-8")
            return {"method": "line_range", "start_line": start, "end_line": end}
    count = original.count(old) if old else 0
    if count != 1:
        raise ValueError(f"ambiguous function replacement ({count} exact matches)")
    source_file.write_text(original.replace(old, replacement, 1), encoding="utf-8")
    return {"method": "exact_text", "occurrences": count}


def syntax_check(source_file, project):
    if source_file.suffix.lower() not in {".js", ".mjs", ".cjs"}:
        return True, ""
    try:
        proc = subprocess.run(["node", "--check", str(source_file)], cwd=project,
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"node syntax check failed: {exc}"
    return proc.returncode == 0, _tail(proc, 1200)


def working_jest(project):
    candidates = (find_jest_binary(str(project)),
                  project / ".adverbug_jest_runtime/node_modules/.bin/jest", shutil.which("jest"))
    errors = []
    for binary in dict.fromkeys(str(path) for path in candidates if path):
        if not os.access(binary, os.X_OK):
            continue
        try:
            proc = subprocess.run([binary, "--version"], cwd=project, timeout=15,
                                  capture_output=True, text=True)
            if proc.returncode == 0 and re.search(r"\d+\.\d+", proc.stdout):
                return binary, ""
            errors.append(f"{binary}: {_tail(proc)}")
        except (OSError, subprocess.TimeoutExpired) as exc:
            errors.append(str(exc))
    return None, "; ".join(errors) or "Jest not found"


def ensure_jest(project, timeout):
    binary, error = working_jest(project)
    if binary:
        return True, binary, ""
    build = detect_build(str(project))
    if not build:
        return False, binary, error
    ok, reason = setup_deps(str(project), build["lockfile_mgr"], timeout)
    if not ok:
        return False, binary, reason or error
    binary, error = working_jest(project)
    return bool(binary), binary, error


def read_target_execution(directory, target):
    source, start = target
    try:
        coverage = json.loads((directory / "coverage-final.json").read_text())
        record = coverage.get(str(source))
        if not record:
            return {"source": str(source), "reported": False, "calls": None}
        matches = [record["f"][key] for key, fn in record["fnMap"].items()
                   if fn["loc"]["start"]["line"] == start]
        return {"source": str(source), "reported": True,
                "calls": matches[0] if len(matches) == 1 else None}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def run_jest(project, test_file, binary, timeout, report_path, target=None):
    report_path.unlink(missing_ok=True)
    relative = test_file.relative_to(project).as_posix()
    # Do not inherit a repository's native Jest configuration.  Some selected
    # projects use a restrictive testMatch (undici), while others intentionally
    # contain malformed/duplicate fixture package.json files (eslint).  A
    # per-suite config also ensures that deleted original tests and unrelated
    # fixtures cannot affect the benchmark result.
    config_dir = Path(tempfile.mkdtemp(prefix="adver-jest-", dir=report_path.parent))
    config_path = config_dir / "jest.config.cjs"
    config_path.write_text(
        "module.exports = {\n"
        f"  rootDir: {json.dumps(str(project))},\n"
        f"  roots: [{json.dumps(str(test_file.parent))}],\n"
        f"  testMatch: [{json.dumps(str(test_file))}],\n"
        "  testEnvironment: 'node',\n"
        "  transform: {},\n"
        "  clearMocks: true,\n"
        "  restoreMocks: true,\n"
        "};\n",
        encoding="utf-8",
    )
    cmd = [binary, "--no-cache", "--runTestsByPath", relative, "--runInBand", "--ci",
           f"--config={config_path}", "--json",
           f"--outputFile={report_path}"]
    if target:
        cmd.extend(["--coverage", "--coverageProvider=v8", "--coverageReporters=json",
                    f"--coverageDirectory={config_dir}"])
    try:
        proc = subprocess.run(cmd, cwd=project, capture_output=True, text=True, timeout=timeout,
                              env={**os.environ, "CI": "1",
                                   "NODE_OPTIONS": (os.environ.get("NODE_OPTIONS", "") + " --experimental-vm-modules").strip(),
                                   "JEST_CACHE_DIRECTORY": str(project / ".jest-cache")})
        status = parse_jest_report(report_path)
        executed = sum(value in ("passed", "failed") for value in status["tests"].values())
        return {"returncode": proc.returncode, "passed": proc.returncode == 0 and executed > 0,
                "total_cases": executed,
                "target_execution": read_target_execution(config_dir, target) if target else None,
                "tests": status["tests"], "load_error": status.get("load_error", False),
                "failure_kinds": status.get("failure_kinds", []),
                "output": _tail(proc, 3000)}
    except subprocess.TimeoutExpired as exc:
        return {"returncode": -1, "passed": False, "total_cases": 0,
                "tests": {}, "output": f"Jest timeout: {exc}"}
    finally:
        shutil.rmtree(config_dir, ignore_errors=True)


def parse_jest_report(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"tests": {}}
    tests = {}
    failures = set()
    for suite in data.get("testResults", []):
        for result in suite.get("assertionResults", []):
            name = result.get("fullName") or result.get("title", "")
            status = result.get("status", "unknown")
            tests[f"{len(tests)}:{name}"] = status
            if status == "failed":
                for message in result.get("failureMessages") or [""]:
                    failures.add(js_failure_kind(message))
    # A top-level assertion can also fail before Jest registers any cases.
    # Only explicit module/parse diagnostics qualify for source-assisted repair.
    load_error = not tests and any(
        re.search(r"Cannot find module|MODULE_NOT_FOUND|SyntaxError:|unexpected token|"
                  r"does not provide an export|Must use import to load ES Module",
                  str(suite.get("message") or suite.get("failureMessage") or suite.get("testExecError")), re.I)
        for suite in data.get("testResults", [])
    )
    return {"tests": tests, "load_error": load_error, "failure_kinds": sorted(failures)}


class JavaScriptBugAgent(_JSLLMAgent, BugGenerationAgent):
    """Reuse the shared prompts without invoking Java-only source tools."""

    def _request_bug(self, system_prompt, user_prompt):
        return self._parse_bug_response(self.call([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ], explorer=self.explorer, max_tool_calls=2))

    def fix_bug_prompt(self, candidate, error):
        return _extract_code(self.call([
            {"role": "system", "content": "Repair syntax only. Preserve the mutation and return only JavaScript."},
            {"role": "user", "content": f"{candidate}\nNode syntax diagnostics:\n{error}"},
        ], explorer=self.explorer, max_tool_calls=2))


def trivial_test_violation(tests):
    if not tests.strip():
        return "empty suite"
    if re.search(r"\b(?:placeholder|actual test logic would go here|actual implementation needed)\b", tests, re.I):
        return "placeholder test content"
    if re.search(r"\bexpect\s*\(\s*(true|false|null|undefined|\d+)\s*\)\s*\.to(?:Be|Equal)\s*\(\s*\1\s*\)", tests):
        return "tautological assertion"
    if re.search(r"\b(?:it|test)\s*\([^\n]*?=>\s*\{\s*\}\s*\)", tests):
        return "empty test"
    return None


def evaluate_filter_model(entry, original_code, buggy_code, project, source_file,
                          agent, options, work_dir, model_label):
    test_rel = entry.get("test_file") or f".adverbug_generated/{model_label}.test.js"
    test_file = (project / test_rel).resolve()
    info = {"model": agent.model, "detected": False, "suite_generation_failed": True,
            "note": "suite_generation_failed", "total_cases": 0, "suite_history": [],
            "repair_history": [], "generated_tests": ""}
    if not test_file.is_relative_to(project) or test_file == source_file:
        return {**info, "feedback": "invalid test path"}
    test_file.parent.mkdir(parents=True, exist_ok=True)
    entry = {**entry, "test_file": test_file.relative_to(project).as_posix()}
    ok, binary, error = ensure_jest(project, options.jest_install_timeout)
    if not ok:
        return {**info, "feedback": error}
    original = source_file.read_bytes()
    requested_test = test_file
    alternate_files = set()
    existing = test_file.read_bytes() if test_file.exists() else None
    try:
        patch_function(source_file, entry, buggy_code)
        mutated = source_file.read_bytes()
        target = [(source_file, entry.get("callable_start_line") or entry.get("start_line"))] if getattr(options, "in_place", False) else []
        for index in range(1, options.suite_retries + 2):
            source_file.write_bytes(mutated)
            test_file.unlink(missing_ok=True)
            agent.explorer = JavaScriptSourceExplorer(project)
            agent.explorer.trace = info.setdefault("tool_trace", [])
            suite = {"suite_index": index, "repair_attempts": 0}
            info["suite_history"].append(suite)
            info.update(total_cases=0, generated_tests="", repair_attempts=0, suite_index=index,
                        original_run=None, buggy_run=None)
            try:
                tests = agent.generate_tests(entry, original_code, buggy_code)
            except Exception as exc:
                suite["error"] = f"test generation failed: {exc}"
                continue
            while True:
                info.pop("original_run", None)
                info.pop("buggy_run", None)
                tests, suffix = prepare_suite(project, entry, tests or "")
                if suffix != test_file.suffix:
                    test_file.unlink(missing_ok=True)
                    test_file = requested_test.with_suffix(suffix)
                    if test_file != requested_test:
                        if test_file.exists() or test_file.is_symlink():
                            raise ValueError(f"Alternate Jest file already exists: {test_file}")
                        alternate_files.add(test_file)
                info["test_file"] = test_file.relative_to(project).as_posix()
                info.update(generated_tests=tests, suite_index=index,
                            repair_attempts=suite["repair_attempts"])
                violation = trivial_test_violation(tests or "")
                if violation:
                    suite["error"] = violation
                    break
                source_file.write_bytes(mutated)
                test_file.write_text(tests, encoding="utf-8")
                valid, feedback = syntax_check(test_file, project)
                kind = "compile"
                if valid:
                    buggy = run_jest(project, test_file, binary, options.jest_timeout,
                                     work_dir / f"{model_label}_buggy.json", *target)
                    info.update(buggy_run=buggy, total_cases=buggy["total_cases"])
                    if buggy["passed"]:
                        return {**info, "suite_generation_failed": False, "note": "passed_on_buggy"}
                    source_file.write_bytes(original)
                    test_file.write_text(tests, encoding="utf-8")
                    baseline = run_jest(project, test_file, binary, options.jest_timeout,
                                        work_dir / f"{model_label}_original.json", *target)
                    info["original_run"] = baseline
                    if baseline["passed"]:
                        return {**info, "suite_generation_failed": False, "detected": True,
                                "note": "differential_failure", "feedback": buggy["output"],
                                "original_total_cases": baseline["total_cases"]}
                    # Reopen source tools only on the candidate, never on the reference.
                    source_file.write_bytes(mutated)
                    test_file.unlink(missing_ok=True)
                    kind = js_repair_kind(buggy, baseline)
                    feedback = (buggy if kind == "load" else baseline)["output"] or "No passing Jest cases executed on original."
                if suite["repair_attempts"] >= options.repair_rounds:
                    suite["error"] = feedback
                    break
                violation = ""
                try:
                    if kind in ("runtime", "false_positive"):
                        repair = agent.repair_runtime if kind == "runtime" else agent.repair_false_positive
                        fixed = repair(tests, feedback)
                        violation = repair_violation("javascript", tests, fixed, runtime=kind == "runtime")
                    else:
                        fixed = agent.fix_compile(tests, feedback)
                except Exception as exc:
                    fixed = ""
                    violation = f"{kind} repair failed: {exc}"
                suite["repair_attempts"] += 1
                info["repair_attempts"] = suite["repair_attempts"]
                info["repair_history"].append({"suite_index": index, "feedback": feedback,
                                               "kind": kind, "rejection_reason": violation,
                                               "repair_succeeded": bool(not violation and fixed and fixed.strip() != tests.strip()),
                                               "tests_before": tests, "tests_after": fixed})
                if violation:
                    suite["error"] = violation
                    break
                if not fixed or fixed.strip() == tests.strip():
                    suite["error"] = "repair returned no change"
                    break
                tests = fixed
        return {**info, "feedback": suite["error"]}
    finally:
        source_file.write_bytes(original)
        for alternate in alternate_files:
            alternate.unlink(missing_ok=True)
        test_file = requested_test
        if existing is None:
            test_file.unlink(missing_ok=True)
        else:
            test_file.write_bytes(existing)


def process_entry(entry, source_root, options, bug_agent, judge, filter_agents, workspace):
    source_file = (workspace / entry["src_file"]).resolve()
    code = entry.get("code") or ""
    if not source_file.is_relative_to(workspace) or not source_file.is_file() or not code.strip():
        return {**entry, "status": "skipped", "reason": "invalid source path or empty code"}, []
    if not getattr(options, "in_place", False):
        delete_test_files_in_test_dirs(str(workspace))
    original = source_file.read_bytes()
    specification = js_specification(entry)
    bug_agent.explorer = JavaScriptSourceExplorer(workspace)
    traces, summaries = [], []
    retry = None
    context = dict(language="javascript", context=entry)
    for attempt in range(1, options.attempts + 1):
        bug_agent.explorer.trace = []
        trace = {"attempt": attempt, "bug_tool_trace": bug_agent.explorer.trace}
        traces.append(trace)
        if retry is None:
            bug = bug_agent.init_bug_prompt(code, specification, **context)
        else:
            candidate, feedback, detected_tests = retry
            args = (code, candidate, feedback, specification)
            if detected_tests:
                bug = bug_agent.enhance_bug_prompt(*args, **context, test_source=detected_tests,
                                                   previous_summaries=summaries)
            else:
                bug = bug_agent.retry_bug_prompt(*args, **context, previous_summaries=summaries)
        retry = None
        if not isinstance(bug, dict):
            trace["outcome"] = "bug_generation_error"
            continue
        candidate = (bug.get("buggy_code") or "").strip()
        if not candidate or candidate == code.strip():
            trace["outcome"] = "bug_generation_empty"
            continue
        summary = bug.get("bug_summary", "")
        trace.update(bug_code=candidate, bug_summary=summary)
        if summary:
            summaries.append(summary)
        try:
            for repair in range(4):
                source_file.write_bytes(original)
                patch_function(source_file, entry, candidate)
                valid, error = syntax_check(source_file, workspace)
                if valid or repair == 3:
                    break
                fixed = bug_agent.fix_bug_prompt(candidate, error)
                if not fixed or fixed.strip() in (candidate, code.strip()):
                    break
                candidate = fixed.strip()
                trace.update(bug_code=candidate, syntax_repairs=repair + 1)
        except (ValueError, OSError) as exc:
            trace.update(outcome="patch_failed", error=str(exc))
            retry = (candidate, str(exc), None)
            continue
        finally:
            source_file.write_bytes(original)
        if not valid:
            trace.update(outcome="compile_failed", compile_error=error)
            retry = (candidate, f"JavaScript syntax check failed: {error}", None)
            continue
        results, tests = {}, []
        for label, agent in zip(("model_a", "model_b"), filter_agents, strict=True):
            info = evaluate_filter_model(entry, code, candidate, workspace, source_file,
                                         agent, options, getattr(options, "report_dir", workspace), label)
            info["suite"] = info.get("suite_index", 0)
            info["suite_diagnostics"] = info.pop("suite_history", [])
            trace[label] = info
            results[label] = {k: v for k, v in info.items() if k != "generated_tests"}
            tests.append(info["generated_tests"])
            if info["detected"]:
                trace["outcome"] = "detected_by_filter"
                retry = (candidate, info["feedback"], tests[-1])
                break
            if info["suite_generation_failed"]:
                trace["outcome"] = "suite_generation_failed"
                retry = (candidate, "No valid suite generated. " + info["feedback"], None)
                break
        if retry:
            continue
        validation = judge.validate(entry, code, candidate, "\n\n".join(tests))
        trace["validation"] = validation
        if validation.get("is_valid_bug") is True:
            trace["outcome"] = "accepted"
            return {**entry, "status": "accepted", "flag": "dual_filter_pass",
                    "buggy_code": [candidate], "bug_summary": summary, "tests": tests,
                    "filter_results": results, "validation_result": validation,
                    "filter_attempts": attempt}, traces
        trace["outcome"] = "equivalent_mutation"
        retry = (candidate, f"Semantic judge rejected candidate: {validation.get('reason', '')}", None)
    return {**entry, "status": traces[-1]["outcome"], "flag": "not_accepted",
            "filter_attempts": len(traces)}, traces


def make_config(args, model, *, filter_b=False):
    return dual_model_config(model, filter_b=filter_b, api_key=args.api_key, api_endpoint=args.api_endpoint,
                             gpt_api_endpoint=args.gpt_api_endpoint, qwen_api_endpoint=args.qwen_api_endpoint)


def persist_outputs(args, results, stats):
    for name, data in ((args.results_path, results), (args.stats_path, stats)):
        path = Path(name)
        paths = [path]
        if args.results_dir:
            paths.append(Path(args.results_dir) / path.name)
        for dest in paths:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=dest.parent, encoding="utf-8", delete=False) as out:
                json.dump(data, out, ensure_ascii=False, indent=2)
            os.replace(out.name, dest)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate adversarial JavaScript bugs filtered by two Jest agents")
    parser.add_argument("--data-path", required=True)
    parser.add_argument("--project-root")
    parser.add_argument("--results-path", default="final_results_js.json")
    parser.add_argument("--stats-path", default="filter_stats_js.json")
    parser.add_argument("--work-dir", default=None)
    parser.add_argument("--bug-model", default="gpt-5.6-luna")
    parser.add_argument("--judge-model", default="gpt-5.6-luna")
    parser.add_argument("--filter-model-a", default="gpt-5-nano")
    parser.add_argument("--filter-model-b", default="gpt-5.6-luna")
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--api-endpoint", default=None)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--suite-retries", type=int, default=1, choices=(1,))
    parser.add_argument("--repair-rounds", type=int, default=5, choices=(5,))
    parser.add_argument("--jest-timeout", type=int, default=180)
    parser.add_argument("--jest-install-timeout", type=int, default=900)
    parser.add_argument("--in-place", action="store_true")
    parser.add_argument("--keep-workspaces", action="store_true")
    parser.add_argument("--gpt-api-endpoint")
    parser.add_argument("--qwen-api-endpoint")
    parser.add_argument("--start-index", type=int, default=0)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--results-dir")
    parser.add_argument("--test-agent", choices=("restricted",), default="restricted")
    args = parser.parse_args(argv)
    if (min(args.attempts, args.jest_timeout, args.jest_install_timeout) < 1
            or min(args.limit, args.start_index, args.repair_rounds) < 0):
        parser.error("Invalid attempt count, range or timeout")
    data = json.loads(Path(args.data_path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("functions") or data.get("entries") or [data]
    data = data[args.start_index:][:args.limit or None]
    if args.in_place and (len(data) != 1 or args.project_root != "/testbed"
                          or not Path("/.dockerenv").exists() or Path("/testbed").is_mount()):
        parser.error("--in-place requires one entry and a disposable Docker /testbed")
    bug_agent = JavaScriptBugAgent(make_config(args, args.bug_model), temperature=0.5)
    judge = JavaScriptSemanticJudge(make_config(args, args.judge_model))
    configs = [make_config(args, args.filter_model_a), make_config(args, args.filter_model_b, filter_b=True)]
    filters = [JavaScriptFilterAgent(config, temperature=0.2) for config in configs]
    results, stats = [], []
    persist_outputs(args, results, stats)
    if args.work_dir:
        Path(args.work_dir).mkdir(parents=True, exist_ok=True)
    explicit = Path(args.project_root).resolve() if args.project_root else None
    for index, entry in enumerate(data, args.start_index):
        usage_tracker.reset()
        started = time.perf_counter()
        attempts = []
        directory = Path(tempfile.mkdtemp(prefix=f"adverbug-js-{index}-", dir=args.work_dir)).resolve()
        try:
            root = resolve_source_root(entry, explicit)
            if not root or not entry.get("src_file"):
                result = {"status": "skipped", "reason": "missing project root or src_file"}
            elif directory.is_relative_to(root):
                raise ValueError("work directory must be outside project root")
            else:
                if args.in_place:
                    workspace = root
                    args.report_dir = directory
                else:
                    workspace = directory / "project"
                    copy_project(root, workspace)
                result, attempts = process_entry(entry, root, args, bug_agent, judge, filters, workspace)
        except Exception as exc:
            result = {"status": "failed", "reason": str(exc)}
        finally:
            if not args.keep_workspaces and not args.work_dir:
                shutil.rmtree(directory, ignore_errors=True)
        if result["status"] == "accepted":
            results.append(result)
        stats.append({"index": index, "name": entry.get("name"), "status": result["status"],
                      "reason": result.get("reason", ""), "attempts": attempts,
                      "elapsed_seconds": round(time.perf_counter() - started, 3),
                      "llm_usage": usage_tracker.summary()})
        persist_outputs(args, results, stats)
        print(f"[{index}] {entry.get('name', '')}: {result['status']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
