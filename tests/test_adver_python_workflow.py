from pathlib import Path
from types import SimpleNamespace

import pytest

from AdverBug.adver_dual_py import clean_execution, patch_function, run_filter
from AdverBug.py_runner import PytestRun, parse_pytest_report
from AdverBug.py_filter_agent import function_context


def report(outcome="passed", message=""):
    test = {"nodeid": ".adverbug_generated/model_a/test_work_0.py::test_value", "outcome": outcome}
    if outcome == "failed":
        test["call"] = {"crash": {"message": message}}
    return {"tests": [test]}


def test_patch_dedented_setter_preserves_class_and_other_accessors(tmp_path):
    source = tmp_path / "sample.py"
    source.write_text("class Example:\n    @property\n    def value(self):\n        return self._value\n\n    @value.setter\n    def value(self, new):\n        self._value = new\n\n    def other(self):\n        return 7\n")
    entry = {"code": "@value.setter\ndef value(self, new):\n    self._value = new", "start_line": 8, "end_line": 9}
    patch_function(source, entry, "@value.setter\ndef value(self, new):\n    self._value = new + 1")
    namespace = {}
    exec(source.read_text(), namespace)
    instance = namespace["Example"]()
    instance.value = 4
    assert instance.value == 5
    assert instance.other() == 7


def test_patch_rejects_source_drift_without_writing(tmp_path):
    source = tmp_path / "sample.py"
    original = "def work():\n    return 2\n"
    source.write_text(original)
    with pytest.raises(ValueError):
        patch_function(source, {"code": "def work():\n    return 1", "start_line": 1, "end_line": 2}, "def work():\n    return 3")
    assert source.read_text() == original


def test_patch_matches_docstring_indentation_but_rejects_changed_text(tmp_path):
    source = tmp_path / "sample.py"
    source.write_text('class Example:\n    def work(self):\n        """Summary.\n\n        Description.\n        """\n        return 1\n')
    entry = {"code": 'def work(self):\n    """Summary.\n\n    Description.\n    """\n    return 1'}
    with pytest.raises(ValueError):
        patch_function(source, {"code": entry["code"].replace("Description.", "Changed.")},
                       "def work(self):\n    return 2")
    patch_function(source, entry, "def work(self):\n    return 2")
    assert "return 2" in source.read_text()


def test_container_and_runner_match_extraction_whitespace_identically(tmp_path):
    import ast
    import copy
    import AdverBug.adver_dual_py as module
    # Load just the pure comparator, without executing container setup operations.
    script = Path(module.__file__).parents[1] / "scripts/prepare_python_adver_project.py"
    parsed = ast.parse(script.read_text())
    comparator = next(node for node in parsed.body if isinstance(node, ast.FunctionDef) and node.name == "matching_dump")
    namespace = {"ast": ast, "copy": copy}
    exec(compile(ast.Module(body=[comparator], type_ignores=[]), str(script), "exec"), namespace)
    expected = 'def work():\n    """Summary.\n    Description    with spaces.\n    """\n    return 1\n'
    extracted = expected.replace("Description    with", "Description        with")
    compare = namespace["matching_dump"]
    assert compare(ast.parse(expected).body[0]) == compare(ast.parse(extracted).body[0])
    assert compare(ast.parse(expected).body[0]) != compare(ast.parse(expected.replace("return 1", "return 2")).body[0])
    source = tmp_path / "sample.py"
    source.write_text(expected)
    patch_function(source, {"code": extracted}, "def work():\n    return 2")
    assert "return 2" in source.read_text()


def test_skipped_only_suite_is_not_clean():
    assert not parse_pytest_report(report("skipped")).clean


def test_runtime_failure_is_not_classified_as_assertion():
    summary = parse_pytest_report(report("failed", "ValueError: bad value"))
    assert not summary.assertion_failures
    assert len(summary.runtime_errors) == 1


