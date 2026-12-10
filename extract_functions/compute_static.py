#!/usr/bin/env python3
"""Add reproducible AST-based testing-complexity proxies to AdverBug JSON records.

Requires Python >=3.10 and tree-sitter==0.20.1 and tree-sitter-languages==1.10.2.
No repository checkout, model API, or execution of target code is required.
"""
from __future__ import annotations
import argparse
import csv
import json
import re
import sys
import textwrap
from pathlib import Path
from collections import Counter
from functools import lru_cache

VERSION = '1.1.1'
LANGS = {'python', 'java', 'js'}
CALLABLE = {
    'python': {'function_definition', 'lambda'},
    'java': {'method_declaration', 'constructor_declaration', 'compact_constructor_declaration', 'lambda_expression'},
    'js': {'function_declaration', 'function_expression', 'generator_function', 'generator_function_declaration', 'arrow_function', 'method_definition'},
}
NEST = {
    'python': {'if_statement','for_statement','while_statement','try_statement','with_statement','match_statement','conditional_expression','list_comprehension','set_comprehension','dictionary_comprehension','generator_expression'},
    'java': {'if_statement','for_statement','enhanced_for_statement','while_statement','do_statement','switch_expression','switch_statement','try_statement','try_with_resources_statement','synchronized_statement','ternary_expression'},
    'js': {'if_statement','for_statement','for_in_statement','while_statement','do_statement','switch_statement','try_statement','with_statement','ternary_expression'},
}
COND = {
    'python': {'if_statement','elif_clause','while_statement','conditional_expression','if_clause'},
    'java': {'if_statement','for_statement','while_statement','do_statement','ternary_expression','guard'},
    'js': {'if_statement','for_statement','while_statement','do_statement','ternary_expression'},
}
CALL = {'python': {'call'}, 'java': {'method_invocation','object_creation_expression'}, 'js': {'call_expression','new_expression'}}
ASSIGN = {'assignment','augmented_assignment','assignment_expression','augmented_assignment_expression','variable_declarator','named_expression'}
SKIP = {'class_definition','class_declaration','class','interface_declaration','enum_declaration','record_declaration','annotation_type_declaration','class_body'}
METRICS = ['max_nesting_depth','predicate_count','mean_predicate_complexity','max_predicate_complexity','state_dependent_branch_ratio','dependency_controlled_branch_ratio','exception_handler_count','explicit_throw_count','state_predicate_count','call_predicate_count','switch_case_count','max_switch_case_count','direct_max_nesting_depth','inclusive_max_nesting_depth','nested_callable_count','nested_predicate_count','inclusive_predicate_count','inclusive_switch_case_count']

def create_parser(language_name):
    import tree_sitter_languages
    from tree_sitter import Parser
    parser = Parser()
    parser.set_language(tree_sitter_languages.get_language(language_name))
    return parser

@lru_cache(None)
def parser(lang):
    return create_parser({'python': 'python', 'java': 'java', 'js': 'javascript'}[lang])

def txt(n):
    return n.text.decode('utf-8', errors='replace') if n is not None else ''

def field(n,*names):
    for name in names:
        v=n.child_by_field_name(name)
        if v is not None: return v
    return None

def descendants(n):
    stack=[n]
    while stack:
        x=stack.pop(); yield x
        stack.extend(reversed(x.named_children))

def scoped(n, lang):
    """Yield nodes in current callable only; nested callable/class bodies excluded."""
    stack=[n]
    while stack:
        x=stack.pop()
        if x != n and (x.type in CALLABLE[lang] or x.type in SKIP): continue
        yield x
        stack.extend(reversed(x.named_children))

