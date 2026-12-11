#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Project-relative Java complexity stratification and reproducible sampling."""

import argparse
import json
import os
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from lloc import compute_lloc, LLOC_VERSION

from benchmark_sampling import DEFAULT_MIN_LLOC, RANK_METRICS, rank_and_sample

from extrac_function import (build_repository_index, resolve_project_callee_metrics,
                              match_target, build_context_for_target, get_parser, walk)

from inclusive_metrics import compute_cc, CC_VERSION, STRUCTURAL_VERSION, tree_children, walk_scope, JAVA_CALLABLES, JAVA_CLASSES, CLASS_CONTAINERS


JAVA_CC_VERSION = CC_VERSION + "-annotation-free"
JAVA_STRUCTURAL_VERSION = STRUCTURAL_VERSION + "-annotation-free"

FANOUT_FIELDS = (
    "resolved_project_callee_count", "loose_project_outgoing_degree",
    "broad_project_outgoing_degree", "unresolved_project_candidate_call_sites",
    "unresolved_supported_target_count", "unresolved_name_only_target_count",
    "legacy_like_project_outgoing_degree", "fanout_metric_version",
)

CLASS_NODE_TYPES = {
    "class_declaration",
    "interface_declaration",
    "enum_declaration",
    "record_declaration",
    "annotation_type_declaration",
}
BODY_NODE_TYPES = {"class_body", "interface_body", "enum_body", "annotation_type_body"}
MODIFIER_TYPES = {
    "public", "private", "protected", "static", "abstract", "final",
    "synchronized", "native", "strictfp", "default", "transient", "volatile",
}

IGNORED_DIRS = {
    'test', 'tests', '__tests__', '__pycache__', '.git', '.svn', '.hg',
    'venv', 'env', '.env', 'virtualenv', 'envs',
    'archetype-resources', 'vendor', 'vendored', '_vendor', 'third_party', 'thirdparty', 'tools', 'generated-sources', 'testfixtures',
    '.vscode', '.idea', '.pytest_cache', '.mypy_cache',
    'build', 'dist', '*.egg-info', 'node_modules',
    'target', 'doc', 'docs', 'example', 'examples', 'coverage', 'script', 'scripts', 'benchmarks',
    'benchmark', '.cargo', '.direnv', 'demos'
}


def is_ignored_dir_name(name: str) -> bool:
    """Return whether a directory is outside the production extraction scope.

    Besides exact names such as ``benchmarks``, Java repositories commonly use
    module names such as ``parquet-benchmarks`` or ``foo_benchmark``.  Those
    modules contain benchmark drivers/JMH fixtures rather than production
    functions and should be excluded as well.
    """

    normalized = name.lower()
    if normalized in IGNORED_DIRS:
        return True
    return bool(re.search(r"(?:^|[-_.])benchmarks?(?:$|[-_.])", normalized))

# IGNORED_DIRS = {
#     ".git", ".svn", ".hg", ".idea", ".vscode", ".gradle", ".mvn",
#     "target", "build", "out", "bin", "dist", "generated-sources",
#     "node_modules", "vendor", "coverage", "reports", "report",
#     "test", "tests", "__tests__",
# }
TEST_FILE_PATTERNS = [
    re.compile(r"^Test.*\.java$", re.IGNORECASE),
    re.compile(r".*Test\.java$", re.IGNORECASE),
    re.compile(r".*Tests\.java$", re.IGNORECASE),
    re.compile(r".*TestCase\.java$", re.IGNORECASE),
    re.compile(r".*IT\.java$"),  # common integration-test suffix
]


def gen_test_file_path(project_root: str, file_path: str, function_name: Optional[str] = None) -> str:
    """Map a production file to the established Java test layout."""
    rel = os.path.relpath(file_path, project_root)
    rel_no_ext = os.path.splitext(rel)[0]
    path_parts = list(Path(rel_no_ext).parts)
    for index in range(len(path_parts) - 1):
        if path_parts[index] == "main" and path_parts[index + 1] == "java":
            path_parts[index] = "test"
            break
    rel_no_ext = Path(*path_parts).as_posix()
    package_dir = os.path.dirname(rel_no_ext)
    class_name = os.path.basename(rel_no_ext)
    method_name = function_name[:1].upper() + function_name[1:] if function_name else ""
    return f"{package_dir}/{class_name}{method_name}Tests.java"

