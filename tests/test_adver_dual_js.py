import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from AdverBug import adver_dual_js as js


CODE = "x => x + 1"
BUG = "x => x - 1"
ENTRY = {"src_file": "add.js", "test_file": "add.test.js", "code": CODE,
         "start_line": 1, "end_line": 1, "specification": "increment"}
OPTIONS = SimpleNamespace(jest_timeout=30, jest_install_timeout=30, suite_retries=1,
                          repair_rounds=5, attempts=2)
TEST = "test('increment', () => expect(require('./add')(1)).toBe(2))"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    (tmp_path / "add.js").write_text(f"module.exports = {CODE};\n")
    return tmp_path


def evaluate(project, agent):
    source = project / "add.js"
    result = js.evaluate_filter_model(ENTRY, CODE, BUG, project, source, agent, OPTIONS, project, "model_a")
    assert source.read_text() == f"module.exports = {CODE};\n"
    assert not (project / "add.test.js").exists()
    return result


def test_real_jest_differential(project):
    binary = Path(__file__).resolve().parents[1] / "projects/undici/node_modules/.bin/jest"
    if not binary.exists():
        pytest.skip("local Jest unavailable")
    target = project / "node_modules/.bin/jest"
    target.parent.mkdir(parents=True)
    target.symlink_to(binary)
    agent = Mock(model="filter")
    agent.generate_tests.return_value = TEST
    assert evaluate(project, agent)["detected"]
    agent.generate_tests.return_value = TEST.replace("toBe(2)", "toBeLessThan(3)")
    result = evaluate(project, agent)
    assert result["total_cases"] == 1 and "original_run" not in result
    agent.generate_tests.return_value = TEST.replace("test(", "test.skip(")
    agent.repair_false_positive.side_effect = lambda tests, feedback: tests
    result = evaluate(project, agent)
    assert result["suite_generation_failed"] and result["total_cases"] == 0
    assert len(result["suite_history"]) == 2


def test_repair_and_regenerate(project, monkeypatch):
    monkeypatch.setattr(js, "ensure_jest", lambda *args: (True, "jest", ""))
    calls = []

    def run(*args):
        calls.append((project / "add.js").read_text())
        return dict(passed=len(calls) == 3, total_cases=1, output="setup failed")

    monkeypatch.setattr(js, "run_jest", run)
    agent = Mock(model="filter")
    agent.generate_tests.side_effect = ["test('empty', () => {})", TEST]
    agent.repair_false_positive.return_value = TEST + ";"
    result = evaluate(project, agent)
    assert not result["suite_generation_failed"]
    assert result["suite_index"] == 2 and result["repair_attempts"] == 1
    assert [BUG in text for text in calls] == [True, False, True]
    agent.repair_false_positive.assert_called_once_with(TEST, "setup failed")


@pytest.mark.parametrize("failure,method", [("detected_by_filter", "enhance_bug_prompt"),
                                             ("suite_generation_failed", "retry_bug_prompt"),
                                             ("equivalent_mutation", "retry_bug_prompt")])
def test_feedback_and_short_circuit(project, monkeypatch, failure, method):
    seen = []

    def evaluate(*args):
        seen.append(args[-1])
        return dict(generated_tests=TEST, feedback="failure",
                    detected=len(seen) == 1 and failure == "detected_by_filter",
                    suite_generation_failed=len(seen) == 1 and failure == "suite_generation_failed")

    monkeypatch.setattr(js, "evaluate_filter_model", evaluate)
    monkeypatch.setattr(js, "syntax_check", lambda *args: (True, ""))
    bug, judge = Mock(), Mock()
    bug.init_bug_prompt.return_value = {"buggy_code": BUG}
    getattr(bug, method).return_value = {"buggy_code": "x => x"}
    judge.validate.side_effect = ([{"is_valid_bug": False, "reason": "equivalent"}]
                                  if failure == "equivalent_mutation" else []) + [{"is_valid_bug": True}]
    result, traces = js.process_entry(ENTRY, project, OPTIONS, bug, judge, [Mock(), Mock()], project)
    assert traces[0]["outcome"] == failure
    assert seen.count("model_b") == (2 if failure == "equivalent_mutation" else 1)
    assert result["tests"] == [TEST, TEST] and result["filter_attempts"] == 2
    getattr(bug, method).assert_called_once()


