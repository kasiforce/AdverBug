"""Conservative, auditable Python target-selection heuristics.

Signals are static evidence, not proof that an environment is required at runtime.
No project names or function-name download blacklists are used here.
"""
import json
import re
import tokenize
import tomllib
from itertools import chain
from pathlib import Path

if __package__:
    from .extrac_function import get_parser, walk
    from .python_tree_metrics import field, text, unwrap
else:
    from extrac_function import get_parser, walk
    from python_tree_metrics import field, text, unwrap

POLICY_VERSION = "1.0"
TEST_PARTS = {"test", "tests", "__tests__", "testing", "_testing", "testdata", "testfixtures"}
VENDOR_PARTS = {"vendor", "vendored", "_vendor", "third_party", "thirdparty", "extern", "external"}


def infer_source_roots(root):
    """Read common package metadata, then fall back to importable packages."""
    root = Path(root)
    warnings = []
    data = {}
    config = root / "pyproject.toml"
    if config.exists():
        try:
            data = tomllib.loads(config.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            warnings.append(f"Cannot read pyproject.toml: {error}")
    tool = data.get("tool", {})
    candidates = []
    setuptools = tool.get("setuptools", {})
    packages = setuptools.get("packages", {})
    if isinstance(packages, list):
        package_dir = setuptools.get("package-dir", {}).get("", "")
        candidates.extend(str(Path(package_dir) / p.replace(".", "/")) for p in packages)
    elif isinstance(packages, dict):
        find = packages.get("find", {})
        locations = find.get("where", ["."])
        for where in locations:
            for include in find.get("include", []):
                top = include.split(".")[0]
                if top.isidentifier():
                    candidates.append(str(Path(where) / top))
    for package in tool.get("poetry", {}).get("packages", []):
        if isinstance(package, dict) and "include" in package:
            candidates.append(str(Path(package.get("from", "")) / package["include"]))
    hatch = tool.get("hatch", {}).get("build", {})
    candidates.extend(hatch.get("targets", {}).get("wheel", {}).get("packages", []))
    for pattern in hatch.get("include", []):
        if isinstance(pattern, str) and ".." not in Path(pattern).parts:
            candidates.extend(p.relative_to(root).as_posix() for p in root.glob(pattern.lstrip("/"))
                              if p.is_dir() and (p / "__init__.py").is_file())
    def valid(values):
        return sorted({Path(v).as_posix() for v in values
                       if (root / v).is_dir() and (root / v).resolve().is_relative_to(root.resolve())})
    roots = valid(candidates)
    if roots:
        return roots, "package_metadata", warnings
    for base in [root / "src", root]:
        if not base.is_dir():
            continue
        roots = [p.relative_to(root).as_posix() for p in sorted(base.iterdir())
                 if p.is_dir() and p.name not in TEST_PARTS
                 and p.name not in {"docs", "examples", "tools", "scripts", "build_tools", "maint_tools", "codegen", "templategen", "test_init"}
                 and not p.name.startswith(".") and (p / "__init__.py").is_file()]
        if roots:
            return roots, "package_layout", warnings
    warnings.append("Package roots were not identified; scanning repository Python files")
    return [], "repository_fallback", warnings


def read_module(path):
    with tokenize.open(path) as handle:
        source = handle.read()
    module = get_parser("python").parse(source.encode("utf-8")).root_node
    if module.has_error:
        raise ValueError(f"Malformed Python Tree-sitter syntax tree: {path}")
    return source, module


def declares_version(path):
    _, module = read_module(path)
    return any(node.type == "assignment" and text(field(node, "left")) == "__version__"
               for node in walk(module))


def path_decision(root, path, source_roots=()):
    """Classify a file with explicit evidence; ambiguous origins remain eligible."""
    root, path = Path(root).resolve(), Path(path).resolve()
    rel = path.relative_to(root)
    result = {"path": rel.as_posix(), "eligible": True, "source_origin": "project",
              "selection_flags": [], "evidence": []}
    if any(p.lower() in TEST_PARTS for p in rel.parts[:-1]) or re.match(
            r"^(?:test_.*|.*_test|conftest|_?testing)\.py$", path.name):
        result.update(eligible=False, source_origin="test_support")
        result["evidence"].append("test_path_or_filename")
        return result
    if any(p.lower() in VENDOR_PARTS for p in rel.parts[:-1]):
        result.update(eligible=False, source_origin="bundled_dependency")
        result["evidence"].append("vendor_directory")
        return result
    # A nested package with a separate license and independent version metadata
    # is treated as a bundled component. Record this heuristic for review.
    package_roots = {(root / package).resolve() for package in source_roots}
    for parent in path.parents:
        if parent == root or parent in package_roots:
            break
        if len(parent.relative_to(root).parts) < 2 or not (parent / "__init__.py").is_file():
            continue
        licenses = [p for p in parent.iterdir() if p.is_file() and re.match(r"^(?:license|copying)(?:[._-].*)?$", p.name, re.I)]
        if not licenses:
            continue
        for meta in [parent / "__init__.py", parent / "version.py", parent / "_version.py"]:
            if meta.is_file() and declares_version(meta):
                result.update(eligible=False, source_origin="bundled_component")
                result["evidence"].extend(["nested_package_license_and_version", parent.relative_to(root).as_posix()])
                return result
    return result


def import_names(node):
    """Yield the source module, imported name and local alias from each clause."""
    module = field(node, "module_name")
    for item in node.children_by_field_name("name"):
        name = field(item, "name") if item.type == "aliased_import" else item
        alias = field(item, "alias")
        yield (text(module) if module is not None else "",
               text(name), text(alias) if alias is not None else "")


def classify_module(module, result):
    functions = checks = assertions = 0
    test_import = False
    for node in walk(module):
        if node.type == "function_definition":
            functions += 1
            checks += text(field(node, "name")).lstrip("_").startswith(("test_", "check_", "assert_"))
        elif node.type == "assert_statement":
            assertions += 1
        elif node.type == "call":
            target = unwrap(field(node, "function"))
            if target.type == "attribute":
                target = field(target, "attribute")
            assertions += target.type == "identifier" and text(target).startswith("assert_")
        elif node.type in {"import_statement", "import_from_statement"}:
            base = field(node, "module_name")
            modules = [text(base).lstrip(".")] if base is not None else []
            modules.extend(name for _, name, _ in import_names(node)
                           if base is None or name == "_testing")
            test_import |= any(m.split(".")[0] in {"pytest", "unittest"} or "_testing" in m.split(".")
                               for m in modules)
    if functions and checks * 2 >= functions and assertions >= 3 and test_import:
        result.update(eligible=False, source_origin="test_support")
        result["evidence"].append("check_function_majority_with_assertions_and_test_imports")
    elif test_import:
        result["selection_flags"].append("test_framework_reference")
    return result


def source_decision(root, path, source_roots=()):
    result = path_decision(root, path, source_roots)
    if result["eligible"]:
        _, module = read_module(path)
        classify_module(module, result)
    return result


def bound_names(target):
    if target is None:
        return
    if target.type == "identifier":
        yield text(target)
    elif target.type in {"pattern_list", "tuple_pattern", "list_pattern", "list_splat_pattern",
                         "dictionary_splat_pattern", "as_pattern_target", "parenthesized_expression"}:
        for child in target.named_children:
            yield from bound_names(child)


def dependency_signals(function, module_tree):
    """Report calls and import aliases from Python Tree-sitter nodes."""
    aliases = {}
    shadowed = set()
    for param in field(function, "parameters").named_children:
        target = field(param, "name")
        if target is None:
            target = param.named_children[0] if param.type == "typed_parameter" else param
        shadowed.update(bound_names(target))
    calls = []
    module_imports = (node for node in module_tree.named_children
                      if node.type in {"import_statement", "import_from_statement"})
    for node in chain(module_imports, walk(function)):
        if node.type in {"import_statement", "import_from_statement"}:
            for module, name, alias in import_names(node):
                if module.startswith("."):
                    continue
                if module:
                    aliases[alias or name] = module + "." + name
                else:
                    top = name.split(".")[0]
                    aliases[alias or top] = name if alias else top
        elif node.type in {"assignment", "augmented_assignment", "for_statement", "for_in_clause"}:
            shadowed.update(bound_names(field(node, "left")))
        elif node.type == "named_expression":
            shadowed.update(bound_names(field(node, "name")))
        elif node.type == "as_pattern" and node.parent.type == "with_item":
            shadowed.update(bound_names(field(node, "alias")))
        elif node.type == "call":
            calls.append(node)
    signals = []
    roots = {
        "network": ("requests.", "httpx.", "urllib.request.", "aiohttp.", "http.client.", "socket."),
        "gpu": ("torch.cuda.", "cupy.", "pycuda."),
        "database": ("sqlite3.connect", "psycopg.", "psycopg2.", "pymysql.", "redis."),
        "subprocess": ("subprocess.", "os.system", "os.popen"),
        "filesystem": ("open", "builtins.open", "io.open", "shutil.", "tempfile."),
    }
    for node in calls:
        target = unwrap(field(node, "function"))
        parts = []
        while target.type == "attribute":
            parts.append(text(field(target, "attribute")))
            target = unwrap(field(target, "object"))
        if target.type != "identifier":
            continue
        first = text(target)
        if first in shadowed or (first not in aliases and first != "open"):
            continue
        call = ".".join([aliases.get(first, first), *reversed(parts)])
        for category, prefixes in roots.items():
            if any(call.startswith(p) if p.endswith(".") else call == p for p in prefixes):
                signals.append({"category": category, "call": call, "line": node.start_point[0] + 1,
                                "evidence_scope": "lexical_body"})
    return sorted({json.dumps(s, sort_keys=True): s for s in signals}.values(),
                  key=lambda s: (s["line"], s["category"], s["call"]))
