"""Executable Java restricted-filter policy expressed with Python test fixtures."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from AdverBug import adver_dual_py as workflow
from AdverBug.py_runner import PytestRun

TESTS = "from sample import work\ndef test_value():\n    assert work() == 1\n"


class Agent:
    model = "offline-filter"

    def __init__(self):
        self.generated, self.compile_repairs, self.runtime_repairs = [], [], []
        self.initial = TESTS
        self.fix = lambda tests: tests + "\n# repaired\n"

    def generate_tests(self, *args, explorer):
        self.generated.append(explorer)
        return self.initial

    def repair_tests(self, *args, explorer):
        tests, feedback = args[-2:]
        self.compile_repairs.append((tests, feedback, explorer))
        return self.fix(tests)

    def repair_false_positive(self, tests, feedback):
        self.runtime_repairs.append((tests, feedback))
        return self.fix(tests)


@pytest.fixture
def harness(tmp_path, monkeypatch):
    project = tmp_path / "original"
    project.mkdir()
    original = "def work():\n    return 1\n"
    candidate = "def work():\n    return 2\n"
    (project / "sample.py").write_text(original)
    script, collection_script, calls = [], [], []

    def run(root, test_file, report_file, *, collect_only=False, **kwargs):
        source = (root / "sample.py").read_text()
        calls.append({"source": source, "collect_only": collect_only, "tests": test_file.read_text()})
        if collect_only:
            error = collection_script.pop(0) if collection_script else ""
            report = {"collectors": [{"nodeid": str(test_file.relative_to(root)),
                       "outcome": "failed" if error else "passed", "longrepr": error, "result": []}]}
            return PytestRun(2 if error else 0, "", "", str(report_file), report)
        outcome, error = script.pop(0)
        if outcome == "timeout":
            return PytestRun(-1, "", "", str(report_file), None, True, "pytest timeout")
        test = {"nodeid": str(test_file.relative_to(root)) + "::test_value", "outcome": outcome}
        if error:
            test["call"] = {"crash": {"message": error}}
        return PytestRun(0 if outcome in {"passed", "skipped"} else 1,
                         "", "", str(report_file), {"tests": [test]})

    monkeypatch.setattr(workflow, "run_pytest", run)
    agent = Agent()
    options = SimpleNamespace(suite_retries=0, python_executable="python", pytest_timeout=10)
    entry = {"name": "work", "src_file": "sample.py", "code": original, "specification": "Returns one."}

    def invoke(**kwargs):
        return workflow.run_filter(entry, original, candidate, project, "model_a", agent,
                                   options, tmp_path / "attempt", **kwargs)

    return SimpleNamespace(agent=agent, script=script, collection_script=collection_script,
                           calls=calls, invoke=invoke, options=options, original=original,
                           candidate=candidate, entry=entry, project=project)


def test_pass_on_bug_requires_no_original_run(harness):
    harness.script.append(("passed", ""))
    result = harness.invoke()
    assert not result["detected"] and not result["suite_generation_failed"]
    assert result["original_run"] is None
    assert [c["source"] for c in harness.calls] == [harness.candidate] * 2


@pytest.mark.parametrize("outcome,error", [
    ("failed", "AssertionError: mismatch"), ("failed", "ValueError: mutation"),
    ("error", "RuntimeError: setup"), ("timeout", ""), ("skipped", ""),
])
def test_any_bug_failure_is_differentially_detected_when_original_passes(harness, outcome, error):
    harness.script.extend([(outcome, error), ("passed", "")])
    result = harness.invoke()
    assert result["detected"] and not result["suite_generation_failed"]
    assert not harness.agent.runtime_repairs
    assert [c["source"] for c in harness.calls] == [harness.candidate, harness.candidate, harness.original]


def test_original_failure_repairs_closed_book_and_retests_bug(harness):
    harness.script.extend([("failed", "ValueError: BUG_ONLY_SECRET"),
                           ("failed", "ValueError: ORIGINAL_FIXTURE_ERROR"), ("passed", "")])
    result = harness.invoke()
    assert not result["suite_generation_failed"]
    assert result["repair_attempts"] == 1
    assert not harness.agent.compile_repairs
    tests, feedback = harness.agent.runtime_repairs[0]
    assert tests == TESTS and "ORIGINAL_FIXTURE_ERROR" in feedback
    assert "BUG_ONLY_SECRET" not in feedback
    assert [c["source"] for c in harness.calls] == [harness.candidate, harness.candidate,
        harness.original, harness.candidate, harness.candidate]


def test_collection_failure_uses_exploration_then_retries_bug(harness):
    harness.collection_script.append("ImportError: cannot import Widget")
    harness.script.append(("passed", ""))
    result = harness.invoke()
    assert not result["suite_generation_failed"]
    assert len(harness.agent.compile_repairs) == 1
    assert harness.agent.compile_repairs[0][2] is harness.agent.generated[0]
    assert not harness.agent.runtime_repairs
    assert all(c["source"] == harness.candidate for c in harness.calls)


def test_two_independent_suites_each_get_five_shared_repairs(harness):
    harness.options.suite_retries = 100  # Helper clamps like Java; CLI fixes it at one.
    harness.agent.initial = "def test_value(:"
    harness.agent.fix = lambda tests: TESTS if tests.startswith("def test_value(:") else tests + "\n# fixed\n"
    harness.script.extend([("failed", "ValueError: buggy"), ("failed", "ValueError: original")] * 10)
    result = harness.invoke()
    assert result["suite_generation_failed"] and not result["detected"]
    assert len(harness.agent.generated) == 2
    assert len(harness.agent.compile_repairs) == 2
    assert len(harness.agent.runtime_repairs) == 8
    assert result["repair_rounds"] == 10
    assert [s["repair_attempts"] for s in result["suite_diagnostics"]] == [5, 5]


def test_unchanged_repair_stops_suite_then_generates_independent_suite(harness):
    harness.options.suite_retries = 1
    harness.agent.fix = lambda tests: tests
    harness.script.extend([("failed", "AssertionError: bug"), ("failed", "AssertionError: original")] * 2)
    result = harness.invoke()
    assert result["suite_generation_failed"]
    assert len(harness.agent.generated) == 2 and len(harness.agent.runtime_repairs) == 2
    assert [s["repair_attempts"] for s in result["suite_diagnostics"]] == [1, 1]


def test_empty_and_trivial_suites_do_not_consume_repair_calls(harness):
    harness.options.suite_retries = 1
    harness.agent.initial = "def test_value():\n    assert True"
    result = harness.invoke()
    assert result["suite_generation_failed"]
    assert len(harness.agent.generated) == 2
    assert not harness.calls and not harness.agent.runtime_repairs
    assert all("trivial" in s["reason"] for s in result["suite_diagnostics"])


def test_supplied_final_suite_cannot_generate_another_independent_suite(harness):
    harness.options.suite_retries = 1
    harness.script.append(("passed", ""))
    result = harness.invoke(initial_tests=TESTS)
    assert result["suite"] == 1 and not harness.agent.generated


def test_generation_failure_still_allows_second_independent_suite(harness):
    harness.options.suite_retries = 1
    calls = []

    def generate(*args, explorer):
        calls.append(explorer)
        if len(calls) == 1:
            raise RuntimeError("fake transient model failure")
        return TESTS

    harness.agent.generate_tests = generate
    harness.script.append(("passed", ""))
    result = harness.invoke()
    assert result["suite"] == 2 and not result["suite_generation_failed"]
    assert "fake transient" in result["suite_diagnostics"][0]["generation_error"]


def test_real_pytest_detects_runtime_bug_with_identical_suite(tmp_path):
    project = tmp_path / "source"
    project.mkdir()
    original = "def work():\n    return 1\n"
    candidate = "def work():\n    raise ValueError('mutation')\n"
    (project / "sample.py").write_text(original)
    agent = Agent()
    options = SimpleNamespace(suite_retries=0, python_executable="python", pytest_timeout=10)
    result = workflow.run_filter({"name": "work", "src_file": "sample.py", "code": original},
        original, candidate, project, "model_a", agent, options, tmp_path / "run")
    assert result["detected"] and not result["suite_generation_failed"]
    assert result["buggy_run"]["runtime_errors"]
    assert result["original_run"]["clean"]
    assert not agent.runtime_repairs
    assert (project / "sample.py").read_text() == original


def test_real_pytest_supports_relative_work_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    project = tmp_path / "source"
    project.mkdir()
    original = "def work():\n    return 1\n"
    candidate = "def work():\n    return 2\n"
    (project / "sample.py").write_text(original)
    agent = Agent()
    agent.initial = "from sample import work\ndef test_positive():\n    assert work() > 0\n"
    options = SimpleNamespace(suite_retries=0, python_executable="python", pytest_timeout=10)
    result = workflow.run_filter({"name": "work", "src_file": "sample.py", "code": original},
        original, candidate, project, "model_a", agent, options, Path("relative_run"))
    assert result["note"] == "passed_on_buggy"
    assert result["original_run"] is None


def test_bug_compilation_has_three_repairs_and_verifies_last(harness):
    calls = []

    def fix(code, error, *, explorer):
        calls.append(error)
        return harness.candidate if len(calls) == 3 else code + " "

    valid, code, error, history = workflow.compile_candidate(
        SimpleNamespace(fix_compile=fix), harness.entry, "def work(:", harness.project, None)
    assert valid and code == harness.candidate and not error
    assert len(calls) == 3 and len(history) == 3


def test_bug_compilation_cannot_spend_an_unverified_fourth_repair(harness):
    calls = []

    def fix(code, error, *, explorer):
        calls.append(error)
        return code + " "

    valid, code, error, history = workflow.compile_candidate(
        SimpleNamespace(fix_compile=fix), harness.entry, "def work(:", harness.project, None)
    assert not valid and len(calls) == 3 and len(history) == 3


@pytest.mark.parametrize("first_outcome,next_method,filter_order", [
    ("detected_by_filter", "enhance", ["model_a", "model_a", "model_b"]),
    ("suite_generation_failed", "retry", ["model_a", "model_a", "model_b"]),
    ("equivalent_mutation", "retry", ["model_a", "model_b", "model_a", "model_b"]),
])
def test_candidate_retries_distinguish_detection_from_other_rejections(
        tmp_path, monkeypatch, first_outcome, next_method, filter_order):
    root = tmp_path / "source"
    root.mkdir()
    code = "def work():\n    return 1\n"
    (root / "sample.py").write_text(code)
    bug_calls, filter_calls, validations = [], [], []

    def create(method):
        def generate(entry, *args, explorer):
            bug_calls.append((method, args))
            return {"buggy_code": f"def work():\n    return {len(bug_calls) + 1}",
                    "bug_summary": f"SUMMARY_{len(bug_calls)}"}
        return generate

    def filtering(entry, original, candidate, source, label, *args, **kwargs):
        filter_calls.append(label)
        first = len(bug_calls) == 1
        return {"detected": first and first_outcome == "detected_by_filter",
                "suite_generation_failed": first and first_outcome == "suite_generation_failed",
                "test_code": TESTS, "note": first_outcome}

    def validate(*args):
        validations.append(args)
        # A truthy string must not pass Java's JSON-boolean acceptance gate.
        valid = "true" if len(bug_calls) == 1 else True
        return {"is_valid_bug": valid}

    monkeypatch.setattr(workflow, "run_filter", filtering)
    agents = {"bug": SimpleNamespace(generate=create("generate"), enhance=create("enhance"), retry=create("retry")),
              "filter_a": SimpleNamespace(), "filter_b": SimpleNamespace(),
              "judge": SimpleNamespace(validate=validate)}
    options = workflow.Options(root, tmp_path / "work", "bug", "judge", "a", "b", attempts=2)
    result, stats = workflow.process_entry({"name": "work", "src_file": "sample.py", "code": code}, 0, agents, options)
    assert result["status"] == "accepted"
    assert [call[0] for call in bug_calls] == ["generate", next_method]
    assert "SUMMARY_1" in bug_calls[1][1][1]
    assert filter_calls == filter_order
    assert stats["attempts"][0]["outcome"] == first_outcome
