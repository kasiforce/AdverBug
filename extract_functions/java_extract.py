#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Project-relative Java complexity stratification and reproducible sampling."""

import argparse
import json
import os
import re
import time
import random
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

# from tree_sitter import Language, Parser
# import tree_sitter_java
try:
    from multi_parser import java_parser
except ImportError:
    from .multi_parser import java_parser

from extrac_function import build_repository_index, resolve_project_callee_metrics



try:
    import lizard
except ImportError:  # pragma: no cover - fallback is used only without lizard
    lizard = None


FANOUT_FIELDS = (
    "resolved_project_callee_count", "loose_project_outgoing_degree",
    "broad_project_outgoing_degree", "unresolved_project_candidate_call_sites",
    "unresolved_supported_target_count", "unresolved_name_only_target_count",
    "legacy_like_project_outgoing_degree", "fanout_metric_version",
)

# JAVA_LANGUAGE = Language(tree_sitter_java.language())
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
    'vendor',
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
    return java_parser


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


def is_deprecated(node) -> bool:
    """Return True when a declaration contains a Deprecated annotation."""
    stack = [node]
    while stack:
        current = stack.pop()
        if current.type in {"annotation", "marker_annotation"}:
            text = current.text.decode("utf-8", errors="replace")
            if "Deprecated" in text:
                return True
        # Only inspect modifier/declaration metadata, not arbitrary method bodies.
        if current is node or current.type in {"modifiers", "modifier"}:
            stack.extend(current.children)
    return False


def is_simple_field_accessor(method_node, source: bytes, field_names: Set[str], class_name: str) -> bool:
    """Exclude bean accessors consisting solely of a field read or assignment."""
    name = get_method_name(method_node, source)
    body = method_node.child_by_field_name('body')
    parameters = method_node.child_by_field_name('parameters')
    if body is None or parameters is None:
        return False
    statements = [child for child in body.named_children
                  if child.type not in {'line_comment', 'block_comment'}]
    params = [child for child in parameters.named_children
              if child.type not in {'line_comment', 'block_comment'}]
    if len(statements) != 1:
        return False

    def is_field(expression):
        if expression.type == 'identifier':
            return get_node_text(expression, source) in field_names
        if expression.type == 'field_access':
            owner = expression.child_by_field_name('object')
            field = expression.child_by_field_name('field')
            return (owner is not None and field is not None
                    and get_node_text(owner, source) in {'this', class_name}
                    and (get_node_text(owner, source) == 'this'
                         or get_node_text(field, source) in field_names))
        return False

    statement = statements[0]
    expressions = [child for child in statement.named_children
                   if child.type not in {'line_comment', 'block_comment'}]
    if len(expressions) != 1:
        return False
    expression = expressions[0]
    if not params and statement.type == 'return_statement':
        bean_name = bool(re.fullmatch(r'get[A-Z].*', name))
        return_type = method_node.child_by_field_name('type')
        boolean_name = (bool(re.fullmatch(r'is[A-Z].*', name)) and return_type is not None
                        and get_node_text(return_type, source) in {'boolean', 'Boolean'})
        return (bean_name or boolean_name) and is_field(expression)
    if (len(params) != 1 or params[0].type != 'formal_parameter'
            or not re.fullmatch(r'set[A-Z].*', name)
            or statement.type != 'expression_statement'
            or expression.type != 'assignment_expression'):
        return False
    return_type = method_node.child_by_field_name('type')
    left = expression.child_by_field_name('left')
    right = expression.child_by_field_name('right')
    operator = expression.child_by_field_name('operator')
    parameter_name = params[0].child_by_field_name('name')
    return (return_type is not None and get_node_text(return_type, source) == 'void'
            and left is not None and is_field(left)
            and right is not None and right.type == 'identifier'
            and parameter_name is not None
            and get_node_text(right, source) == get_node_text(parameter_name, source)
            and operator is not None and get_node_text(operator, source) == '='
            and not (left.type == 'identifier'
                     and get_node_text(left, source) == get_node_text(parameter_name, source)))