def test_restricted_context(project):
    (project / "add.test.js").write_text("hidden")
    explorer = js.JavaScriptSourceExplorer(project)
    assert explorer.execute("production_bash", json.dumps({"command": "find . -name '*.js'"})) == "add.js"
    agent = object.__new__(js.JavaScriptFilterAgent)
    agent.explorer = explorer
    agent.call = Mock(return_value=TEST)
    agent.generate_tests(ENTRY, CODE, BUG)
    prompt = str(agent.call.call_args.args)
    assert CODE not in prompt and BUG in prompt
    agent.repair_false_positive(TEST, "failure")
    assert not agent.call.call_args.kwargs
    assert BUG not in str(agent.call.call_args.args)


def test_cli_restricted_with_fake_responses(project, tmp_path, monkeypatch):
    root = project / "checkout"
    root.mkdir()
    (project / "add.js").rename(root / "add.js")
    dataset = tmp_path / "input.json"
    dataset.write_text(json.dumps([{}, ENTRY]))
    results = tmp_path / "results.json"
    stats = tmp_path / "stats.json"
    monkeypatch.setenv("GPT_API_KEY", "fake")
    monkeypatch.delenv("QWEN_API_KEY", raising=False)
    monkeypatch.setattr(js, "ensure_jest", lambda *args: (True, "jest", ""))
    monkeypatch.setattr(js, "run_jest", lambda *args: dict(passed=True, total_cases=1))
    responses = iter([json.dumps({"buggy_code": BUG, "bug_summary": "decrement"}),
                      TEST, TEST, '{"is_valid_bug": true}'])
    models = []

    def request(self, messages, **kwargs):
        models.append((self.model, self.temperature, self.max_tokens))
        if isinstance(self, js.JavaScriptFilterAgent):
            assert kwargs["tools"]
            assert BUG in self.explorer.execute("production_bash", '{"command":"head add.js"}')
        return SimpleNamespace(content=next(responses))

    monkeypatch.setattr(js._JSLLMAgent, "_request", request)
    js.main(["--data-path", str(dataset), "--project-root", str(root), "--test-agent", "restricted",
             "--results-path", str(results), "--stats-path", str(stats)])
    assert models == [
        ("gpt-5.6-luna", 0.5, 16384),
        ("gpt-5-nano", 0.2, 16384),
        ("gpt-5.6-luna", 0.2, 16384),
        ("gpt-5.6-luna", 0.2, 4096),
    ]
    assert [item["status"] for item in json.loads(stats.read_text())] == ["skipped", "accepted"]
    assert [item["tests"] for item in json.loads(results.read_text())] == [[TEST, TEST]]
    assert CODE in (root / "add.js").read_text()


@pytest.mark.parametrize("mode", ["load", "exception", "changed"])
def test_repair_failure_uses_second_suite(project, monkeypatch, mode):
    monkeypatch.setattr(js, "ensure_jest", lambda *args: (True, "jest", ""))
    runs = iter([False, False, True])
    monkeypatch.setattr(js, "run_jest", lambda *args: dict(
        passed=next(runs), total_cases=0 if mode == "load" else 1,
        output="missing dependency", load_error=mode == "load"))
    agent = Mock(model="filter")
    agent.generate_tests.return_value = TEST

    def fix(tests, feedback):
        assert BUG in (project / "add.js").read_text()
        return tests

    agent.fix_compile.side_effect = fix
    if mode == "exception":
        agent.repair_false_positive.side_effect = RuntimeError("service error")
    else:
        agent.repair_false_positive.return_value = TEST.replace("toBe(2)", "toBe(0)")
    result = evaluate(project, agent)
    assert result["suite_index"] == 2 and not result["suite_generation_failed"]
    if mode == "load":
        agent.repair_false_positive.assert_not_called()
        agent.fix_compile.assert_called_once()
    else:
        assert result["repair_history"][0]["rejection_reason"]


@pytest.mark.parametrize("message,expected", [
    ("Cannot find module './target'", True),
    ("SyntaxError: Unexpected token", True),
    ("Expected 1, received 0", False),
])
def test_jest_load_error_classification(tmp_path, message, expected):
    report = tmp_path / "jest.json"
    report.write_text(json.dumps({"testResults": [{"message": message, "assertionResults": []}]}))
    assert js.parse_jest_report(report)["load_error"] is expected


