import pytest

from AdverBug.repair_guard import repair_violation
from AdverBug.llm_config import dual_model_config


@pytest.mark.parametrize("language, source", [
    ("python", "from old import f\ndef test_add():\n    assert f(3) == 4"),
    ("javascript", "const f = require('old'); test('test_add', () => expect(f(3)).toBe(4))"),
    ("java", "import old.F; class T { @Test void test_add() { assertEquals(4, F.f(3)); } }"),
])
def test_closed_book_repair_checks(language, source):
    assert not repair_violation(language, source, source.replace("old", "correct"))
    for value in ("3", "4", "test_add"):
        assert repair_violation(language, source, source.replace(value, "changed"))
    assert repair_violation(language, source, " ")


def test_provider_routing(monkeypatch):
    monkeypatch.setenv("GPT_API_KEY", "test-gpt")
    monkeypatch.setenv("QWEN_API_KEY", "test-qwen")
    monkeypatch.delenv("QWEN_API_ENDPOINT", raising=False)
    assert dual_model_config("gpt-5-nano", filter_b=True).API_KEY == "test-gpt"
    assert dual_model_config("qwen3.5-flash", filter_b=True).API_KEY == "test-qwen"
    assert dual_model_config("qwen/model", filter_b=True).API_ENDPOINT == "https://openrouter.ai/api/v1"
    monkeypatch.delenv("QWEN_API_KEY")
    with pytest.raises(ValueError, match="QWEN_API_KEY"):
        dual_model_config("qwen3.5-flash", filter_b=True)


@pytest.mark.parametrize("header", [
    "import { jest, describe, test, expect } from '@jest/globals';",
    "const {jest, describe, test, expect} = require('@jest/globals');",
])
def test_js_setup_allows_only_import_changes(header):
    source = """jest.mock('../a', () => ({value: 3}));
    test('value', async () => { const a = await import('../a'); expect(a.value).toBe(3); });"""
    fixed = header + source.replace('../a', '../../a')
    # The guard remains strict when explicitly applied, while production
    # compile-repair flow no longer invokes it for setup repairs.
    assert not repair_violation("javascript", source, fixed, setup=True)
    assert repair_violation("javascript", source, fixed)
    for changed in (fixed.replace("toBe(3)", "toBe(4)"), fixed.replace("test(", "test.skip("),
                    fixed.replace("toBe(3)", "not.toBe(3)"), header, fixed.replace("value: 3", "value: 4")):
        assert repair_violation("javascript", source, changed, setup=True)


def test_js_setup_requires_both_versions_and_no_assertion_failure():
    from AdverBug.repair_guard import js_setup_failure

    missing = {"output": "ReferenceError: jest is not defined"}
    assert js_setup_failure(missing, {"load_error": True})
    assert not js_setup_failure(missing, {"output": "TypeError: f is not a function"})
    assert not js_setup_failure(missing, {"load_error": True, "output": "Expected: 42"})
    assert not js_setup_failure(missing, {"output": "Cannot find module", "passed": True})


@pytest.mark.parametrize("original,mutant,expected", [
    ("TypeError: f is not a function", "TypeError: f is not a function", "runtime"),
    ("TypeError: expect(...).toThrowError is not a function", "TypeError: missing", "runtime"),
    ("ReferenceError: jest is not defined", "Cannot find module './dep'", "load"),
    ("TypeError: bad\nExpected: 3\nReceived: 2", "TypeError: bad", "false_positive"),
    ("TypeError: bad", "AssertionError: failure", "false_positive"),
    ("TypeError: bad", "unknown", "false_positive"),
    ("Cannot find module 'foo'", "TypeError: bad", "false_positive"),
])
def test_js_repair_route(original, mutant, expected):
    from AdverBug.repair_guard import js_repair_kind
    assert js_repair_kind({"output": mutant}, {"output": original}) == expected


def test_js_runtime_guard():
    source = "test('bad', () => { expect(() => parse(3)).toThrowError(TypeError); });"
    fixed = "jest.spyOn(dep, 'fetch'); " + source.replace("toThrowError", "toThrow")
    assert not repair_violation("javascript", source, fixed, runtime=True)
    assert repair_violation("javascript", source, fixed)
    for changed in [
        fixed.replace("parse(3)", "parse(4)"),
        fixed.replace("TypeError", "RangeError"),
        fixed.replace(".toThrow", ".not.toThrow"),
        fixed.replace("test(", "test.skip("),
        fixed.replace("expect(", "if (false) expect("),
        fixed.replace("expect(", "return; expect("),
    ]:
        assert repair_violation("javascript", source, changed, runtime=True)