@pytest.mark.parametrize("message", ["assert 2 == 1", "AssertionError: wrong result"])
def test_assertion_failure_is_classified(message):
    assert parse_pytest_report(report("failed", message)).assertion_failures


def test_nonzero_exit_rejects_a_stale_clean_report():
    run = PytestRun(2, "", "interrupted", "report.json", report())
    assert not clean_execution(run, parse_pytest_report(run.report))


def test_filter_context_does_not_include_correct_implementation():
    context = function_context({"name": "work", "specification": "Returns one."},
                               "def work():\n    ORIGINAL_SECRET = 1\n    return ORIGINAL_SECRET",
                               "def work():\n    return 2", include_original=False)
    assert "ORIGINAL_SECRET" not in context
    assert "Returns one." in context
    assert "return 2" in context


def test_pytest_runs_mutation_from_cloned_src_layout(tmp_path):
    from AdverBug.py_runner import run_pytest
    source = tmp_path / "src" / "unique_adver_test_module.py"
    source.parent.mkdir()
    source.write_text("def work():\n    return 1\n")
    test = tmp_path / "test_generated.py"
    test.write_text("from unique_adver_test_module import work\ndef test_value():\n    assert work() == 1\n")
    original = run_pytest(tmp_path, test, tmp_path / "original.json", timeout_seconds=10)
    assert clean_execution(original, parse_pytest_report(original.report, test.name))
    patch_function(source, {"code": "def work():\n    return 1"}, "def work():\n    return 2")
    buggy = run_pytest(tmp_path, test, tmp_path / "buggy.json", timeout_seconds=10)
    assert parse_pytest_report(buggy.report, test.name).assertion_failures


@pytest.mark.parametrize("fail_filter", [False, True])
def test_process_entry_wires_isolated_tools_and_retains_traces(tmp_path, monkeypatch, fail_filter):
    import json
    import AdverBug.adver_dual_py as module
    project = tmp_path / "original"
    project.mkdir()
    original = "def work():\n    return 'ORIGINAL_SECRET'\n"
    candidate = "def work():\n    return 'CANDIDATE'\n"
    (project / "sample.py").write_text(original)
    command = json.dumps({"command": "head sample.py"})
    filter_explorers = []

    def generate(entry, *, explorer):
        assert "ORIGINAL_SECRET" in explorer.execute("production_bash", command)
        return {"buggy_code": candidate}

    def tests(*args, explorer):
        filter_explorers.append(explorer)
        assert "CANDIDATE" in explorer.execute("production_bash", command)
        if fail_filter:
            raise RuntimeError("fake model failure after reading")
        return "from sample import work\ndef test_value():\n    assert work()"

    def successful_run(root, test_file, *args, **kwargs):
        result = {"tests": [{"nodeid": str(test_file.relative_to(root)) + "::test_value", "outcome": "passed"}]}
        return PytestRun(0, "", "", "report.json", result)

    monkeypatch.setattr(module, "run_pytest", successful_run)
    agents = {"bug": SimpleNamespace(generate=generate),
              "filter_a": SimpleNamespace(model="fake-a", generate_tests=tests),
              "filter_b": SimpleNamespace(model="fake-b", generate_tests=tests),
              "judge": SimpleNamespace(validate=lambda *args: {"is_valid_bug": True})}
    options = module.Options(project, tmp_path / "work", "bug", "judge", "a", "b", attempts=1)
    accepted, stats = module.process_entry({"name": "work", "src_file": "sample.py", "code": original}, 0, agents, options)
    assert bool(stats["attempts"][0]["bug_tool_trace"])
    if fail_filter:
        assert accepted["status"] == "rejected"
        assert stats["attempts"][0]["outcome"] == "suite_generation_failed"
        assert stats["attempts"][0]["filters"]["model_a"]["tool_trace"]
        assert len(filter_explorers) == 2
    else:
        assert accepted["status"] == "accepted", stats
        assert filter_explorers[0] is not filter_explorers[1]
        assert accepted["filter_results"]["model_a"]["tool_trace"]
        assert accepted["filter_results"]["model_b"]["tool_trace"]
    assert not list(options.work_dir.iterdir())
    assert (project / "sample.py").read_text() == original


