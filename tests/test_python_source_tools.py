"""Offline checks for the Python read-only exploration boundary and tool loop."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from AdverBug.py_filter_agent import PythonBugAgent, PythonFilterAgent, PythonSemanticJudge, _LLMAgent
from AdverBug.py_source_tools import MAX_OUTPUT, PythonSourceExplorer


def query(explorer, command):
    return explorer.execute("production_bash", json.dumps({"command": command}))


@pytest.fixture
def explorer(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "sample.py").write_text("def work():\n    return 'ORIGINAL_SECRET'\n")
    for name in ("tests", ".git", "docs", ".adverbug_generated"):
        (root / name).mkdir()
        (root / name / "secret.py").write_text("PRIVATE_TEST_SECRET = 1")
    for name in ("test_sample.py", "sample_test.py", "conftest.py", "test.py", ".env"):
        (root / name).write_text("PRIVATE_TEST_SECRET = 1")
    (tmp_path / "outside.py").write_text("OUTSIDE_SECRET = 1")
    (root / "alias.py").symlink_to(root / "tests" / "secret.py")
    (root / "external.py").symlink_to(tmp_path / "outside.py")
    (root / "aliases").symlink_to(root / "tests", target_is_directory=True)
    return PythonSourceExplorer(root, overrides={"sample.py": "def work():\n    return 'CANDIDATE'\n"})


def test_production_reads_and_search_use_candidate_override(explorer):
    assert query(explorer, "find . -name '*.py'") == "sample.py"
    assert query(explorer, "grep -Rn 'ORIGINAL_SECRET' .") == ""
    assert query(explorer, "grep -Rn 'PRIVATE_TEST_SECRET' .") == ""
    assert "sample.py:2:" in query(explorer, "grep -Rn 'CANDIDATE' .")
    assert "CANDIDATE" in query(explorer, "sed -n '1,2p' sample.py")
    assert query(explorer, "head -n 1 sample.py && tail -n 1 sample.py") == "def work():\n    return 'CANDIDATE'"
    assert "ORIGINAL_SECRET" in (explorer.root / "sample.py").read_text()


@pytest.mark.parametrize("command", [
    "cat sample.py", "python -c pass", "touch changed.py", "rm sample.py",
    "head ../outside.py", "head /etc/passwd", "head tests/secret.py",
    "head test_sample.py", "head sample_test.py", "head .env", "head alias.py",
    "head external.py", "head aliases/secret.py", "head test.py",
    "head sample.py > changed.py", "head sample.py | cat", "head $(pwd)/sample.py",
    "head sample.py; touch changed.py", "sed -n '1,601p' sample.py",
    "head -n 601 sample.py", "find . -delete",
])
def test_forbidden_commands_cannot_escape_or_write(explorer, command):
    before = (explorer.root / "sample.py").read_bytes()
    output = query(explorer, command)
    assert output.startswith("Tool error:")
    assert "PRIVATE_TEST_SECRET" not in output and "OUTSIDE_SECRET" not in output
    assert (explorer.root / "sample.py").read_bytes() == before
    assert not (explorer.root / "changed.py").exists()


def test_output_and_search_are_bounded(explorer):
    (explorer.root / "long.py").write_text("X" * (MAX_OUTPUT + 100))
    assert len(query(explorer, "head long.py")) == MAX_OUTPUT
    (explorer.root / "long.py").write_text("MATCH\n" * 100)
    assert len(query(explorer, "grep MATCH long.py").splitlines()) == 50


def tool_call(number=0):
    return SimpleNamespace(id=f"call-{number}", function=SimpleNamespace(
        name="production_bash", arguments=json.dumps({"command": "head sample.py"})))


def message(content=None, calls=None):
    return SimpleNamespace(content=content, tool_calls=calls)


def fake_agent(responses):
    agent = object.__new__(_LLMAgent)
    requests = []
    responses = iter(responses)

    def request(messages, **kwargs):
        requests.append((copy.deepcopy(messages), kwargs))
        return next(responses)

    agent._request = request
    return agent, requests


def test_tool_results_return_to_model_and_budget_forces_final(explorer):
    agent, requests = fake_agent([
        message(calls=[tool_call(0), tool_call(1), tool_call(2)]), message("final code")])
    answer = agent.call([{"role": "system", "content": "system"},
                         {"role": "user", "content": "task"}], explorer=explorer, max_tool_calls=2)
    assert answer == "final code"
    assert len(explorer.trace) == 2
    assert requests[1][1] == {}
    observations = [m for m in requests[1][0] if m["role"] == "tool"]
    assert len(observations) == 3
    assert "CANDIDATE" in observations[0]["content"]
    assert "budget exhausted" in observations[2]["content"]
    assert "ORIGINAL_SECRET" not in str(requests)


def test_model_cannot_loop_after_budget(explorer):
    agent, requests = fake_agent([message(calls=[tool_call()])] * 5)
    with pytest.raises(RuntimeError, match="budget"):
        agent.call([{"role": "system", "content": "system"}], explorer=explorer, max_tool_calls=2)
    assert len(requests) == 3
    assert len(explorer.trace) == 2


def test_calls_without_explorer_offer_no_tools():
    agent, requests = fake_agent([message("closed book")])
    assert agent.call([{"role": "user", "content": "task"}]) == "closed book"
    assert requests[0][1] == {}


def test_native_xml_tool_call_uses_same_read_only_boundary(explorer):
    agent, requests = fake_agent([
        message("<tool_call><function=production_bash><parameter=command>head sample.py</parameter></function></tool_call>"),
        message("final code")])
    assert agent.call([{"role": "system", "content": "system"}], explorer=explorer) == "final code"
    assert len(explorer.trace) == 1
    assert "CANDIDATE" in str(requests[1][0])


def test_explicit_unsupported_tools_falls_back_without_tools(explorer):
    agent = object.__new__(_LLMAgent)
    calls = []

    def request(messages, **kwargs):
        calls.append(kwargs)
        if "tools" in kwargs:
            raise ValueError("unsupported tools parameter")
        return message("final code")

    agent._request = request
    assert agent.call([{"role": "system", "content": "system"}], explorer=explorer) == "final code"
    assert "tools" in calls[0] and calls[1] == {}
    assert explorer.trace[0]["event"] == "tools_unsupported"


def test_false_positive_repair_has_only_tests_and_original_error():
    from AdverBug.py_filter_agent import PythonFilterAgent
    agent = object.__new__(PythonFilterAgent)
    calls = []

    def call(messages, **kwargs):
        calls.append((messages, kwargs))
        return "TEST_SOURCE"

    agent.call = call
    assert agent.repair_false_positive("TEST_SOURCE", "ORIGINAL_ERROR") == "TEST_SOURCE"
    prompt = str(calls[0][0])
    assert "TEST_SOURCE" in prompt and "ORIGINAL_ERROR" in prompt
    assert calls[0][1] == {}


def test_stage_budgets_and_closed_book_judge(explorer):
    entry = {"name": "work", "code": "def work():\n    return 1", "specification": "Returns one."}
    calls = []

    def call(messages, **kwargs):
        calls.append(kwargs)
        return '{"buggy_code":"def work(): return 2", "is_valid_bug":true}'

    bug = object.__new__(PythonBugAgent)
    bug.call = call
    bug.generate(entry, explorer=explorer)
    bug.enhance(entry, "previous", "feedback", explorer=explorer)
    assert all(c["max_tool_calls"] == 2 and c["explorer"] is explorer for c in calls)
    calls.clear()
    filtering = object.__new__(PythonFilterAgent)
    filtering.call = call
    filtering.generate_tests(entry, entry["code"], "candidate", explorer=explorer)
    filtering.repair_tests(entry, entry["code"], "candidate", "tests", "feedback", explorer=explorer)
    assert all(c["explorer"] is explorer and c.get("max_tool_calls", 10) == 10 for c in calls)
    calls.clear()
    judge = object.__new__(PythonSemanticJudge)
    judge.call = call
    judge.validate(entry, entry["code"], "candidate", "tests")
    assert calls == [{}]