def parse_target(code,lang,name):
    code=textwrap.dedent(code).strip('\n')
    if lang=='java':
        # Constructors require their original class name for best compatibility.
        match=re.match(r'[\w$]+$', name or '')
        cls=name if match and name not in {'class','interface','enum','record'} else '__MetricTarget__'
        variants=[('class_wrapper', f'class {cls} {{\n{code}\n}}')]
    elif lang=='js':
        variants=[('direct',code),('class_wrapper','class __MetricTarget__ {\n'+code+'\n}'),('object_wrapper','const __metric = {\n'+code+'\n};'),('expression_wrapper','const __metric = ('+code+');')]
    else: variants=[('direct',code)]
    for mode,source in variants:
        tree=parser(lang).parse(source.encode())
        nodes=[n for n in descendants(tree.root_node) if n.type in CALLABLE[lang]]
        # Outer callable only: a nested named function must never replace its target.
        outer=[]
        for n in nodes:
            a=n.parent
            while a is not None and a.type not in CALLABLE[lang]: a=a.parent
            if a is None: outer.append(n)
        named=[n for n in outer if txt(field(n,'name'))==name]
        if len(named)==1 and not named[0].has_error:
            return named[0],mode+('_recovered' if tree.root_node.has_error else '')
        if len(outer)==1 and not tree.root_node.has_error and not txt(field(outer[0],'name')):
            return outer[0],mode
    raise ValueError('No unique, error-free target callable found')

def predicate(n,lang):
    if n.type not in COND[lang]: return None
    c=field(n,'condition')
    if c is not None: return c
    if lang=='python' and n.type=='conditional_expression':
        # Python grammar: consequence, condition, alternative (all named).
        ch=[x for x in n.named_children if x.type!='comment']
        return ch[1] if len(ch)==3 else None
    if n.type in {'if_clause','guard'}:
        ch=[x for x in n.named_children if x.type!='comment']
        return ch[0] if len(ch)==1 else None
    return None

def unwrap(n):
    while n.type in {'condition','parenthesized_expression','parenthesized_condition'}:
        children=[c for c in n.named_children if c.type!='comment']
        if len(children)!=1: break
        n=children[0]
    return n

def operator(n):
    """Old Java grammars do not expose the operator field consistently."""
    op=field(n,'operator')
    if op is not None: return txt(op)
    for c in n.children:
        if not c.is_named and c.type in {'&&','||','and','or','!','not'}:
            return c.type
    return ''

def atoms(n):
    """Count short-circuit boolean terms, not comparisons inside function arguments."""
    n=unwrap(n)
    if n.type in {'boolean_operator','binary_expression'}:
        op=operator(n)
        if op in {'and','or','&&','||'}:
            a,b=field(n,'left'),field(n,'right')
            if a is None or b is None:
                operands=[c for c in n.named_children if c.type!='comment']
                if len(operands)==2: a,b=operands
            if a is not None and b is not None: return atoms(a)+atoms(b)
    if n.type in {'not_operator','unary_expression'}:
        op=operator(n)
        if n.type=='not_operator' or op=='!':
            arg=field(n,'argument','operand')
            if arg is None and n.named_children: arg=n.named_children[-1]
            if arg is not None: return atoms(arg)
    return 1

def simple_ids(n):
    if n is None: return set()
    if n.type=='identifier': return {txt(n)}
    # Do not treat assignments to object fields or subscripts as local definitions.
    if n.type in {'tuple','list','pattern_list','tuple_pattern','list_pattern','array_pattern'}:
        return set().union(*(simple_ids(c) for c in n.named_children))
    return set()

def java_fields(record):
    raw=record.get('class_fields') or []
    if not isinstance(raw,list): raw=[raw]
    result=set()
    for item in raw:
        if not isinstance(item,str): continue
        tree=parser('java').parse(('class __Fields__ {\n'+item+'\n}').encode())
        for n in descendants(tree.root_node):
            if n.type=='field_declaration' and not n.has_error:
                for c in n.named_children:
                    if c.type=='variable_declarator': result.update(simple_ids(field(c,'name')))
    return result

def parameter_names(root,lang):
    p=field(root,'parameters','parameter')
    if p is None: return set()
    names=set()
    for c in p.named_children if p.type!='identifier' else [p]:
        if c.type=='identifier': names.add(txt(c)); continue
        a=field(c,'name','pattern','left')
        if a is not None: names.update(simple_ids(a))
        elif lang=='python' and c.type in {'typed_parameter','list_splat_pattern','dictionary_splat_pattern'} and c.named_children:
            names.update(simple_ids(c.named_children[0]))
    return names

def is_reference(n):
    if n.type!='identifier': return False
    p=n.parent
    if p is None: return True
    # Property names, method names and type/name declaration positions aren't reads.
    for f in ('property','attribute','field','name','type'):
        if p.child_by_field_name(f)==n: return False
    return True

