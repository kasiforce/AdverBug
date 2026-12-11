"""Function-body LLOC, inspired by rust-code-analysis src/metrics/loc.rs.

Benchmark-specific normalization: count statements, not physical lines or blocks;
include lexically nested callable bodies, never follow calls into other functions.
All languages accept Tree-sitter callable nodes.
This is not a bit-for-bit port of rust-code-analysis.
"""
try:
    from python_tree_metrics import python_lloc
except ImportError:
    from .python_tree_metrics import python_lloc

LLOC_VERSION = '1.2-ts'
JAVA_STATEMENTS = frozenset('''assert_statement break_statement continue_statement
 do_statement enhanced_for_statement expression_statement for_statement if_statement
 return_statement switch_expression switch_statement throw_statement try_statement
 try_with_resources_statement while_statement local_variable_declaration
 synchronized_statement yield_statement explicit_constructor_invocation'''.split())
JS_STATEMENTS = frozenset('''expression_statement variable_declaration lexical_declaration
 import_statement export_statement if_statement switch_statement for_statement
 for_in_statement while_statement do_statement try_statement with_statement
 break_statement continue_statement debugger_statement return_statement throw_statement'''.split())
JAVA_CALLABLES = {'method_declaration','constructor_declaration','compact_constructor_declaration','lambda_expression'}
JS_CALLABLES = {'function_declaration','function_expression','function','generator_function',
                'generator_function_declaration','arrow_function','method_definition'}


# Class declarations and class expressions are structural containers. Only
# their callable members (and nested classes) contribute to function LLOC.
JAVA_CLASSES = {'class_declaration', 'interface_declaration', 'enum_declaration',
                'record_declaration', 'annotation_type_declaration'}
JS_CLASSES = {'class_declaration', 'class', 'class_expression'}


def tree_sitter_lloc(function, language):
    """Java/JS statement counts with consistent nested callable boundaries."""
    if language == 'java':
        statements, callables, classes = JAVA_STATEMENTS, JAVA_CALLABLES, JAVA_CLASSES
    elif language in {'javascript', 'js'}:
        statements, callables, classes = JS_STATEMENTS, JS_CALLABLES, JS_CLASSES
    else:
        raise ValueError(f'Unsupported language: {language}')
    if function.has_error:
        raise ValueError('Cannot count LLOC of malformed function')

    def callable_body(node):
        body = node.child_by_field_name('body')
        if body is None:
            return 0
        # Expression-bodied lambdas/arrows represent one logical operation,
        # whether their result is returned or discarded (Java void lambda).
        expression_body = (
            (language == 'java' and node.type == 'lambda_expression'
             and body.type != 'block')
            or (language in {'javascript', 'js'} and node.type == 'arrow_function'
                and body.type != 'statement_block')
        )
        return int(expression_body) + visit(body)

    def class_members(node):
        # Enum body declaration wrappers contain methods and nested types.
        # Field declarations and static/instance initializers are excluded.
        if node.type in callables or node.type in classes:
            return visit(node)
        if node.type in {'class_body', 'interface_body', 'enum_body',
                         'enum_body_declarations', 'annotation_type_body',
                         'enum_constant'}:
            return sum(class_members(c) for c in node.named_children)
        return 0

    def visit(node, parent=None):
        if language == "java" and node.type in {"annotation", "marker_annotation"}:
            return 0
        kind = node.type
        if kind in callables:
            return callable_body(node)
        if kind in classes:
            body = node.child_by_field_name('body')
            return class_members(body) if body is not None else 0
        # Anonymous Java classes have a class_body under object_creation_expression.
        if kind in {'class_body', 'interface_body', 'enum_body',
                    'annotation_type_body', 'enum_body_declarations'}:
            return class_members(node)
        # Empty statements are deliberately excluded in all languages.
        count = int(kind in statements)
        if (parent is not None and parent.type in {'for_statement','for_in_statement','enhanced_for_statement'}
                and kind in {'local_variable_declaration','variable_declaration','lexical_declaration','expression_statement'}
                and node != parent.child_by_field_name('body')):
            count = 0
        # Export is a wrapper; declarations, including classes and functions,
        # retain their own counts (a bare class declaration contributes zero).
        if kind == 'export_statement' and any(
                c.type in statements or c.type in callables or c.type in classes
                for c in node.named_children):
            count = 0
        return count + sum(visit(c, node) for c in node.named_children)

    return callable_body(function)


def compute_lloc(function, language):
    if language == 'python':
        return python_lloc(function)
    return tree_sitter_lloc(function, language)
