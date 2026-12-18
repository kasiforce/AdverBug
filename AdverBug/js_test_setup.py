"""Resolve Jest imports against a project checkout without changing test logic."""

import json
import os
import re
from pathlib import Path

if __package__:
    from .repair_guard import _TOKEN
else:
    from repair_guard import _TOKEN


def relative_import(source, test):
    path = Path(os.path.relpath(source, Path(test).parent)).as_posix()
    return path if path.startswith("../") else "./" + path


def is_esm(project, path):
    if path.suffix in (".mjs", ".cjs"):
        return path.suffix == ".mjs"
    for parent in path.parents:
        if not parent.is_relative_to(project):
            break
        package = parent / "package.json"
        if package.is_file():
            return json.loads(package.read_text(encoding="utf-8")).get("type") == "module"
    return False


def _module_path(project, test, source, specifier):
    if not specifier.startswith(("../", "./")):
        return specifier
    suffix = re.sub(r"^(?:\.\.?/)+", "", specifier)
    if not suffix or ".." in Path(suffix).parts or Path(suffix).is_absolute():
        return specifier

    def resolve(path):
        for ext in ("", ".js", ".mjs", ".cjs", "/index.js"):
            candidate = Path(str(path) + ext).resolve()
            if candidate.is_relative_to(project) and candidate.is_file():
                return candidate
        return None

    if resolve(test.parent / specifier):
        return specifier
    # Only correct the parent depth for explicit project paths or the known target.
    if "/" in suffix and suffix.split("/")[0] == source.relative_to(project).parts[0]:
        candidate = resolve(project / suffix)
    elif suffix in (source.name, source.stem):
        candidate = source
    else:
        return specifier
    return relative_import(candidate, test) if candidate else specifier


def prepare_suite(project, entry, tests):
    """Return executable text and a suffix appropriate to the suite's module syntax."""
    project = Path(project).resolve()
    test = (project / entry["test_file"]).resolve()
    source = (project / entry["src_file"]).resolve()
    if not test.is_relative_to(project) or not source.is_relative_to(project) or test == source:
        raise ValueError("Invalid Jest input paths")
    matches = [m for m in _TOKEN.finditer(tests) if not m.group().startswith(("//", "/*"))]
    tokens = [m.group() for m in matches]
    replacements = []
    for i, match in enumerate(matches):
        token = tokens[i]
        if not token.startswith(("'.", '".')) or token[-1] != token[0]:
            continue
        prefix = tokens[max(0, i - 4):i]
        if not (prefix[-1:] in (["from"], ["import"]) or
                prefix[-2:] in (["require", "("], ["import", "("]) or
                (prefix[:2] == ["jest", "."] and prefix[-1] == "(" and
                 prefix[2] in {"mock", "unmock", "doMock", "requireActual", "unstable_mockModule"})):
            continue
        path = _module_path(project, test, source, token[1:-1])
        if path != token[1:-1]:
            replacements.append((match.start(), match.end(), json.dumps(path)))
    for start, end, value in reversed(replacements):
        tests = tests[:start] + value + tests[end:]

    esm = any(t == "import" and tokens[i+1:i+2] != ["("] for i, t in enumerate(tokens))
    commonjs = any(t == "require" and tokens[i+1:i+2] == ["("] for i, t in enumerate(tokens))
    default_esm = is_esm(project, test)
    suffix = test.suffix
    if esm and not default_esm:
        suffix = ".mjs"
    elif commonjs and not esm and default_esm and not is_esm(project, source):
        suffix = ".cjs"
    if esm or (default_esm and suffix != ".cjs"):
        if (any(tokens[i:i+2] == ["jest", "."] for i in range(len(tokens)))
                and not re.search(r"\b(?:const|var|let|function|class)\s+jest\b|\bimport\s+jest\b|"
                                  r"\bimport\s*\{[^}]*\bjest\b", tests)):
            tests = 'import { jest } from "@jest/globals";\n' + tests
    return tests, suffix
