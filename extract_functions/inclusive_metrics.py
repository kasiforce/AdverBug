"""Benchmark lexical-body complexity metrics, v1.0.

Inspired by mozilla/rust-code-analysis src/metrics/cyclomatic.rs, but not
an exact port. CC = 1 + decision contributions over the target and nested
callable bodies. No extra base per nested callable. Exclude signatures,
class-level non-callable code, and other functions reached through calls.
"""

from python_tree_metrics import python_children, python_decisions

from lloc import JAVA_CALLABLES, JAVA_CLASSES, JS_CALLABLES, JS_CLASSES


CC_VERSION = 'inclusive-1.1-ts'
STRUCTURAL_VERSION = 'inclusive-1.1-ts'
CLASS_CONTAINERS = {'class_body','interface_body','enum_body','enum_body_declarations','annotation_type_body','enum_constant'}


def tree_class_members(node, callables, classes):
    if node.type in callables or node.type in classes:
        yield node
    elif node.type in CLASS_CONTAINERS:
        for child in node.named_children:
            yield from tree_class_members(child, callables, classes)


def tree_children(node, language):
    callables, classes = (JAVA_CALLABLES, JAVA_CLASSES) if language == 'java' else (JS_CALLABLES, JS_CLASSES)
    if language == "java" and node.type in {"annotation", "marker_annotation"}:
        return []
    if node.type in callables:
        body = node.child_by_field_name('body')
        return [body] if body is not None else []
    if node.type in classes:
        body = node.child_by_field_name('body')
        return list(tree_class_members(body, callables, classes)) if body is not None else []
    if node.type in CLASS_CONTAINERS:
        return list(tree_class_members(node, callables, classes))
    return node.named_children


def walk_scope(function, language):
    """Preorder traversal with the same callable/class boundaries as LLOC."""
    stack = [function]
    while stack:
        node = stack.pop()
        yield node
        children = python_children(node) if language == 'python' else tree_children(node, language)
        stack.extend(reversed(children))


JAVA_DECISIONS = {'if_statement','for_statement','enhanced_for_statement','while_statement','do_statement','catch_clause','ternary_expression','assert_statement'}
JS_DECISIONS = {'if_statement','for_statement','for_in_statement','while_statement','do_statement','catch_clause','ternary_expression','switch_case'}


def tree_decisions(node, language):
    kind = node.type
    result = int(kind in (JAVA_DECISIONS if language == 'java' else JS_DECISIONS))
    if language == 'java' and kind == 'switch_label':
        # One increment per non-default label; comma-separated alternatives
        # sharing a label count once.
        if any(c.type == 'case' for c in node.children):
            result += 1
    if kind in {'binary_expression','assignment_expression','augmented_assignment_expression'}:
        tokens = {'&&','||'} if language == 'java' else {'&&','||','??','&&=','||=','??='}
        result += sum(c.type in tokens for c in node.children)
    return result


def compute_cc(function, language):
    if language == 'python':
        if function.has_error: raise ValueError('Cannot count CC of malformed function')
        return 1 + sum(python_decisions(n) for n in walk_scope(function, language))
    if language not in {'java','javascript','js'}:
        raise ValueError(f'Unsupported language: {language}')
    if function.has_error:
        raise ValueError('Cannot count CC of malformed function')
    return 1 + sum(tree_decisions(n, language) for n in walk_scope(function, language))