def get_point_row(point):
    """兼容 Tree-sitter 0.21.3 的元组和新版 Point 对象。"""
    if isinstance(point, tuple):
        return point[0]
    return point.row

def create_java_parser():
    """Create a Tree-sitter Java parser using the modern API."""
    return get_parser("java")


def get_node_text(node, source: bytes) -> str:
    return source[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def get_name_node(node):
    """Get a declaration's name node, with a small grammar-version fallback."""
    name_node = node.child_by_field_name("name")
    if name_node is not None:
        return name_node
    for child in node.children:
        if child.type in {"identifier", "type_identifier"}:
            return child
    return None


def get_modifiers(node) -> List[str]:
    """Extract Java modifiers across common tree-sitter-java grammar layouts."""
    modifiers: List[str] = []
    for child in node.children:
        if child.type == "modifier":
            text = child.text.decode("utf-8", errors="replace").strip()
            # A modifier wrapper can include annotations; keep recognized words.
            for token in text.split():
                token = token.rstrip(";")
                if token in MODIFIER_TYPES:
                    modifiers.append(token)
        elif child.type in MODIFIER_TYPES:
            modifiers.append(child.type)
        elif child.type == "modifiers":
            for mod_child in child.children:
                if mod_child.type == "modifier":
                    text = mod_child.text.decode("utf-8", errors="replace").strip()
                    for token in text.split():
                        token = token.rstrip(";")
                        if token in MODIFIER_TYPES:
                            modifiers.append(token)
                elif mod_child.type in MODIFIER_TYPES:
                    modifiers.append(mod_child.type)
    return list(dict.fromkeys(modifiers))


def annotation_names(declaration):
    for modifiers in declaration.named_children:
        if modifiers.type == "modifiers":
            for annotation in modifiers.named_children:
                if annotation.type in {"annotation", "marker_annotation"}:
                    name = annotation.child_by_field_name("name")
                    if name is not None:
                        yield name.text.decode().rsplit(".", 1)[-1]


def is_deprecated(node):
    return "Deprecated" in annotation_names(node)


def is_simple_field_accessor(method_node, source, field_names, class_name):
    body = method_node.child_by_field_name("body")
    if body is None:
        return False
    statements = [n for n in body.named_children if n.type not in {"line_comment", "block_comment"}]
    if len(statements) != 1:
        return False
    params = {get_node_text(name, source) for p in method_node.child_by_field_name("parameters").named_children
              if (name := p.child_by_field_name("name")) is not None}

    def is_field(expr):
        if expr.type == "identifier":
            name = get_node_text(expr, source)
            return name in field_names and name not in params
        if expr.type == "field_access":
            owner = expr.child_by_field_name("object")
            return owner is not None and get_node_text(owner, source) in {"this", class_name}
        return False

    stmt = statements[0]
    expr = next((n for n in stmt.named_children if n.type not in {"line_comment", "block_comment"}), None)
    if expr is None:
        return False
    if stmt.type == "return_statement":
        return is_field(expr)
    if stmt.type == "expression_statement" and expr.type == "assignment_expression":
        return (expr.child_by_field_name("operator").type == "="
                and is_field(expr.child_by_field_name("left"))
                and get_node_text(expr.child_by_field_name("right"), source) in params)
    return False


def has_implementation(body):
    for stmt in body.named_children:
        if stmt.type in {"line_comment", "block_comment", "empty_statement"}:
            continue
        if stmt.type == "throw_statement":
            creation = next((n for n in stmt.named_children if n.type == "object_creation_expression"), None)
            if creation is not None:
                typ = creation.child_by_field_name("type")
                if typ is not None and typ.text.decode() in {"UnsupportedOperationException", "java.lang.UnsupportedOperationException"}:
                    continue
        return True
    return False


def is_test_helper(root, imports):
    if not any(re.match(r"import\s+(?:static\s+)?(?:org\.(?:junit|testng)|junit\.framework)\.", item)
               for item in imports):
        return False
    methods = checks = assertions = 0
    for node in walk(root):
        if node.type == "method_declaration":
            methods += 1
            checks += bool(re.match(r"(?:test|check|assert)(?:[A-Z_]|$)", node.child_by_field_name("name").text.decode()))
        elif node.type == "assert_statement":
            assertions += 1
        elif node.type == "method_invocation":
            assertions += bool(re.match(r"assert(?:[A-Z_]|$)", node.child_by_field_name("name").text.decode()))
    return bool(methods and 2 * checks >= methods and assertions >= 3)


def extract_imports(source, root=None):
    if root is None:
        root = create_java_parser().parse(source).root_node
    return [get_node_text(node, source) for node in root.named_children if node.type == "import_declaration"]


def get_class_superclasses(class_node, source: bytes) -> List[str]:
    """Extract simple superclass/interface names for lightweight inheritance handling."""
    names: List[str] = []
    for child in class_node.children:
        if child.type in {"superclass", "super_interfaces", "extends_interfaces", "extends_interfaces"}:
            for sub in child.named_children:
                if sub.type in {"type_identifier", "scoped_type_identifier", "generic_type"}:
                    text = get_node_text(sub, source).strip()
                    # Keep a simple name for lookup; full generic syntax is not needed here.
                    names.append(text.split("<", 1)[0].split(".")[-1])
    return list(dict.fromkeys(names))


def get_method_name(method_node, source: bytes) -> str:
    name_node = get_name_node(method_node)
    return get_node_text(name_node, source).strip() if name_node is not None else ""


def get_method_key(method_node, method_name: str, source: bytes) -> str:
    """Include the parameter-list text so overloads do not overwrite one another."""
    params = method_node.child_by_field_name("parameters")
    if params is None:
        params = next((c for c in method_node.children if c.type == "formal_parameters"), None)
    params_text = get_node_text(params, source).strip() if params is not None else "()"
    return f"{method_name}{params_text}"


EXCLUDED_MODULE_TOKENS = {"test", "tests", "testing", "testutils", "testkit", "testdata",
                          "benchmark", "benchmarks", "example", "examples", "demo", "demos", "jmh", "e2e"}
EXCLUDED_TOOL_DIRS = {"tools", "tooling", "build-tools", "buildtools", "build-logic", "dev", "qa"}


def java_source_kind(relative_path, extra_roots=()):
    """Conventional production/test source sets; custom production roots are opt-in."""
    parts = Path(relative_path).parts
    if "archetype-resources" in parts:
        return None
    if not parts or any(part.startswith(".") and part != "." for part in parts[:-1]) or not parts[-1].endswith(".java"):
        return None
    for i in range(len(parts)-3):
        if parts[i:i+3] not in [("src", "main", "java"), ("src", "test", "java")]:
            continue
        modules = parts[:i]
        if any(p.lower() in EXCLUDED_TOOL_DIRS or is_ignored_dir_name(p) or
               set(re.split(r"[-_.]", p.lower())) & EXCLUDED_MODULE_TOKENS for p in modules):
            return None
        if any(p.lower() in {"generated-sources", "testfixtures", "testdata"} for p in parts[i+3:-1]):
            return None
        if parts[i+1] == "main" and any(is_ignored_dir_name(p) or p.lower() == "testing" for p in parts[i+3:-1]):
            return None
        return "production" if parts[i+1] == "main" else "test"
    for root in extra_roots:
        r = Path(root).parts
        if parts[:len(r)] == r and not any(is_ignored_dir_name(p) for p in parts[:-1]):
            return "production"
    return None


def discover_java_files(project_root: str, include_tests=False, extra_roots=()) -> List[str]:
    root_path = Path(project_root).resolve()
    java_files = []
    for current_root, dirs, files in os.walk(root_path):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and
                         not (is_ignored_dir_name(d) and not (include_tests and d == "test")))
        for filename in files:
            full_path = Path(current_root) / filename
            kind = java_source_kind(full_path.relative_to(root_path), extra_roots)
            if kind == "production" and any(pattern.match(filename) for pattern in TEST_FILE_PATTERNS):
                continue
            if kind == "production" or (include_tests and kind == "test"):
                java_files.append(str(full_path))
    return sorted(set(java_files))