def sources(n,lang,state_names,taint):
    state=call=False
    for x in scoped(n,lang):
        if x.type in CALL[lang]: call=True
        if lang=='python' and x.type=='attribute' and txt(field(x,'object')) in {'self','cls'}: state=True
        if lang in {'java','js'} and x.type=='this': state=True
        if lang=='js' and x.type=='member_expression' and txt(field(x,'object'))=='this': state=True
        if is_reference(x):
            key=txt(x)
            if key in state_names: state=True
            a,b=taint.get(key,(False,False)); state|=a; call|=b
    return state,call

SWITCH = {'switch_statement','switch_expression'}
CASE = {'switch_label','switch_case','switch_default'}

def case_weight(n,lang):
    # Java comma-separated case labels represent separate alternatives.
    if lang=='java' and n.type=='switch_label':
        return max(1, 1+sum(c.type==',' for c in n.children))
    return 1

def control_stats(body,lang,include_nested=False):
    result=dict(depth=0,predicates=[],catches=0,throws=0,cases=0,max_cases=0,nested=0)
    switches={}
    stack=[(body,0,None)]
    while stack:
        n,depth,owner=stack.pop()
        if n != body and n.type in SKIP: continue
        if n != body and n.type in CALLABLE[lang]:
            if not include_nested: continue
            result['nested']+=1
            # Nested callable has its own control-flow depth and switch scope.
            depth=0; owner=None
        if n.type in NEST[lang]:
            p=n.parent
            is_else_if=n.type=='if_statement' and p is not None and (p.type=='else_clause' or (p.type=='if_statement' and field(p,'alternative')==n))
            if not is_else_if: depth+=1
        result['depth']=max(result['depth'],depth)
        c=predicate(n,lang)
        if c is not None: result['predicates'].append(c)
        if n.type in {'catch_clause','except_clause','except_group_clause'}: result['catches']+=1
        if n.type in {'throw_statement','raise_statement'}: result['throws']+=1
        if n.type in SWITCH:
            owner=(n.start_byte,n.end_byte); switches[owner]=0
        if n.type in CASE and owner is not None:
            w=case_weight(n,lang); switches[owner]+=w; result['cases']+=w
        stack.extend((c,depth,owner) for c in reversed(n.named_children))
    result['max_cases']=max(switches.values(),default=0)
    return result

def compute(record,lang):
    root,mode=parse_target(record['code'],lang,str(record.get('name','')))
    body=field(root,'body')
    if body is None: raise ValueError('Callable has no body')
    nodes=list(scoped(body,lang))
    bindings=[]; locals_=parameter_names(root,lang)
    for n in nodes:
        if n.type in ASSIGN:
            lhs=field(n,'left','name'); rhs=field(n,'right','value')
            ids=simple_ids(lhs)
            # Java/JS only declaration names count as local declarations.
            if lang=='python' or n.type=='variable_declarator': locals_.update(ids)
            if ids and rhs is not None: bindings.append((ids,rhs))
        if lang=='java' and n.type in {'enhanced_for_statement','catch_formal_parameter','formal_parameter'}:
            locals_.update(simple_ids(field(n,'name')))
    state_names=java_fields(record)-locals_ if lang=='java' else set()
    # Flow-insensitive may-dependence: union across assignments; fixpoint is monotone.
    taint={}
    for _ in range(len(bindings)+1):
        changed=False
        for ids,rhs in bindings:
            a,b=sources(rhs,lang,state_names,taint)
            for key in ids:
                old=taint.get(key,(False,False)); new=(old[0] or a,old[1] or b)
                if new!=old: taint[key]=new; changed=True
        if not changed: break
    direct=control_stats(body,lang,include_nested=False)
    inclusive=control_stats(body,lang,include_nested=True)
    max_depth=direct['depth']; predicates=direct['predicates']
    catches=direct['catches']; throws=direct['throws']; cases=direct['cases']
    count=len(predicates)
    sizes=[atoms(p) for p in predicates]
    flags=[sources(p,lang,state_names,taint) for p in predicates]
    s=sum(a for a,b in flags); d=sum(b for a,b in flags)
    return dict(max_nesting_depth=max_depth,predicate_count=count,mean_predicate_complexity=sum(sizes)/count if count else None,max_predicate_complexity=max(sizes) if count else None,state_dependent_branch_ratio=s/count if count else None,dependency_controlled_branch_ratio=d/count if count else None,exception_handler_count=catches,explicit_throw_count=throws,state_predicate_count=s,call_predicate_count=d,switch_case_count=cases,max_switch_case_count=direct['max_cases'],direct_max_nesting_depth=max_depth,inclusive_max_nesting_depth=inclusive['depth'],nested_callable_count=inclusive['nested'],nested_predicate_count=len(inclusive['predicates'])-count,inclusive_predicate_count=len(inclusive['predicates']),inclusive_switch_case_count=inclusive['cases'],analysis_status='ok',parse_mode=mode,analysis_method='tree_sitter_intraprocedural_may_dependence',metric_version=VERSION)

