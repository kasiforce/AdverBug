"""Python mutation and pytest-suite agents using the repository LLM contract."""
from __future__ import annotations

import ast
import json
import logging
import re
import time
from pathlib import Path

try:
    from openai import OpenAI
except ImportError:  # pragma: no cover
    OpenAI = None

try:
    from .llm_config import LLMConfig
    from .py_source_tools import INSTRUCTIONS, TOOLS
except ImportError:
    from llm_config import LLMConfig
    from py_source_tools import INSTRUCTIONS, TOOLS


SYSTEM_PROMPT = "You are a careful Python test engineer working with pytest. Return only the requested format."
logger = logging.getLogger(__name__)


def tools_parameter_unsupported(error):
    text = str(error).casefold()
    return (("tool" in text or "function call" in text) and any(word in text for word in (
        "unsupported", "not support", "unknown parameter", "unrecognized",
        "invalid parameter", "extra inputs", "not permitted")))


RAW_TOOL_CALL = re.compile(
    r"^\s*(?:<tool_call>\s*)?<function=production_bash>\s*"
    r"<parameter=command>\s*(.*?)\s*</parameter>\s*</function>\s*(?:</tool_call>)?\s*$",
    re.DOTALL)


def extract_code(text: str) -> str:
    text = (text or "").strip()
    match = re.search(r"```(?:python|py)?\s*\n?(.*?)```", text, re.IGNORECASE | re.DOTALL)
    return (match.group(1) if match else text).strip()


def parse_json_object(text: str):
    text = (text or "").strip()
    candidates = [text]
    fenced = re.search(r"```(?:json)?\s*\n?(.*?)```", text, re.IGNORECASE | re.DOTALL)
    if fenced:
        candidates.insert(0, fenced.group(1).strip())
    decoder = json.JSONDecoder()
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
    return None


def syntax_check(code: str):
    try:
        compile(code, "<generated-python-test>", "exec")
        return True, ""
    except SyntaxError as exc:
        return False, f"SyntaxError: {exc}"