# Count control nesting inside each callable independently.
CONTROL_NODES = {"if_statement", "for_statement", "enhanced_for_statement", "while_statement", "do_statement", "switch_expression", "switch_statement", "try_statement", "try_with_resources_statement", "catch_clause", "synchronized_statement", "ternary_expression"}
PREDICATE_NODES = {"if_statement", "for_statement", "while_statement", "do_statement", "ternary_expression"}
SCOPE_NODES = CLASS_NODE_TYPES | {"method_declaration", "constructor_declaration", "lambda_expression", "class_body"}

def atomic_conditions(node, source):
    """Count syntactic boolean leaves, splitting only && and ||.

    Inspect direct operator tokens as a fallback for grammar versions that
    do not expose an operator field. Do not split comparisons, arithmetic,
    bitwise operators or expressions inside method-call arguments.
    """
    if node is None:
        return 0

    children = [c for c in node.named_children
                if c.type not in {"comment", "line_comment", "block_comment"}]

    if node.type in {"condition", "parenthesized_expression"} and len(children) == 1:
        return atomic_conditions(children[0], source)

    if node.type in {"unary_expression", "binary_expression"}:
        operator = node.child_by_field_name("operator")
        op = get_node_text(operator, source).strip() if operator is not None else ""
        if not op:
            # Operator tokens are immediate children, not arbitrary descendants.
            op = next((c.type for c in node.children
                       if c.type in {"!", "&&", "||"}), "")
        if node.type == "unary_expression" and op == "!":
            operand = node.child_by_field_name("operand")
            if operand is None and len(children) == 1:
                operand = children[0]
            if operand is not None:
                return atomic_conditions(operand, source)
        elif node.type == "binary_expression" and op in {"&&", "||"}:
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            if len(children) == 2:
                if left is None:
                    left = children[0]
                if right is None:
                    right = children[1]
            if left is not None and right is not None:
                return atomic_conditions(left, source) + atomic_conditions(right, source)
    return 1