def extract_imports(source: bytes) -> List[str]:
    text = source.decode("utf-8", errors="ignore")
    return [m.strip() for m in re.findall(
        r"^\s*import\s+(?:static\s+)?[^;]+;", text, flags=re.MULTILINE
    )]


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


def discover_java_files(project_root: str) -> List[str]:
    """Recursively collect production Java files, excluding test/build directories."""
    root_path = Path(project_root).resolve()
    java_files: List[str] = []
    for current_root, dirs, files in os.walk(root_path):
        # Mutate dirs in place so os.walk does not descend into ignored folders.
        dirs[:] = [d for d in dirs if not is_ignored_dir_name(d) and not d.startswith(".")]
        for filename in files:
            if not filename.endswith(".java"):
                continue
            if any(pattern.match(filename) for pattern in TEST_FILE_PATTERNS):
                continue
            full_path = Path(current_root) / filename
            relative_parts = full_path.relative_to(root_path).parts[:-1]
            if any(is_ignored_dir_name(part) for part in relative_parts):
                continue
            java_files.append(str(full_path))
    return sorted(set(java_files))


# Count syntactic control nesting, excluding nested callable/type bodies.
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
        if node.type in SCOPE_NODES:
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

RANK_METRICS = {"cc": "complexity", "fanout": "loose_project_outgoing_degree", "mnd": "mnd", "max_bpc": "max_bpc"}

def rank_and_sample(records, quota=10, seed=42):
    n = len(records)
    for label, key in RANK_METRICS.items():
        ordered = sorted(records, key=lambda m: m[key])
        i = 0
        while i < n:
            j = i + 1
            while j < n and ordered[j][key] == ordered[i][key]:
                j += 1
            rank = (i + 1 + j) / 2
            value = (rank - 1) / (n - 1) if n > 1 else 0.5
            for m in ordered[i:j]:
                m[label + "_percentile"] = value
            i = j
    for m in records:
        m["complexity_score"] = sum(m[k + "_percentile"] for k in RANK_METRICS) / 4
    rng = random.Random(seed)
    ordered = sorted(records, key=lambda m: (m["src_file"], m["start_line"], m["name"]))
    rng.shuffle(ordered)  # seeded tie-breaking, only affects equal scores
    ordered.sort(key=lambda m: m["complexity_score"])
    q, r = divmod(n, 3)
    sizes = [q + int(i < r) for i in range(3)]
    tiers = {}
    selected = []
    start = 0
    for label, size in zip(("low", "medium", "high"), sizes):
        members = ordered[start:start+size]
        start += size
        tiers[label] = members
        for m in members:
            m["complexity_tier"] = label
        selected.extend(rng.sample(members, min(quota, size)))
    return selected, tiers