def function_context(entry: dict, original_code: str, buggy_code: str = "", *, include_original=True) -> str:
    specification = entry.get("specification")
    if not specification and original_code and include_original:
        parsed = ast.parse(original_code)
        if parsed.body and isinstance(parsed.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
            specification = ast.get_docstring(parsed.body[0], clean=False)
    if isinstance(specification, list):
        specification = "\n\n".join(map(str, specification))
    original_section = f"Original function:\n```python\n{original_code}\n```\n" if include_original else ""
    return f"""Function name: {entry.get('name', '')}
Source file: {entry.get('src_file', '')}
Test file: {entry.get('test_file', '')}
Class: {entry.get('class_name') or 'standalone function'}
Async: {entry.get('is_async', False)}
Imports: {entry.get('imports', [])}

{original_section}

Mutated function (the candidate bug):
```python
{buggy_code}
```

Behavioral context:
{specification or 'Behavioral specification is unavailable.'}
"""


class _LLMAgent:
    usage_tracker = None
    instructions = INSTRUCTIONS
    tools = TOOLS

    def __init__(self, config: LLMConfig, *, temperature=0.0, max_tokens=16384, retries=2):
        if OpenAI is None:
            raise RuntimeError("openai package is required")
        self.config = config
        self.client = OpenAI(api_key=config.API_KEY, base_url=config.API_ENDPOINT,
                             timeout=config.REQUEST_TIMEOUT, max_retries=0)
        self.model = config.MODEL_NAME
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.retries = retries

    def _request(self, messages, **kwargs):
        last = None
        for attempt in range(self.retries + 1):
            try:
                response = self.client.chat.completions.create(
                    model=self.model, messages=messages,
                    temperature=self.temperature, max_tokens=self.max_tokens,
                    **kwargs,
                )
                if self.usage_tracker is not None:
                    self.usage_tracker.record(self.model, response)
                return response.choices[0].message
            except Exception as exc:
                last = exc
                if "tools" in kwargs and tools_parameter_unsupported(exc):
                    raise
                if attempt < self.retries:
                    time.sleep(2 ** attempt)
        raise last

    def call(self, messages, *, explorer=None, max_tool_calls=10):
        if explorer is None:
            return (self._request(messages).content or "").strip()
        messages = [dict(message) for message in messages]
        messages.insert(1, {"role": "system", "content": self.instructions +
                           f"\nThis request permits at most {max_tool_calls} read-only tool calls."})
        remaining = max_tool_calls
        tools_supported = True
        # One final response after the tool budget is exhausted; never an unbounded loop.
        for _ in range(max_tool_calls + 2):
            kwargs = {"tools": self.tools, "tool_choice": "auto"} if tools_supported and remaining else {}
            try:
                response = self._request(messages, **kwargs)
            except Exception as exc:
                if "tools" in kwargs and tools_parameter_unsupported(exc):
                    logger.warning("Tool-enabled request unsupported; retrying without tools: %s", exc)
                    explorer.trace.append({"event": "tools_unsupported", "error": str(exc)})
                    tools_supported = False
                    continue
                raise
            calls = [{"id": call.id, "type": "function", "function": {
                "name": call.function.name, "arguments": call.function.arguments,
            }} for call in (getattr(response, "tool_calls", None) or [])]
            raw = RAW_TOOL_CALL.fullmatch(response.content or "") if not calls else None
            if raw:
                calls = [{"id": f"raw-production-bash-{max_tool_calls - remaining + 1}",
                          "type": "function", "function": {"name": "production_bash",
                          "arguments": json.dumps({"command": raw[1].strip()})}}]
            if not calls:
                return (response.content or "").strip()
            if not remaining:
                raise RuntimeError("Model continued requesting tools after the exploration budget")
            messages.append({"role": "assistant", "content": response.content,
                             "tool_calls": calls})
            for call in calls:
                if remaining:
                    observation = explorer.execute(call["function"]["name"], call["function"]["arguments"])
                    remaining -= 1
                else:
                    observation = "Exploration budget exhausted. Return the requested final answer."
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": observation})
            if not remaining:
                messages.append({"role": "user", "content": "Exploration budget exhausted. Return the requested final format now."})
        raise RuntimeError("Exploration did not produce a final answer")


class PythonBugAgent(_LLMAgent):
    def __init__(self, config, **kwargs):
        super().__init__(config, temperature=0.5, **kwargs)

    def generate(self, entry, *, explorer=None):
        code = entry["code"]
        prompt = f"""Create one plausible, non-equivalent semantic bug in this Python function. Keep valid Python syntax, indentation, decorators, names, comments, and strings unless a change is required. Do not add markers or explanations. Return JSON only with string fields bug_summary and buggy_code, where buggy_code is a complete replacement function.\n\n{function_context(entry, code)}"""
        value = parse_json_object(self.call([{"role": "system", "content": "You create subtle realistic Python defects."}, {"role": "user", "content": prompt}], explorer=explorer, max_tool_calls=2)) or {}
        return {"bug_summary": value.get("bug_summary", ""), "buggy_code": value.get("buggy_code", "")}

    def enhance(self, entry, previous, feedback, *, explorer=None):
        prompt = f"""Create a different plausible Python semantic bug that escapes the reported tests. Return JSON only with bug_summary and buggy_code. Preserve valid syntax and the function interface.\n\n{function_context(entry, entry['code'], previous)}\nFilter feedback:\n{feedback}"""
        value = parse_json_object(self.call([{"role": "system", "content": "You create subtle realistic Python defects."}, {"role": "user", "content": prompt}], explorer=explorer, max_tool_calls=2)) or {}
        return {"bug_summary": value.get("bug_summary", ""), "buggy_code": value.get("buggy_code", "")}

    def retry(self, entry, previous, feedback, *, explorer=None):
        prompt = f"""Create a fresh, different Python semantic bug. The previous candidate was rejected;
this does not mean a test detected it. Do not invent test coverage. Do not repeat its
causal mechanism, trigger, affected data flow or defect location. Return JSON only
with bug_summary and buggy_code. Preserve the function interface and valid syntax.
{function_context(entry, entry['code'], previous)}
Rejection feedback and earlier summaries:
{feedback}"""
        value = parse_json_object(self.call([{"role": "system", "content": "You create subtle realistic Python defects."},
                                            {"role": "user", "content": prompt}],
                                           explorer=explorer, max_tool_calls=2)) or {}
        return {"bug_summary": value.get("bug_summary", ""), "buggy_code": value.get("buggy_code", "")}

    def fix_compile(self, code, error, *, explorer=None):
        prompt = f"""Repair only the Python compilation error below. Preserve the intended semantic
mutation, interface, comments, strings and identifiers. Make the smallest syntax-only
correction; do not revert the bug or introduce another behavioral edit.
Return only the complete replacement function.
Code:\n```python\n{code}\n```\nCompilation error:\n{error}"""
        return extract_code(self.call([{"role": "system", "content": "You repair Python compilation errors."},
                                       {"role": "user", "content": prompt}], explorer=explorer, max_tool_calls=2))


class PythonFilterAgent(_LLMAgent):
    def generate_tests(self, entry, original_code, buggy_code, *, explorer=None):
        prompt = f"""Generate a pytest suite for the supplied candidate implementation and behavioral specification. Return only Python code. Every test must be named test_*. Assert the behavior required by the specification; include normal, boundary, invalid-input, and relevant dependency/state cases supported by that specification. Do not derive expected results from a suspected defect in the candidate. Import and call the actual target; do not copy or reimplement it in tests.\n\n{function_context(entry, original_code, buggy_code, include_original=False)}"""
        return extract_code(self.call([{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}], explorer=explorer))

    def repair_tests(self, entry, original_code, buggy_code, tests, feedback, *, explorer=None):
        prompt = f"""Repair only compilation, collection, imports, setup or API-usage mistakes in this
pytest suite. Preserve behavioral intent, target invocation, expected outcomes and test
count. Do not delete cases, weaken assertions, change expected values to match the
candidate, skip tests, catch-and-ignore failures or introduce tautologies.
Return only complete Python test code. Import the actual target.
{function_context(entry, original_code, buggy_code, include_original=False)}
Current tests:\n```python\n{tests}\n```\nPytest feedback:\n{feedback}"""
        return extract_code(self.call([{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}], explorer=explorer))

    def repair_false_positive(self, tests, feedback):
        # Deliberately accept no entry/specification/source/explorer arguments.
        prompt = f"""This pytest suite fails against the correct original implementation.
Repair it using only the test source and original-run failure output below. You have
no repository, shell, source-code, specification or external-tool access.
Do not modify assertions, expected values, exception expectations, behavioral test
inputs, test methods or test count. On an assertion mismatch, return the original
suite unchanged. Only repair imports, setup, construction or non-assertion API usage.
Do not skip tests, weaken tests into tautologies or catch and ignore failures.
Return only the complete Python test code.
Tests:\n```python\n{tests}\n```\nOriginal-run failure output:\n{feedback}"""
        return extract_code(self.call([{"role": "system", "content": SYSTEM_PROMPT},
                                       {"role": "user", "content": prompt}]))


class PythonSemanticJudge(_LLMAgent):
    def __init__(self, config, **kwargs):
        super().__init__(config, temperature=0.2, max_tokens=4096, **kwargs)

    def validate(self, entry, original_code, buggy_code, tests):
        prompt = f"""Decide whether the mutated Python function has a real observable semantic difference from the original. Ignore cosmetic, unreachable, equivalent, or syntax-only changes. Return JSON only: {{\"is_valid_bug\": true/false, \"reason\": \"brief explanation\"}}.\n\n{function_context(entry, original_code, buggy_code)}\nCandidate tests:\n```python\n{tests}\n```"""
        value = parse_json_object(self.call([{"role": "system", "content": "You are a conservative semantic bug judge."}, {"role": "user", "content": prompt}]))
        return value if isinstance(value, dict) and isinstance(value.get("is_valid_bug"), bool) else {"is_valid_bug": False, "reason": "unparseable judge response"}