def test_python_cli_per_entry_time_and_usage(tmp_path, monkeypatch):
    import json
    import sys
    from AdverBug import adver_dual_py as runner
    from AdverBug import py_filter_agent

    monkeypatch.setenv("GPT_API_KEY", "fake-gpt")
    monkeypatch.setenv("QWEN_API_KEY", "fake-qwen")
    dataset = tmp_path / "entries.json"
    stats = tmp_path / "stats.json"
    dataset.write_text(json.dumps([{"specification": "example"}] * 3))
    monkeypatch.setattr(sys, "argv", ["runner", "--data-path", str(dataset), "--stats-path", str(stats),
                                    "--results-path", str(tmp_path / "results.json"),
                                    "--filter-model-b", "other", "--bug-model", "shared",
                                    "--judge-model", "shared", "--filter-model-a", "shared"])
    ticks = iter([1, 2.23456, 3, 5, 6, 6])
    monkeypatch.setattr(runner, "time", SimpleNamespace(perf_counter=lambda: next(ticks)))
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=3, total_tokens=13,
                            prompt_tokens_details=SimpleNamespace(cached_tokens=2))
    response = SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))])
    api = SimpleNamespace(create=lambda **kwargs: response)
    monkeypatch.setattr(py_filter_agent, "OpenAI", lambda **kwargs: SimpleNamespace(
        chat=SimpleNamespace(completions=api)))

    def process(entry, index, agents, options):
        if index == 0:
            for agent in agents.values():
                agent.call([])
            agents["filter_a"].call([])
        elif index == 1:
            agents["bug"].call([])
        status = ("accepted", "rejected", "invalid_input")[index]
        return {"status": status}, {"status": status}

    monkeypatch.setattr(runner, "process_entry", process)
    runner.main()
    rows = json.loads(stats.read_text())
    assert [row["elapsed_seconds"] for row in rows] == [1.235, 2, 0]
    first, second, third = [row["llm_usage"]["models"] for row in rows]
    assert first["shared"]["requests"] == 4
    assert first["shared"]["input_tokens"] == 40
    assert first["shared"]["cached_input_tokens"] == 8
    assert first["shared"]["output_tokens"] == 12
    assert first["shared"]["total_tokens"] == 52
    assert first["other"]["total_tokens"] == 13
    assert second["shared"]["total_tokens"] == 13 and "other" not in second
    assert third == {}


def test_python_default_model_settings(tmp_path, monkeypatch):
    import sys
    from AdverBug import adver_dual_py as runner
    from AdverBug import py_filter_agent

    dataset = tmp_path / "input.json"
    dataset.write_text('[{"specification":"example"}]')
    monkeypatch.setenv("GPT_API_KEY", "fake")
    monkeypatch.delenv("QWEN_API_KEY", raising=False)
    monkeypatch.setattr(py_filter_agent, "OpenAI", lambda **kwargs: None)
    monkeypatch.setattr(sys, "argv", ["runner", "--data-path", str(dataset),
                                     "--results-path", str(tmp_path / "results.json"),
                                     "--stats-path", str(tmp_path / "stats.json")])

    def process(entry, index, agents, options):
        assert {role: (agent.model, agent.temperature, agent.max_tokens)
                for role, agent in agents.items()} == {
            "bug": ("gpt-5.6-luna", 0.5, 16384),
            "filter_a": ("gpt-5-nano", 0.2, 16384),
            "filter_b": ("gpt-5.6-luna", 0.2, 16384),
            "judge": ("gpt-5.6-luna", 0.2, 4096),
        }
        return {"status": "accepted"}, {"status": "accepted"}

    monkeypatch.setattr(runner, "process_entry", process)
    runner.main()
