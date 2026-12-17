"""Offline integrity checks and focused counterexamples for the source review."""
import __future__
import ast
import copy
import csv
import difflib
import hashlib
import json
import sys
import warnings
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
ART = Path(__file__).resolve().parent
DATA = ROOT / "dataset/lloc50_cross_language/python_adverbug_20261213"
SECTIONS = ["Functional Description", "Args", "Returns", "Preconditions", "Postconditions", "Invariants", "Exception"]


class StripDocs(ast.NodeTransformer):
    def visit_FunctionDef(self, node):
        self.generic_visit(node)
        if (node.body and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)):
            node.body = node.body[1:]
        return node

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef


def dump(node):
    return ast.dump(StripDocs().visit(copy.deepcopy(node)), include_attributes=False)


def isolated(path, name, namespace):
    """Compile the real function body, with explicit dependency stubs where needed."""
    tree = ast.parse((ROOT / path).read_text())
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
    node = copy.deepcopy(node)
    node.decorator_list = []
    module = ast.Module(body=[node], type_ignores=[])
    exec(compile(module, str(path), "exec", flags=__future__.annotations.compiler_flag), namespace)
    return namespace[name]


def examples():
    sys.path.insert(0, str(ROOT / "projects/jc"))
    from jc.parsers import git_log_s, ls, rsync, rsync_s, sfdisk, stat_s, url
    from jc.parsers.pbPlist.StrParse import UnQuotifyString
    evidence = []

    def check(name, call, expected=None, error=None):
        try:
            result = call()
        except Exception as exc:
            assert error and isinstance(exc, error), (name, type(exc), str(exc))
            evidence.append(dict(name=name, exception=type(exc).__name__, message=str(exc), passed=True))
        else:
            assert error is None and result == expected, (name, result, expected)
            evidence.append(dict(name=name, result=result, passed=True))

    check("jc octal consumption", lambda: UnQuotifyString(r"\012345", 0, 7), "S12345")
    check("jc rsync lowercase file-type", lambda: rsync.parse(">l......... file", raw=True, quiet=True), error=KeyError)
    check("jc rsync streaming decorator", lambda: list(rsync_s.parse(
        [">l......... file"], raw=True, quiet=True, ignore_exceptions=True))[0]["_jc_meta"]["success"], False)
    check("jc git-log streaming decorator", lambda: list(git_log_s.parse(
        ["garbage"], raw=True, quiet=True, ignore_exceptions=True))[0]["_jc_meta"]["success"], False)
    check("jc stat multi-line record", lambda: list(stat_s.parse(
        ["  File: test", "  Size: 1 Blocks: 1 IO Block: 4096 regular file"], raw=True, quiet=True)),
        [{"file": "test", "size": "1", "blocks": "1", "io_blocks": "4096", "type": "regular file"}])
    check("jc ls total-only", lambda: ls.parse("total 0", raw=True, quiet=True), error=IndexError)
    check("jc URL invalid IPv6", lambda: url.parse("http://[", raw=True, quiet=True), error=ValueError)
    check("jc sfdisk metadata without partition", lambda: sfdisk.parse("Disk model: Example", raw=True, quiet=True),
          [{"disk_model": "Example"}])

    # Execute actual Textual generator body with a minimal selector/declaration namespace.
    parse_rule_set = isolated("projects/textual/src/textual/css/parse.py", "parse_rule_set", {
        "SELECTOR_MAP": {}, "CombinatorType": SimpleNamespace(DESCENDENT=1, SAME=2),
        "StylesBuilder": lambda: None,
    })
    check("Textual generator exhausted token iterator (isolated)", lambda: next(parse_rule_set(
        "", iter(()), SimpleNamespace(name="whitespace"), False, 0)), error=RuntimeError)

    # Cache hit returns before other SQLGlot dependencies are needed.
    to_node = isolated("projects/sqlglot/sqlglot/lineage.py", "to_node", {})
    scope = SimpleNamespace()
    node = SimpleNamespace(name="cached")
    upstream = SimpleNamespace(downstream=[])
    calls = []
    returned = to_node("x", scope, None, None, upstream=upstream,
                       _cache={("x", id(scope), None, None, None): node}, on_node=calls.append)
    check("SQLGlot cached identity and callback (isolated)",
          lambda: returned is node and upstream.downstream == [node] and not calls, True)

    # Isolate only the report's label/name branch; metric arithmetic is stubbed explicitly.
    def metric(*args, average=None, **kwargs):
        return ([1, 1], [1, 1], [1, 1], [1, 1]) if average is None else (1, 1, 1, None)

    report = isolated("projects/scikit-learn/sklearn/metrics/_classification.py", "classification_report", {
        "_check_targets": lambda *args: ("binary", [0, 1], [0, 1], [0, 1], None),
        "np": SimpleNamespace(asarray=lambda x: x, sum=sum), "warnings": warnings,
        "precision_recall_fscore_support": metric,
    })
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        report([0, 1], [0, 1], labels=[0, 1], target_names=["one"], output_dict=True)
        check("classification_report explicit-label name mismatch warns (isolated)", lambda: len(seen), 1)
    check("classification_report inferred-label name mismatch raises (isolated)",
          lambda: report([0, 1], [0, 1], target_names=["one"], output_dict=True), error=ValueError)
    return evidence


