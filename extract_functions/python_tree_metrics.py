"""Python Tree-sitter rules for lexical-body metrics (no Python AST)."""
import re

PY_CALLABLES = {'function_definition', 'lambda'}
PY_CLASSES = {'class_definition'}
PY_STATEMENTS = set('''expression_statement import_statement import_from_statement
future_import_statement print_statement exec_statement assert_statement return_statement
 delete_statement raise_statement break_statement continue_statement if_statement
 elif_clause for_statement while_statement try_statement with_statement global_statement
 nonlocal_statement match_statement type_alias_statement'''.split())
PY_COMPS = {'list_comprehension','set_comprehension','dictionary_comprehension','generator_expression'}
PY_CONTROLS = {'if_statement','elif_clause','for_statement','while_statement','try_statement','with_statement','conditional_expression','match_statement'}
PY_CLASS_WRAPPERS = {'block','if_statement','elif_clause','else_clause','for_statement','while_statement','try_statement','except_clause','except_group_clause','finally_clause','with_statement','match_statement','case_clause','decorated_definition'}

def field(node, name):
    return node.child_by_field_name(name)

def text(node):
    return node.text.decode('utf-8')

def unwrap(node):
    while node is not None and node.type in {'parenthesized_expression','condition'} and len(node.named_children)==1:
        node = node.named_children[0]
    return node

def is_docstring(node):
    if node.type == 'expression_statement' and len(node.named_children) == 1:
        expr = unwrap(node.named_children[0])
    else:
        expr = unwrap(node)
    if expr.type not in {'string','concatenated_string'}:
        return False
    strings = [expr] if expr.type=='string' else [c for c in expr.named_children if c.type=='string']
    return bool(strings) and all(not re.match(r'(?i)^[rubf]*[bf][rubf]*[\"\']', text(s)) for s in strings)

def suite(body, strip_docstring=False):
    children = [n for n in body.named_children if n.type != 'comment']
    if strip_docstring and children and is_docstring(children[0]):
        children = children[1:]
    return children

def class_members(node):
    if node.type in PY_CALLABLES | PY_CLASSES:
        if node.type!='lambda':
            yield node
    elif node.type in PY_CLASS_WRAPPERS:
        for c in node.named_children:
            yield from class_members(c)

def python_children(node):
    kind = node.type
    if kind in PY_CALLABLES:
        body = field(node,'body')
        if body is None: return []
        return suite(body, True) if kind=='function_definition' and body.type=='block' else [body]
    if kind=='class_definition':
        body = field(node,'body')
        return list(class_members(body)) if body is not None else []
    if kind=='decorated_definition':
        return [c for c in node.named_children if c.type in PY_CALLABLES | PY_CLASSES]
    return list(node.named_children)

def walk_python(node):
    stack=[node]
    while stack:
        n=stack.pop(); yield n
        stack.extend(reversed(python_children(n)))

def python_lloc(function):
    if function.type not in PY_CALLABLES or function.has_error:
        raise ValueError('Expected valid Python Tree-sitter callable')
    return sum(n.type in PY_STATEMENTS or n.type == 'lambda'
               or (n.parent is not None and n.parent.type == 'block'
                   and n.type not in PY_STATEMENTS | PY_CALLABLES | PY_CLASSES
                   and n.type not in {'decorated_definition', 'pass_statement', 'comment'})
               for n in walk_python(function))

def case_guard(node):
    guard=field(node,'guard')
    if guard is not None:
        return guard
    return next((c for c in node.named_children if c.type=='if_clause'),None)

def guard_expr(node):
    if node is None: return None
    if node.type=='if_clause':
        return field(node,'condition') or next(iter(node.named_children),None)
    return node

def case_patterns(node):
    return [c for c in node.named_children if c.type not in {'if_clause','block','comment'} and c != case_guard(node)]

def irrefutable(node):
    k=node.type
    if k in {'case_pattern','as_pattern','union_pattern','or_pattern'}:
        children=[c for c in node.named_children if c.type!='comment']
        if k in {'union_pattern','or_pattern'}: return any(irrefutable(c) for c in children)
        if children: return irrefutable(children[0])
    if k=='dotted_name': return len([c for c in node.named_children if c.type!='comment'])==1
    if k=='identifier': return True
    return text(node).strip()=='_'

def python_decisions(node):
    k=node.type
    if k in {'if_statement','elif_clause','for_statement','while_statement','conditional_expression','except_clause','except_group_clause','assert_statement','for_in_clause','if_clause'}:
        return 1
    if k=='with_statement':
        clause=next((c for c in node.named_children if c.type=='with_clause'),None)
        return sum(c.type=='with_item' for c in clause.named_children) if clause is not None else 1
    if k=='boolean_operator':
        return sum(c.type in {'and','or'} for c in node.children)
    if k=='case_clause':
        patterns=case_patterns(node)
        guard=case_guard(node)
        return int(not any(irrefutable(p) for p in patterns)) + int(guard is not None and guard.type!='if_clause')
    if k in {'union_pattern','or_pattern'}:
        return sum(c.type=='|' for c in node.children)
    return 0

def atomic_conditions(node):
    node=unwrap(node)
    if node is None: return 0
    if node.type=='boolean_operator':
        return sum(atomic_conditions(c) for c in node.named_children if c.type!='comment')
    if node.type=='not_operator':
        return atomic_conditions(field(node,'argument') or next(iter(node.named_children),None))
    if node.type=='comparison_operator':
        # comparison operators are anonymous tokens (including is not / not in).
        return max(1, sum(c.type!='comment' for c in node.named_children)-1)
    return 1

def predicate(node):
    if node.type=='conditional_expression':
        children = [c for c in node.named_children if c.type != 'comment']
        return field(node,'condition') or (children[1] if len(children)>=3 else None)
    return field(node,'condition')

def structural_metrics(function):
    """Reset depth at callable boundaries; alternative clauses are peers."""
    mnd=bpc=0
    def visit(node,depth):
        nonlocal mnd,bpc
        k=node.type
        if k in PY_CALLABLES | PY_CLASSES:
            for c in python_children(node): visit(c,0)
            return
        if k in PY_COMPS:
            current=depth
            clauses=[c for c in node.named_children if c.type in {'for_in_clause','if_clause'}]
            for c in clauses:
                if c.type=='for_in_clause':
                    for item in c.named_children: visit(item,current)
                    current+=1
                else:
                    current+=1
                    bpc=max(bpc,atomic_conditions(guard_expr(c)))
                    for item in c.named_children: visit(item,current)
                mnd=max(mnd,current)
            for c in node.named_children:
                if c.type not in {'for_in_clause','if_clause'}: visit(c,current)
            return
        p=predicate(node) if k in {'if_statement','elif_clause','while_statement','conditional_expression'} else None
        if p is not None: bpc=max(bpc,atomic_conditions(p))
        if k=='case_clause':
            guard=case_guard(node)
            if guard is not None: bpc=max(bpc,atomic_conditions(guard_expr(guard)))
        current=depth+int(k in PY_CONTROLS)
        mnd=max(mnd,current)
        for c in python_children(node):
            d=current
            if k=='if_statement' and c.type=='elif_clause': d=depth
            elif k in {'if_statement','elif_clause','conditional_expression'} and c==p: d=depth
            elif k=='try_statement' and c.type in {'except_clause','except_group_clause','finally_clause','else_clause'}: d=current
            elif k=='match_statement' and c==field(node,'subject'): d=depth
            visit(c,d)
    visit(function,0)
    return mnd,bpc