def language(path,override):
    if override: return override
    for part in reversed(path.parts):
        if part in LANGS: return part
        if part=='javascript': return 'js'
    raise ValueError(f'Cannot infer language for {path}; use --language')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',required=True,type=Path,help='Dataset directory or one JSON file')
    p.add_argument('--output',required=True,type=Path,help='New output directory (never overwrite source)')
    p.add_argument('--language',choices=sorted(LANGS),help='Override language inference')
    args=p.parse_args(); inp=args.input.resolve(); out=args.output.resolve()
    if not inp.exists(): p.error('Input not found')
    if out==inp or (inp.is_dir() and inp in out.parents): p.error('Output must be outside input tree')
    if out.exists() and any(out.iterdir()): p.error('Output directory must be empty')
    paths=sorted(inp.rglob('*.json')) if inp.is_dir() else [inp]
    # Fail immediately for missing dependencies, not 301 silent null rows.
    try:
        for l in ([args.language] if args.language else sorted(LANGS)): parser(l)
    except (ImportError,TypeError,AttributeError) as e: p.error(f'Parser dependency error: {e}')
    out.mkdir(parents=True,exist_ok=True); rows=[]; errors=[]; skipped=[]
    for path in paths:
        if path.name=='java.json': continue  # Skip the language metadata file.
        if path.name=='javascript.json': continue  # Skip the language metadata file.
        if path.name=='python.json': continue  # Skip the language metadata file.
        rel=path.relative_to(inp) if inp.is_dir() else Path(path.name)
        data=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data,list) or not data or not all(isinstance(x,dict) and 'code' in x for x in data):
            skipped.append(str(rel)); continue
        lang=language(path,args.language)
        for i,rec in enumerate(data):
            try: m=compute(rec,lang)
            except Exception as e:
                m={k:None for k in METRICS}; m.update(analysis_status='error',analysis_error=f'{type(e).__name__}: {e}',metric_version=VERSION)
                errors.append({'file':str(rel),'index':i,'name':rec.get('name'),'error':m['analysis_error']})
            rec['testing_complexity_metrics']=m
            rows.append({'language':lang,'project':path.stem,'dataset_file':str(rel),'record_index':i,**{k:rec.get(k) for k in ['name','src_file','start_line','end_line','method_key','full_class_name','loc','complexity','outgoing_degree','project_outgoing_degree','loose_project_outgoing_degree']},**m})
        dest=out/rel; dest.parent.mkdir(parents=True,exist_ok=True); dest.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if not rows: p.error('No function records found')
    headers=list(dict.fromkeys(k for row in rows for k in row))
    with (out/'function_metrics.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=headers); w.writeheader(); w.writerows(rows)
    summary={'metric_version':VERSION,'total':len(rows),'ok':len(rows)-len(errors),'errors':len(errors),'by_language':{},'skipped_files':skipped}
    for l in sorted({r['language'] for r in rows}):
        group=[r for r in rows if r['language']==l]; summary['by_language'][l]={'total':len(group),'status':dict(Counter(r['analysis_status'] for r in group)),'metrics':{k:{'valid':len(v),'mean':sum(v)/len(v) if v else None,'max':max(v) if v else None} for k in METRICS for v in [[r[k] for r in group if r.get(k) is not None]]}}
    for name,obj in [('metrics_summary.json',summary),('analysis_errors.json',errors)]: (out/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2)); return 2 if errors else 0

if __name__=='__main__': sys.exit(main())
