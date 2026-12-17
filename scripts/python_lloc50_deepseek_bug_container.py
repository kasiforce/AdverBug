"""Apply one saved Python bug inside a disposable evaluation container."""

import ast
import copy
import importlib.util
import json
import textwrap
from pathlib import Path


def normalized(node):
    node = copy.deepcopy(node)
    for child in ast.walk(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            doc = ast.get_docstring(child, clean=False)
            if doc is not None:
                child.body[0].value.value = " ".join(doc.split())
    return ast.dump(node, include_attributes=False)


def main():
    item = json.loads(Path("/eval-input/bug.json").read_text())
    source = Path("/testbed") / item["src_file"]
    lines = source.read_text(encoding="utf-8").splitlines(keepends=True)
    expected = ast.parse(textwrap.dedent(item["code"]))
    replacement = textwrap.dedent(item["buggy_code"]).strip()
    mutated = ast.parse(replacement)
    types = (ast.FunctionDef, ast.AsyncFunctionDef)
    if len(expected.body) != 1 or len(mutated.body) != 1:
        raise ValueError("Expected exactly one function")
    if not isinstance(expected.body[0], types) or not isinstance(mutated.body[0], types):
        raise ValueError("Expected function definitions")
    if expected.body[0].name != mutated.body[0].name:
        raise ValueError("Bug changes the function name")
    candidates = []
    for node in ast.walk(ast.parse("".join(lines))):
        if isinstance(node, types) and normalized(node) == normalized(expected.body[0]):
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            candidates.append((start, node.end_lineno))
    if len(candidates) > 1:
        candidates = [(a, b) for a, b in candidates
                      if a <= item["start_line"] <= b and b == item["end_line"]]
    if len(candidates) != 1:
        raise ValueError(f"Expected one matching source function, found {len(candidates)}")
    start, end = candidates[0]
    indent = lines[start - 1][:len(lines[start - 1]) - len(lines[start - 1].lstrip())]
    patched = "".join(lines[:start - 1]) + textwrap.indent(replacement, indent) + "\n" + "".join(lines[end:])
    compile(patched, str(source), "exec")
    source.write_text(patched, encoding="utf-8")
    Path(importlib.util.cache_from_source(str(source))).unlink(missing_ok=True)
    print(json.dumps({"src_file": item["src_file"], "start_line": start, "end_line": end}))


if __name__ == "__main__":
    main()