def test_setup_repair_uses_compile_policy(project, monkeypatch):
    monkeypatch.setattr(js, "ensure_jest", lambda *_: (True, "jest", ""))
    runs = iter([False, False, True])
    monkeypatch.setattr(js, "run_jest", lambda *_: dict(
        passed=next(runs), total_cases=0, output="Cannot find module './x'", load_error=True))
    agent = Mock(model="filter")
    agent.generate_tests.return_value = TEST
    agent.fix_compile.return_value = TEST.replace("toBe(2)", "toBe(3)")
    result = evaluate(project, agent)
    assert result["suite_index"] == 1 and not result["suite_generation_failed"]
    agent.repair_false_positive.assert_not_called()


def test_module_repairs_only_rewrite_imports(project):
    entry = {**ENTRY, "test_file": "test/nested/add.test.js"}
    source = """// require('../add')
    const msg = "require('../add')";
    const add = require('../add');
    test('same', () => expect(add(1)).toBe(2));"""
    fixed, suffix = js.prepare_suite(project, entry, source)
    assert fixed == source.replace("const add = require('../add')", 'const add = require("../../add.js")')
    assert suffix == ".js"
    assert js.prepare_suite(project, entry, fixed) == (fixed, suffix)
    (project / "test").mkdir()
    (project / "test/add.js").write_text("module.exports = 1;")
    assert js.prepare_suite(project, entry, source)[0] == source


def test_jest_probe_falls_back_when_binary_cannot_load(project):
    for prefix, content in [("", "exit 1"), (".adverbug_jest_runtime", "echo 30.0.1")]:
        binary = project / prefix / "node_modules/.bin/jest"
        binary.parent.mkdir(parents=True)
        binary.write_text("#!/bin/sh\n" + content + "\n")
        binary.chmod(0o755)
    assert js.working_jest(project) == (str(binary), "")


@pytest.mark.parametrize("esm_project", [True, False])
def test_real_cross_module_jest(project, esm_project):
    binary = Path("projects/undici/node_modules/.bin/jest").absolute()
    if not binary.exists():
        pytest.skip("local Jest unavailable")
    link = project / "node_modules/.bin/jest"
    link.parent.mkdir(parents=True)
    link.symlink_to(binary)
    (project / "package.json").write_text(json.dumps({"type": "module" if esm_project else "commonjs"}))
    source = project / ("add.cjs" if esm_project else "add.mjs")
    source.write_text(("module.exports = " if esm_project else "export default ") + CODE + ";")
    entry = {**ENTRY, "src_file": source.name, "test_file": "test/sub/add.test.js"}
    agent = Mock(model="filter")
    agent.generate_tests.return_value = (
        "const add = require('../add.cjs');" if esm_project else
        "import add from '../add.mjs'; jest.fn();"
    ) + "test('increment', () => expect(add(1)).toBe(2));"
    result = js.evaluate_filter_model(entry, CODE, BUG, project, source, agent, OPTIONS, project, "a")
    assert result["detected"], result
    assert result["test_file"].endswith(".cjs" if esm_project else ".mjs")
    assert not list((project / "test/sub").iterdir())
    agent.fix_compile.assert_not_called()


def test_mixed_jest_report_routes_strictly_despite_truncated_output(tmp_path):
    report = tmp_path / "jest.json"
    failures = [{"status": "failed", "failureMessages": [message]}
                for message in ("Expected: 2\nReceived: 1", "TypeError: broken mock")]
    report.write_text(json.dumps({"testResults": [{"assertionResults": failures}]}))
    run = dict(js.parse_jest_report(report), output="TypeError: broken mock")
    assert js.js_repair_kind(run, run) == "false_positive"


def test_runtime_repair_routes_without_exposing_original(project, monkeypatch):
    monkeypatch.setattr(js, "ensure_jest", lambda *_: (True, "jest", ""))
    runs = iter([False, False, True])
    monkeypatch.setattr(js, "run_jest", lambda *args: dict(
        passed=next(runs), total_cases=1, output="TypeError: bad mock"))
    agent = Mock(model="filter")
    agent.generate_tests.return_value = TEST
    agent.repair_runtime.return_value = "jest.spyOn(dep, 'fetch'); " + TEST
    result = evaluate(project, agent)
    assert result["repair_history"][0]["kind"] == "runtime"
    agent.repair_runtime.assert_called_once_with(TEST, "TypeError: bad mock")
    agent.fix_compile.assert_not_called()
    agent.repair_false_positive.assert_not_called()