class JavaProjectTestScopeExtractor:
    """Parse Java production files and keep every method meeting all thresholds."""

    def __init__(
        self,
        project_root: str,
        file_list: List[str],
        output_file: Optional[str] = None,
        min_loc_threshold: int = 10,
        samples_per_tier: int = 10,
        seed: int = 42,
    ):
        self.project_root = str(Path(project_root).resolve())
        self.files = file_list
        self.output_file = output_file
        self.min_loc_threshold = min_loc_threshold
        self.samples_per_tier = samples_per_tier
        self.seed = seed
        if min_loc_threshold < 1 or samples_per_tier < 0:
            raise ValueError("Invalid LOC or sampling quota")
        self.parser = create_java_parser()
        self.repository_index = None
        self.metric_stats = defaultdict(int)
        self.call_metric_errors = []
        self.parse_errors = []
        # Keyed by simple class name to keep compatibility with the original inheritance code.
        self.classes: Dict[str, Dict[str, Any]] = {}
        self.stats: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))

        if lizard is None:
            raise RuntimeError("Lizard is required: pip install lizard")

    def _compute_complexity_and_loc(self, method_code: str) -> Tuple[int, int, int]:
        """Return cyclomatic complexity, non-blank LOC, and parameter count."""
        if lizard is not None:
            try:
                report = lizard.analyze_file.analyze_source_code("Temp.java", method_code)
                if report.function_list:
                    fn = report.function_list[0]
                    complexity = int(getattr(fn, "cyclomatic_complexity", 1))
                    loc = int(getattr(fn, "nloc", 0))
                    params = getattr(fn, "full_parameters", []) or []
                    self.metric_stats["lizard_method"] += 1
                    return complexity, loc, len(params)
            except Exception as exc:
                print(f"警告：Lizard 分析方法失败，将使用近似值：{exc}")

        self.metric_stats["approximate"] += 1
        nonblank_lines = [line for line in method_code.splitlines() if line.strip()]
        loc = len(nonblank_lines)
        # Lightweight fallback; unlike Lizard this is only an approximation.
        branches = len(re.findall(
            r"\b(if|for|while|case|catch)\b|&&|\|\||\?(?!\.)", method_code
        ))
        complexity = 1 + branches
        signature = method_code.splitlines()[0] if method_code.splitlines() else ""
        params_match = re.search(r"\((.*?)\)", signature)
        param_text = params_match.group(1).strip() if params_match else ""
        param_count = len([p for p in param_text.split(",") if p.strip()]) if param_text else 0
        return complexity, loc, param_count

    def _file_lizard_index(self, file_path: str, source: bytes) -> Dict[Tuple[str, int], List[Any]]:
        """Index Lizard results by simple method name and inclusive end line."""
        result = defaultdict(list)
        if lizard is None:
            return result
        try:
            report = lizard.analyze_file.analyze_source_code(
                file_path, source.decode("utf-8", errors="replace")
            )
            for fn in report.function_list:
                name = str(fn.name).replace("::", ".").rsplit(".", 1)[-1]
                result[(name, int(fn.end_line))].append(fn)
            self.metric_stats["lizard_files"] += 1
        except Exception as exc:
            print(f"警告：文件级 Lizard 分析失败，将回退到方法级：{file_path}: {exc}")
        return result

    def _method_metrics(self, node, source, name, file_metrics):
        start = get_point_row(node.start_point) + 1
        end = get_point_row(node.end_point) + 1
        candidates = [fn for fn in file_metrics.get((name, end), [])
                      if start <= int(fn.start_line) <= end]
        if len(candidates) == 1:
            fn = candidates[0]
            self.metric_stats["lizard_file_match"] += 1
            return (int(fn.cyclomatic_complexity), int(fn.nloc),
                    len(fn.full_parameters or []), "lizard_file")
        before = self.metric_stats["approximate"]
        cc, loc, params = self._compute_complexity_and_loc(get_node_text(node, source))
        origin = "approximate" if self.metric_stats["approximate"] > before else "lizard_method"
        return cc, loc, params, origin

    def _compute_outgoing_degree(self, method_node, source: bytes) -> int:
        """Count unique Java call expressions within this method using Tree-sitter.

        This is a syntax-level approximation, not a fully resolved call graph.
        Repeated identical expressions count once. Calls inside nested classes or
        lambdas are not attributed to the enclosing method. Object creation is
        counted as a distinct constructor-like call expression (e.g. ``new Foo``).
        """
        callees: Set[str] = set()
        nested_scopes = {
            "method_declaration", "constructor_declaration", "class_declaration",
            "interface_declaration", "enum_declaration", "record_declaration",
            "annotation_type_declaration", "lambda_expression", "anonymous_class_body",
        }

        def visit(node, is_root: bool = False) -> None:
            if not is_root and node.type in nested_scopes:
                return

            if node.type == "method_invocation":
                name_node = node.child_by_field_name("name")
                object_node = node.child_by_field_name("object")
                if name_node is not None:
                    name = get_node_text(name_node, source).strip()
                    if object_node is not None:
                        obj = get_node_text(object_node, source).strip()
                        callees.add(f"{obj}.{name}")
                    else:
                        callees.add(name)

            elif node.type == "object_creation_expression":
                type_node = node.child_by_field_name("type")
                if type_node is not None:
                    callees.add("new " + get_node_text(type_node, source).strip())

            for child in node.children:
                visit(child)

        visit(method_node, is_root=True)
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
        imports = extract_imports(source)
        file_metrics = self._file_lizard_index(file_path, source)
        package_match = re.search(rb"\bpackage\s+([\w.]+)\s*;", source)
        package_name = package_match.group(1).decode("utf-8", errors="replace") if package_match else ""

        stack = [tree.root_node]
        while stack:
            node = stack.pop()
            if node.type in CLASS_NODE_TYPES:
                self._parse_class_node(node, source, file_path, imports, package_name, file_metrics)
            # Continue traversal so nested/local classes are discoverable too.
            stack.extend(reversed(node.children))

    def _parse_class_node(
        self, class_node, source: bytes, file_path: str,
        imports: List[str], package_name: str, file_metrics: Dict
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
                    if method_body is None or method_body.has_error or not any(
                        n.type not in {"line_comment", "block_comment", "comment", "empty_statement"}
                        for n in method_body.named_children
                    ) or re.search(r"@(?:[\w.]+\.)?(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)\b", method_code.split("{", 1)[0]):
                        continue
                    complexity, loc, param_count, metrics_source = self._method_metrics(
                        child, source, method_name, file_metrics)
                    if loc < self.min_loc_threshold:
                        continue
                    if metrics_source == "approximate":
                        self.parse_errors.append({"file": file_path, "name": method_name, "error": "Lizard metric unavailable"})
                        continue
                    outgoing_degree = self._compute_outgoing_degree(child, source)
                    mnd, max_bpc = structural_metrics(method_body, source)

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
                        "loc": loc,
                        "complexity": complexity,
                        "param_count": param_count,
                        "complexity_metrics_source": metrics_source,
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
        self.call_metric_errors.clear()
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
            self.repository_index = build_repository_index(self.project_root, allowed_files=relative_files)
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
            except ValueError as exc:
                self.call_metric_errors.append({"file": method["src_file"], "name": method["name"], "start_line": method["start_line"], "error": str(exc)})
            if i % 250 == 0:
                print(f"[调用解析] {i}/{len(candidates)}；耗时 {time.monotonic()-t:.2f}s", flush=True)
        print(f"[调用解析] 耗时 {time.monotonic()-t:.2f}s")
        selected, tiers = rank_and_sample(valid, self.samples_per_tier, self.seed)
        for method in valid:
            method["project_root"] = self.project_root
            method["test_file"] = self._gen_test_file_path(method["src_file"], method["name"])
            method["src_file"] = os.path.relpath(method["src_file"], self.project_root)
        if self.output_file:
            self._save_to_json(selected)
            path = Path(self.output_file)
            # Save all candidate metrics without duplicating source/context payloads.
            audit = [{k:v for k,v in m.items() if k not in {"code", "class_constructor", "class_fields", "imports"}} for m in valid]
            path.with_suffix(".candidates.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
            diagnostics = {"candidate_count": len(candidates), "scored_count": len(valid), "seed": self.seed,
                "tier_sizes": {k:len(v) for k,v in tiers.items()}, "selected_sizes": {k:sum(m["complexity_tier"]==k for m in selected) for k in tiers},
                "metric_stats": dict(self.metric_stats), "parse_errors": self.parse_errors,
                "call_metric_errors": self.call_metric_errors, "index_skipped": (self.repository_index or {}).get("skipped", []),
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
    parser.add_argument("--min-loc", type=int, default=30)
    parser.add_argument("--samples-per-tier", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    extractor = JavaProjectTestScopeExtractor(args.project_root, discover_java_files(args.project_root), args.output,
        min_loc_threshold=args.min_loc, samples_per_tier=args.samples_per_tier, seed=args.seed)
    extractor.extract_and_select_functions()

if __name__ == "__main__":
    main()