def main():
    progress = json.loads((ART / "progress.json").read_text())
    findings = {(f["project"], f["index"]): f for f in progress["confirmed_findings"]}
    with (DATA / "reused_specifications.csv").open(encoding="utf-8-sig") as handle:
        reused = {(r["project"], int(r["index"])) for r in csv.DictReader(handle)}
    records, projects, patches = [], [], []
    parsed_files = {}
    changed_origins = Counter()
    for original_path in sorted((ART / "original_specifications").glob("*_specification.json")):
        project = original_path.stem.removesuffix("_specification")
        original = json.loads(original_path.read_text())
        current_path = DATA / original_path.name
        current = json.loads(current_path.read_text())
        assert len(original) == len(current)
        assert progress["reviewed"][project] == list(range(len(current)))
        changed_count = 0
        for index, (before, after) in enumerate(zip(original, current)):
            assert {k: v for k, v in before.items() if k != "specification"} == {
                k: v for k, v in after.items() if k != "specification"}
            assert after["specification_status"] == "ok"
            assert [line[:-1] for line in after["specification"].splitlines() if line in {
                title + ":" for title in SECTIONS}] == SECTIONS
            source_path = ROOT / "projects" / {"plotly": "plotly.py", "scikit": "scikit-learn"}.get(project, project) / after["src_file"]
            if source_path not in parsed_files:
                parsed_files[source_path] = ast.parse(source_path.read_text())
            expected = dump(ast.parse(after["code"]).body[0])
            matches = [n for n in ast.walk(parsed_files[source_path]) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                       and n.name == after["name"] and dump(n) == expected]
            assert matches, (project, index, "execution AST mismatch")
            node = next((n for n in matches if n.end_lineno == after["end_line"]), matches[0])
            changed = before["specification"] != after["specification"]
            assert changed == ((project, index) in findings), (project, index, "change/finding mismatch")
            origin = "reused" if (project, index) in reused else "newly_generated"
            changed_count += changed
            if changed:
                changed_origins[origin] += 1
                patches.extend(difflib.unified_diff([line + "\n" for line in before["specification"].splitlines()],
                                                  [line + "\n" for line in after["specification"].splitlines()],
                                                  fromfile=f"original/{project}/{index}/{after['name']}",
                                                  tofile=f"reviewed/{project}/{index}/{after['name']}"))
            records.append(dict(project=project, index=index, name=after["name"], class_name=after.get("class_name"),
                                source=str(source_path.relative_to(ROOT)), line=node.lineno, end_line=node.end_lineno,
                                status="corrected" if changed else "reviewed_no_change", origin=origin,
                                execution_ast_matches=True, finding=findings.get((project, index)),
                                specification_sha256=hashlib.sha256(after["specification"].encode()).hexdigest()))
        projects.append(dict(project=project, reviewed=len(current), corrected=changed_count, unchanged=len(current)-changed_count,
                             file=str(current_path.relative_to(ROOT)), sha256=hashlib.sha256(current_path.read_bytes()).hexdigest(),
                             original_sha256=hashlib.sha256(original_path.read_bytes()).hexdigest()))
    counterexamples = examples()
    assert len(records) == 154
    summary = dict(method="Direct expert source review in this session; no API calls or subagents used for review",
                   reviewed=len(records), corrected=sum(p["corrected"] for p in projects),
                   reviewed_no_change=sum(p["unchanged"] for p in projects), corrected_by_origin=dict(changed_origins),
                   non_specification_fields_unchanged=True, all_status_ok=True, execution_ast_matches=True,
                   ast_comparison_ignores_docstrings_only=True, required_sections_complete_and_ordered=True,
                   focused_counterexamples_passed=len(counterexamples), projects=projects,
                   limitations="Source review and focused local counterexamples, not exhaustive runtime or formal verification. Isolated cases explicitly stub dependencies; no full project suites were run.")
    (ART / "review.json").write_text(json.dumps(dict(summary=summary, functions=records, counterexamples=counterexamples), ensure_ascii=False, indent=2) + "\n")
    (ART / "specification_changes.diff").write_text("".join(patches))
    (DATA / "specification_semantic_review_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