def structural_metrics(body, source):
    mnd = max_bpc = 0
    stack = [(body, 0)]
    while stack:
        node, depth = stack.pop()
        if node.type in JAVA_CALLABLES | JAVA_CLASSES | CLASS_CONTAINERS:
            stack.extend((child, 0) for child in tree_children(node, "java"))
            continue
        if node.type in {"annotation", "marker_annotation"}:
            continue
        current = depth + int(node.type in CONTROL_NODES)
        mnd = max(mnd, current)
        if node.type in PREDICATE_NODES:
            max_bpc = max(max_bpc, atomic_conditions(node.child_by_field_name("condition"), source))
        alternative = node.child_by_field_name("alternative") if node.type == "if_statement" else None
        for child in node.named_children:
            # else-if is an alternative, not an extra nested if.
            next_depth = depth if alternative is not None and child == alternative and child.type == "if_statement" else current
            # catch is a sibling alternative of try, not nested in the try body.
            if node.type in {"try_statement", "try_with_resources_statement"} and child.type == "catch_clause":
                next_depth = depth
            stack.append((child, next_depth))
    return mnd, max_bpc

class JavaProjectTestScopeExtractor:
    """Parse Java production files and keep every method meeting all thresholds."""

    def __init__(
        self,
        project_root: str,
        file_list: List[str],
        output_file: Optional[str] = None,
        samples_per_tier: int = 10,
        seed: int = 42,
        include_context: bool = True,
        extra_roots=(),
        min_lloc=DEFAULT_MIN_LLOC,
    ):
        self.project_root = str(Path(project_root).resolve())
        self.files = [str(Path(p).resolve()) for p in file_list
                      if java_source_kind(Path(p).resolve().relative_to(Path(self.project_root)), extra_roots) == "production"
                      and not any(pattern.match(Path(p).name) for pattern in TEST_FILE_PATTERNS)]
        self.output_file = output_file
        self.min_lloc = min_lloc
        self.samples_per_tier = samples_per_tier
        self.seed = seed
        self.include_context = include_context
        self.extra_roots = tuple(extra_roots)
        self.context_errors = []
        if min_lloc < 0 or samples_per_tier < 1:
            raise ValueError("Invalid LLOC or sampling quota")
        self.parser = create_java_parser()
        self.repository_index = None
        self.metric_stats = defaultdict(int)
        self.call_metric_errors = []
        self.parse_errors = []
        self.metric_errors = []
        # Keyed by simple class name to keep compatibility with the original inheritance code.
        self.classes: Dict[str, Dict[str, Any]] = {}
        self.stats: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))

    def _method_metrics(self, node):
        cc = compute_cc(node, "java")
        params = node.child_by_field_name("parameters")
        count = sum(c.type in {"formal_parameter", "spread_parameter"} for c in params.named_children) if params is not None else 0
        self.metric_stats["tree_sitter_inclusive"] += 1
        return cc, count, "tree_sitter_inclusive"

    def _compute_outgoing_degree(self, method_node, source: bytes) -> int:
        """Count distinct syntactic calls in the inclusive lexical body."""
        callees = set()
        for node in walk_scope(method_node, "java"):
            if node.type == "method_invocation":
                name = node.child_by_field_name("name")
                obj = node.child_by_field_name("object")
                if name is not None:
                    callees.add((get_node_text(obj, source).strip() + "." if obj is not None else "") + get_node_text(name, source).strip())
            elif node.type == "object_creation_expression":
                typ = node.child_by_field_name("type")
                if typ is not None:
                    callees.add("new " + get_node_text(typ, source).strip())
            elif node.type == "explicit_constructor_invocation":
                callee = node.child_by_field_name("constructor")
                if callee is not None:
                    callees.add(get_node_text(callee, source).strip())
        return len(callees)

    def _parse_project(self) -> None:
        print(f"开始解析项目，文件数量: {len(self.files)}")
        for file_path in self.files:
            try:
                self._parse_file(file_path)
            except Exception as exc:
                self.parse_errors.append({"file": file_path, "error": str(exc)})
                print(f"解析文件失败 {file_path}: {exc}")

    def _parse_file(self, file_path: str) -> None:
        with open(file_path, "rb") as f:
            source = f.read()
        tree = self.parser.parse(source)
        root = tree.root_node
        if root.has_error:
            raise ValueError("Malformed Java Tree-sitter syntax tree")
        imports = extract_imports(source, root)
        if is_test_helper(root, imports):
            return
        package_name = next((get_node_text(name, source) for node in root.named_children
                             if node.type == "package_declaration" for name in node.named_children
                             if name.type in {"identifier", "scoped_identifier"}), "")

        stack = [tree.root_node]
        while stack:
            node = stack.pop()
            if node.type in CLASS_NODE_TYPES:
                if is_deprecated(node):
                    continue
                self._parse_class_node(node, source, file_path, imports, package_name)
            # Nested callable bodies belong to the enclosing target, not separate candidates.
            if node.type not in JAVA_CALLABLES:
                stack.extend(reversed(node.children))

    def _parse_class_node(
        self, class_node, source: bytes, file_path: str,
        imports: List[str], package_name: str
    ) -> None:
        if is_deprecated(class_node):
            return

        name_node = get_name_node(class_node)
        if name_node is None:
            return
        class_name = get_node_text(name_node, source).strip()
        if not class_name:
            return

        modifiers = get_modifiers(class_node)
        # A public method is not externally callable when it belongs to a
        # private nested type.  Walk the enclosing type declarations so both
        # candidate filtering and the stored FQN reflect Java's real access
        # boundary (for example ParquetFileReader.Chunk rather than Chunk).
        enclosing_types = []
        parent = class_node.parent
        while parent is not None:
            if parent.type in CLASS_NODE_TYPES:
                enclosing_name = get_name_node(parent)
                if enclosing_name is not None:
                    name = get_node_text(enclosing_name, source).strip()
                    if name:
                        enclosing_types.append((name, get_modifiers(parent)))
            parent = parent.parent
        enclosing_types.reverse()
        class_path = [name for name, _ in enclosing_types] + [class_name]
        full_class_name = ".".join(
            ([package_name] if package_name else []) + class_path)
        is_effectively_private = (
            "private" in modifiers
            or any("private" in ancestor_modifiers
                   for _, ancestor_modifiers in enclosing_types)
        )
        is_abstract = "abstract" in modifiers or class_node.type == "interface_declaration"
        superclasses = get_class_superclasses(class_node, source)
        body_node = next((c for c in class_node.children if c.type in BODY_NODE_TYPES), None)

        methods: Dict[str, Dict[str, Any]] = {}
        constructor_codes: List[str] = []
        field_codes: List[str] = []
        field_names = set()
        if body_node is not None:
            for declaration in body_node.named_children:
                if declaration.type == 'field_declaration':
                    for declarator in declaration.named_children:
                        if declarator.type == 'variable_declarator':
                            field_name = declarator.child_by_field_name('name')
                            if field_name is not None:
                                field_names.add(get_node_text(field_name, source))

        if body_node is not None:
            for child in body_node.children:
                if child.type == "method_declaration":
                    if is_deprecated(child):
                        continue
                    method_name = get_method_name(child, source)
                    if not method_name:
                        continue
                    method_modifiers = get_modifiers(child)

                    if class_node.type == "interface_declaration":
                        has_body = any(c.type == "block" for c in child.children)
                        if not has_body and "default" not in method_modifiers and "static" not in method_modifiers:
                            if "abstract" not in method_modifiers:
                                method_modifiers.append("abstract")

                    method_code = get_node_text(child, source)
                    # Skip ineligible methods before expensive metrics; they were never
                    # part of the original test-scope totals.
                    if (is_effectively_private or "private" in method_modifiers
                            or is_simple_field_accessor(child, source, field_names, class_name)):
                        continue
                    method_body = child.child_by_field_name("body")
                    if (method_body is None or not has_implementation(method_body)
                            or set(annotation_names(child)) & {"Test", "ParameterizedTest", "RepeatedTest", "TestFactory", "TestTemplate"}):
                        continue
                    try:
                        lloc = compute_lloc(child, "java")
                        if lloc < self.min_lloc:
                            continue
                        complexity, param_count, metrics_source = self._method_metrics(child)
                        outgoing_degree = self._compute_outgoing_degree(child, source)
                        mnd, max_bpc = structural_metrics(method_body, source)
                    except Exception as exc:
                        self.metric_errors.append({"file": file_path, "name": method_name,
                                                   "start_line": child.start_point[0] + 1, "error": str(exc)})
                        continue

                    return_type_node = child.child_by_field_name("type")
                    return_type_text = get_node_text(return_type_node, source).lower() if return_type_node else ""
                    is_async = (
                        "completablefuture" in return_type_text
                        or re.search(r"\bfuture\b", return_type_text) is not None
                        or "@Async" in method_code
                    )

                    method_key = get_method_key(child, method_name, source)
                    methods[method_key] = {
                        "name": method_name,
                        "method_key": method_key,
                        "src_file": file_path,
                        "code": method_code,
                        "is_static": "static" in method_modifiers,
                        "is_abstract": "abstract" in method_modifiers,
                        "is_simple_accessor": False,
                        "is_private": "private" in method_modifiers,
                        "is_protected": "protected" in method_modifiers,
                        "is_public": "public" in method_modifiers,
                        "lloc": lloc,
                        "lloc_metric_version": LLOC_VERSION,
                        "complexity": complexity,
                        "param_count": param_count,
                        "complexity_metrics_source": metrics_source,
                        "cc_metric_version": JAVA_CC_VERSION,
                        "structural_metric_version": JAVA_STRUCTURAL_VERSION,
                        "mnd": mnd,
                        "max_bpc": max_bpc,
                        "outgoing_degree": outgoing_degree,
                        "unique_callee_count": outgoing_degree,
                        "is_async": bool(is_async),
                        "type": "method",
                        "class_name": class_name,
                        "full_class_name": full_class_name,
                        "modifiers": method_modifiers,
                        "imports": imports,
                        "start_line": get_point_row(child.start_point) + 1,
                        "end_line": get_point_row(child.end_point) + 1,
                    }

                elif child.type == "constructor_declaration":
                    if not is_deprecated(child) and "private" not in get_modifiers(child):
                        constructor_codes.append(get_node_text(child, source))

                elif child.type == "field_declaration":
                    if not is_deprecated(child) and "private" not in get_modifiers(child):
                        field_codes.append(get_node_text(child, source))

        key = (file_path, class_node.start_byte, full_class_name)
        self.classes[key] = {
            "name": class_name,
            "full_class_name": full_class_name,
            "abstract": is_abstract,
            "is_effectively_private": is_effectively_private,
            "methods": methods,
            "constructor_codes": constructor_codes,
            "field_codes": field_codes,
            "superclasses": superclasses,
            "file": file_path,
            "imports": imports,
        }

    def _gen_test_file_path(self, file_path: str, function_name: str) -> str:
        return gen_test_file_path(self.project_root, file_path, function_name)

    def extract_and_select_functions(self) -> List[Dict[str, Any]]:
        started = time.monotonic()
        self.classes.clear()
        self.metric_stats.clear()
        self.parse_errors.clear()
        self.metric_errors.clear()
        self.call_metric_errors.clear()
        self.context_errors.clear()
        self.repository_index = None
        self._parse_project()
        candidates = []
        for cls in self.classes.values():
            for method in cls["methods"].values():
                method = dict(method)
                method["class_constructor"] = cls["constructor_codes"]
                method["class_fields"] = cls["field_codes"]
                candidates.append(method)
        print(f"[候选] {len(candidates)} 个方法；耗时 {time.monotonic()-started:.2f}s")
        if candidates:
            relative_files = [Path(p).resolve().relative_to(Path(self.project_root)).as_posix() for p in self.files]
            t = time.monotonic()
            production_paths = set(relative_files)
            # Include test sources in the same index only when context is requested.
            indexed_files = set(relative_files)
            if self.include_context:
                indexed_files.update(Path(p).resolve().relative_to(Path(self.project_root)).as_posix()
                    for p in discover_java_files(self.project_root, include_tests=True, extra_roots=self.extra_roots))
            self.repository_index = build_repository_index(self.project_root, allowed_files=sorted(indexed_files))
            # Explicit source-set boundary takes priority over naming heuristics.
            self.repository_index["production_function_ids"] = {
                f.id for f in self.repository_index["functions"]
                if f.path in production_paths and not f.is_test}

            print(f"[索引] 耗时 {time.monotonic()-t:.2f}s")
        valid = []
        t = time.monotonic()
        for i, method in enumerate(candidates, 1):
            try:
                metrics = resolve_project_callee_metrics(method, self.repository_index)
                for key in FANOUT_FIELDS:
                    method[key] = metrics[key]
                method["project_outgoing_degree"] = metrics["resolved_project_callee_count"]
                method["call_metrics_status"] = "ok"
                valid.append(method)
            except Exception as exc:
                self.call_metric_errors.append({"file": method["src_file"], "name": method["name"], "start_line": method["start_line"], "error": str(exc)})
            if i % 250 == 0:
                print(f"[调用解析] {i}/{len(candidates)}；耗时 {time.monotonic()-t:.2f}s", flush=True)
        print(f"[调用解析] 耗时 {time.monotonic()-t:.2f}s")
        selected, tiers = rank_and_sample(valid, self.samples_per_tier, self.seed)
        for method in valid:
            method["project_root"] = self.project_root
            method["test_file"] = self._gen_test_file_path(method["src_file"], method["name"])
            method["src_file"] = os.path.relpath(method["src_file"], self.project_root)
        # Distinguish overloaded methods / nested classes when filenames collide.
        path_groups = defaultdict(list)
        for method in valid:
            path_groups[method["test_file"]].append(method)
        for group in path_groups.values():
            if len(group) > 1:
                for method in group:
                    path = Path(method["test_file"])
                    method["test_file"] = path.with_name(path.stem + "_L" + str(method["start_line"]) + path.suffix).as_posix()
        if self.include_context:
            t = time.monotonic()
            for method in selected:
                try:
                    target = match_target(method, self.repository_index)
                    context = build_context_for_target(target, self.repository_index)
                    # Preserve the previous context schema and expose the requested arrays.
                    method["context"] = context
                    for key in ("direct_callers", "dependencies", "related_tests", "related_types"):
                        method[key] = context[key]
                    method["context_status"] = "ok"
                except Exception as exc:
                    method["context_status"] = "error"
                    method["context_error"] = str(exc)
                    self.context_errors.append({"file": method["src_file"], "name": method["name"], "error": str(exc)})
            print(f"[上下文] 耗时 {time.monotonic()-t:.2f}s；失败 {len(self.context_errors)} 个")
        if self.output_file:
            self._save_to_json(selected)
            path = Path(self.output_file)
            # Save all candidate metrics without duplicating source/context payloads.
            audit = [{k:v for k,v in m.items() if k not in {"code", "class_constructor", "class_fields", "imports", "context", "direct_callers", "dependencies", "related_tests", "related_types", "context_status", "context_error"}} for m in valid]
            path.with_suffix(".candidates.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
            diagnostics = {"candidate_count": len(candidates), "scored_count": len(valid), "seed": self.seed,
                "tier_sizes": {k:len(v) for k,v in tiers.items()}, "selected_sizes": {k:sum(m["complexity_tier"]==k for m in selected) for k in tiers},
                "min_lloc": self.min_lloc, "lloc_metric_version": LLOC_VERSION, "cc_metric_version": JAVA_CC_VERSION, "structural_metric_version": JAVA_STRUCTURAL_VERSION, "metric_stats": dict(self.metric_stats), "metric_errors": self.metric_errors, "parse_errors": self.parse_errors,
                "call_metric_errors": self.call_metric_errors, "context_errors": self.context_errors, "production_file_count": len(self.files), "source_policy": "src/main/java plus explicit extra roots", "extra_source_roots": list(self.extra_roots), "context_enabled": self.include_context, "index_skipped": (self.repository_index or {}).get("skipped", []),
                "elapsed_seconds": time.monotonic()-started}
            path.with_suffix(".diagnostics.json").write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[分层] { {k:len(v) for k,v in tiers.items()} }；抽样 {len(selected)}；总耗时 {time.monotonic()-started:.2f}s")
        return selected

    def _save_to_json(self, data: List[Dict[str, Any]]) -> None:
        if not self.output_file:
            return
        output_path = Path(self.output_file)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        print(f"\n结果已保存到: {output_path}")

    def save_to_json(self, output_file: Optional[str] = None) -> None:
        """Compatibility helper: update output path and run extraction."""
        if output_file:
            self.output_file = output_file
        self.extract_and_select_functions()


def main() -> None:
    parser = argparse.ArgumentParser(description="Java 项目四指标百分位评分及三分位抽样")
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--output", default="selected_methods.json")
    parser.add_argument("--min-lloc", type=int, default=DEFAULT_MIN_LLOC, help="Minimum logical statements; 0 disables this filter")
    parser.add_argument("--no-context", action="store_true", help="只计算指标并抽样，不索引测试源码或提取上下文")
    parser.add_argument("--extra-source-root", action="append", default=[], help="显式添加相对项目根目录的非标准生产源码目录")
    parser.add_argument("--samples-per-tier", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    extractor = JavaProjectTestScopeExtractor(args.project_root, discover_java_files(args.project_root, extra_roots=args.extra_source_root), args.output,
        samples_per_tier=args.samples_per_tier, seed=args.seed, include_context=not args.no_context, extra_roots=args.extra_source_root, min_lloc=args.min_lloc)
    extractor.extract_and_select_functions()

if __name__ == "__main__":
    main()
