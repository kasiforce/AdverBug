"""Python target extraction using Tree-sitter for discovery, metadata and all structural metrics."""
import argparse
import json
import os
import re
import textwrap
import time

from collections import Counter, defaultdict
from pathlib import Path

from selection_policy import classify_module, infer_source_roots, path_decision, read_module
from lloc import compute_lloc, LLOC_VERSION

from extrac_function import (build_repository_index, resolve_project_callee_metrics,
                              match_target, build_context_for_target, walk)

try:
    from inclusive_metrics import compute_cc, CC_VERSION, STRUCTURAL_VERSION, walk_scope
except ImportError:
    from .inclusive_metrics import compute_cc, CC_VERSION, STRUCTURAL_VERSION, walk_scope

from benchmark_sampling import DEFAULT_MIN_LLOC, RANK_METRICS, rank_and_sample

IGNORED_DIRS = {'__pycache__', 'venv', 'env', 'virtualenv', 'envs', 'build', 'dist',
                'node_modules', 'vendor', 'target', 'doc', 'docs', 'example', 'examples',
                'coverage', 'script', 'scripts', 'benchmark', 'benchmarks', 'demos',
                'site-packages', 'tools', 'build_tools', 'maint_tools'}
TEST_DIRS = {'test', 'tests', '__tests__', 'testing', 'testdata', 'testfixtures', 'test_fixtures'}
TEST_FILE_PATTERNS = [re.compile(p, re.I) for p in
                      (r'^test_.*\.py$', r'.*_test\.py$', r'^conftest\.py$', r'^test\.py$')]
FANOUT_FIELDS = ('resolved_project_callee_count', 'loose_project_outgoing_degree',
                 'broad_project_outgoing_degree', 'unresolved_project_candidate_call_sites',
                 'unresolved_supported_target_count', 'unresolved_name_only_target_count',
                 'legacy_like_project_outgoing_degree', 'fanout_metric_version')
def discover_python_files(project_root, include_tests=False, source_roots=()):
    """Root and src layouts supported; explicit roots restrict targets, not test discovery."""
    root = Path(project_root).resolve()
    if not root.is_dir():
        raise ValueError(f'Not a directory: {root}')
    roots = tuple((root / p).resolve() for p in source_roots)
    for p in roots:
        if not p.is_dir() or not p.is_relative_to(root):
            raise ValueError(f'Invalid source root: {p}')
    result = []
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and
                         not d.lower().endswith('.egg-info') and d.lower() not in IGNORED_DIRS
                         and (include_tests or d.lower() not in TEST_DIRS))
        for filename in sorted(files):
            path = Path(current) / filename
            if path.suffix != '.py' or path.is_symlink() or filename.startswith('.'):
                continue
            rel = path.relative_to(root)
            test = (any(p.lower() in TEST_DIRS for p in rel.parts[:-1]) or
                    any(p.match(filename) for p in TEST_FILE_PATTERNS))
            if filename in {'setup.py', 'noxfile.py', 'fabfile.py'} and len(rel.parts) == 1:
                continue
            if test:
                if include_tests:
                    result.append(str(path))
            elif not roots or any(path.is_relative_to(p) for p in roots):
                result.append(str(path))
    return sorted(set(result))


def gen_test_file_path(project_root, file_path, function_name=None):
    rel = Path(os.path.relpath(file_path, project_root)) if Path(file_path).is_absolute() else Path(file_path)
    base = rel.parent / ('Test' + rel.stem) / ('test_' + function_name + '.py') if function_name else rel.parent / ('test_' + rel.stem + '.py')
    if base.parts[0] == 'src':
        return Path('test', *base.parts[1:]).as_posix()
    return (Path('tests') / base).as_posix()


try:
    from python_tree_metrics import structural_metrics, suite, unwrap
except ImportError:
    from .python_tree_metrics import structural_metrics, suite, unwrap


def text(node):
    return node.text.decode('utf-8') if node is not None else ''


def field(node, name):
    return node.child_by_field_name(name) if node is not None else None


def children(node):
    return [c for c in node.named_children if c.type != 'comment'] if node is not None else []


def definition(node):
    if node.type == 'decorated_definition':
        return field(node, 'definition') or next((c for c in children(node) if c.type in {'function_definition', 'class_definition'}), None)
    return node


def wrapper(node):
    parent = node.parent
    return parent if parent is not None and parent.type == 'decorated_definition' else node


def first_line(node):
    return wrapper(node).start_point[0] + 1


def function_code(node, lines):
    # Preserve indentation, decorators and exact end of the definition.
    w = wrapper(node)
    indent = lines[w.start_point[0]].encode('utf-8')[:w.start_point[1]].decode('utf-8')
    return textwrap.dedent(indent + text(w)).rstrip()


def decorators(node):
    return [re.sub(r'\s+', '', text(field(expr, 'function') if expr.type == 'call' else expr))
            for d in children(wrapper(node)) if d.type == 'decorator'
            for expr in children(d)[:1]]


def body_statements(node):
    from_python = field(node, 'body')
    return suite(from_python, True) if from_python is not None else []


def meaningful_body(node):
    def placeholder(stmt):
        if stmt.type == 'pass_statement':
            return True
        if stmt.type == 'expression_statement':
            parts = children(stmt)
            return len(parts) == 1 and unwrap(parts[0]).type == 'ellipsis'
        if stmt.type == 'raise_statement':
            parts = children(stmt)
            if not parts:
                return False
            exc = unwrap(parts[0])
            exc = field(exc, 'function') if exc.type == 'call' else exc
            return exc is not None and exc.type == 'identifier' and text(exc) == 'NotImplementedError'
        return False
    return any(not placeholder(stmt) for stmt in body_statements(node))


def parameter_info(node):
    params = children(field(node, 'parameters'))
    names, positional = [], []
    variadic = False
    keyword_only = False
    for param in params:
        k = param.type
        if k in {'positional_separator', 'keyword_separator'}:
            if k == 'keyword_separator': keyword_only = True
            continue
        target = param if k == 'identifier' else field(param, 'name')
        if target is None:
            target = next((c for c in children(param) if c.type in {'identifier', 'list_splat_pattern', 'dictionary_splat_pattern'}), None)
        splat = k in {'list_splat_pattern', 'dictionary_splat_pattern'} or (target is not None and target.type in {'list_splat_pattern', 'dictionary_splat_pattern'})
        if splat:
            variadic = True
            keyword_only = True
            target = next((c for c in children(target if target is not None and target.type != 'identifier' else param) if c.type == 'identifier'), target)
        if target is None or target.type != 'identifier':
            raise ValueError('Unsupported Python parameter: ' + text(param))
        name = text(target)
        names.append(name)
        if not keyword_only and not splat: positional.append(name)
    return names, positional, variadic


def attribute_of(node, owner):
    node = unwrap(node)
    obj = field(node, 'object') if node is not None and node.type == 'attribute' else None
    return obj is not None and obj.type == 'identifier' and text(obj) == owner


def simple_accessor(node):
    body = body_statements(node)
    if len(body) != 1:
        return False
    names, args, _ = parameter_info(node)
    if not args:
        return False
    stmt = body[0]
    if stmt.type == 'return_statement':
        parts = children(stmt)
        return len(parts) == 1 and attribute_of(parts[0], args[0])
    parts = children(stmt)
    assign = stmt if stmt.type == 'assignment' else (parts[0] if stmt.type == 'expression_statement' and len(parts) == 1 else None)
    if assign is not None and assign.type == 'assignment':
        value = unwrap(field(assign, 'right'))
        return (field(assign, 'type') is None and attribute_of(field(assign, 'left'), args[0])
                and value is not None and value.type == 'identifier' and text(value) in names[1:])
    return False


def walk_body(function):
    stack = list(reversed(children(field(function, 'body'))))
    while stack:
        node = stack.pop()
        if node.type in {'function_definition', 'class_definition', 'lambda', 'decorated_definition'}:
            continue
        yield node
        stack.extend(reversed(children(node)))


def assignment_targets(node):
    # Chained assignments have a nested assignment as their RHS.
    while node is not None and node.type in {'assignment', 'augmented_assignment'}:
        yield field(node, 'left')
        node = field(node, 'right')


def class_metadata(owners, lines):
    cls = owners[-1]
    members = [definition(n) for n in children(field(cls, 'body'))]
    ctors = [n for n in members if n is not None and n.type == 'function_definition' and text(field(n, 'name')) == '__init__']
    fields = []
    for ctor in ctors:
        for n in walk_body(ctor):
            for expr in (children(n) if n.type == 'expression_statement' else [n]):
                if any(attribute_of(t, 'self') for t in assignment_targets(expr)):
                    fields.append(text(expr))
    variables = [text(expr) for n in children(field(cls, 'body'))
                 for expr in (children(n) if n.type == 'expression_statement' else [n])
                 if expr.type == 'assignment']
    hierarchy = [text(field(c, 'name')) for c in owners]
    return dict(class_name=hierarchy[-1], full_class_name='.'.join(hierarchy), class_hierarchy=hierarchy,
                class_constructor=[function_code(n, lines) for n in ctors],
                class_fields=list(dict.fromkeys(fields)), class_variables=variables)


def assign_unique_test_paths(records):
    groups = defaultdict(list)
    for m in records:
        groups[m['test_file']].append(m)
    used = set()
    for path, group in sorted(groups.items()):
        for m in sorted(group, key=lambda x: (x['src_file'], x['start_line'], x['name'])):
            p = Path(path)
            proposed = p.with_name(f'{p.stem}_L{m["start_line"]}{p.suffix}').as_posix() if len(group) > 1 else path
            i = 2
            while proposed in used:
                proposed = p.with_name(f'{p.stem}_L{m["start_line"]}_{i}{p.suffix}').as_posix()
                i += 1
            m['test_file'] = proposed
            used.add(proposed)


class EnhancedPythonFocalExtractor:
    def __init__(self, project_root, file_list=None, output_file=None,
                 samples_per_tier=10, random_seed=42, include_context=True, source_roots=(), min_lloc=DEFAULT_MIN_LLOC):
        self.project_root = str(Path(project_root).resolve())
        if source_roots:
            roots, self.root_strategy = source_roots, 'explicit'
        else:
            roots, self.root_strategy, _ = infer_source_roots(self.project_root)
            if not roots:
                raise ValueError('Cannot identify Python package roots. Specify --source-root (use . for a flat project).')
        self.source_roots = tuple(roots)
        self.files = discover_python_files(self.project_root, source_roots=self.source_roots)
        if file_list is not None:
            requested = {(Path(self.project_root) / path).resolve() for path in file_list}
            self.files = [path for path in self.files if Path(path) in requested]
        self.output_file = output_file
        self.min_lloc = min_lloc
        self.samples_per_tier = samples_per_tier
        self.seed = random_seed
        self.include_context = include_context
        if min_lloc < 0 or samples_per_tier < 1:
            raise ValueError('min-lloc must be nonnegative; samples-per-tier must be positive')
        self.repository_index = None
        self.metric_stats = Counter()
        self.parse_errors, self.call_metric_errors, self.context_errors, self.metric_errors = [], [], [], []

    def _extract_file(self, file_path, source, root):
        lines = source.splitlines(keepends=True)
        imports = list(dict.fromkeys(text(n) for n in walk(root) if n.type in {'import_statement', 'import_from_statement', 'future_import_statement'}))
        rel = Path(file_path).resolve().relative_to(Path(self.project_root)).as_posix()
        records = []
        metadata_cache = {}
        def visit(node, owners=()):
            node = definition(node)
            if node is None: return
            if node.type == 'class_definition':
                name = text(field(node, 'name'))
                if name.startswith('_') or any(d.split('.')[-1] == 'deprecated' for d in decorators(node)):
                    return
                for child in children(field(node, 'body')):
                    visit(child, owners + (node,))
                return
            if node.type == 'function_definition':
                name = text(field(node, 'name'))
                if name.startswith(('_', 'test_')) or not meaningful_body(node): return
                if any(d.split('.')[-1] in {'abstractmethod', 'abstractclassmethod', 'abstractstaticmethod', 'abstractproperty', 'overload', 'deprecated'} for d in decorators(node)):
                    return
                try:
                    if simple_accessor(node): return
                    lloc = compute_lloc(node, 'python')
                    if lloc < self.min_lloc: return
                    cc = compute_cc(node, 'python')
                    mnd, bpc = structural_metrics(node)
                    names, _, variadic = parameter_info(node)
                    callees = {text(field(n, 'function')).strip() for n in walk_scope(node, 'python')
                               if n.type == 'call' and field(n, 'function') is not None}
                    metric_source = 'tree_sitter_inclusive'
                    record = {'project_root':self.project_root,'name':name,'src_file':rel,
                              'test_file':gen_test_file_path(self.project_root, rel, name),
                              'code':function_code(node, lines),'is_async':any(c.type == 'async' for c in node.children),
                              'type':'method' if owners else 'function','lloc':lloc,'lloc_metric_version':LLOC_VERSION,'complexity':cc,
                              'complexity_metrics_source':metric_source,'cc_metric_version':CC_VERSION,'structural_metric_version':STRUCTURAL_VERSION,'mnd':mnd,'max_bpc':bpc,
                              'outgoing_degree':len(callees),'unique_callee_count':len(callees),
                              'param_count':len(names),'has_variadic_params':variadic,'start_line':first_line(node),
                              'end_line':node.end_point[0]+1,'imports':imports}
                    if owners:
                        key = tuple(c.start_byte for c in owners)
                        if key not in metadata_cache: metadata_cache[key] = class_metadata(owners, lines)
                        record.update(metadata_cache[key])
                    self.metric_stats[metric_source] += 1
                    records.append(record)
                except Exception as exc:
                    self.metric_errors.append({'file':rel,'name':name,'start_line':first_line(node),'error':str(exc)})
                return  # nested functions are not independent targets
            for child in children(node):
                visit(child, owners)
        visit(root)
        return records

    def extract_and_select_functions(self):
        started = time.monotonic()
        self.metric_stats.clear()
        for errors in (self.parse_errors,self.call_metric_errors,self.context_errors,self.metric_errors):
            errors.clear()
        self.repository_index = None
        candidates = []
        source_exclusions = []
        for path in self.files:
            try:
                decision = path_decision(self.project_root, path, self.source_roots)
                if decision['eligible']:
                    source, module = read_module(path)
                    classify_module(module, decision)
                if not decision['eligible']:
                    source_exclusions.append(decision)
                    continue
                candidates.extend(self._extract_file(path, source, module))
            except (OSError, UnicodeError, SyntaxError, ValueError) as exc:
                self.parse_errors.append({'file':str(path),'error':str(exc)})
        print(f'[候选] {len(candidates)} 个；耗时 {time.monotonic()-started:.2f}s',flush=True)
        valid = []
        root = Path(self.project_root)
        if candidates:
            production = {Path(p).resolve().relative_to(root).as_posix() for p in self.files}
            indexed = set(production)
            if self.include_context:
                indexed.update(Path(p).resolve().relative_to(root).as_posix() for p in discover_python_files(root,True,self.source_roots))
            self.repository_index = build_repository_index(root,allowed_files=sorted(indexed))
            self.repository_index['production_function_ids'] = {f.id for f in self.repository_index['functions'] if f.path in production and not f.is_test}
            for i,m in enumerate(candidates,1):
                try:
                    metrics = resolve_project_callee_metrics(m,self.repository_index)
                    m.update({k:metrics[k] for k in FANOUT_FIELDS})
                    m['project_outgoing_degree'] = metrics['resolved_project_callee_count']
                    m['call_metrics_status'] = 'ok'
                    valid.append(m)
                except Exception as exc:
                    self.call_metric_errors.append({'file':m['src_file'],'name':m['name'],'start_line':m['start_line'],'error':str(exc)})
                if i % 250 == 0:
                    print(f'[调用解析] {i}/{len(candidates)}',flush=True)
        selected, tiers = rank_and_sample(valid,self.samples_per_tier,self.seed)
        assign_unique_test_paths(valid)
        excluded = {'code','imports','class_constructor','class_fields','class_variables'}
        audit = [{k:v for k,v in m.items() if k not in excluded} for m in valid]
        if self.include_context:
            for m in selected:
                try:
                    ctx = build_context_for_target(match_target(m,self.repository_index),self.repository_index)
                    for key in ('direct_callers','dependencies','related_tests','related_types','class_context'):
                        m[key] = ctx[key]
                    m['context_status'] = 'ok'
                except Exception as exc:
                    m['context_status'] = 'error'
                    m['context_error'] = str(exc)
                    self.context_errors.append({'file':m['src_file'],'name':m['name'],'error':str(exc)})
        diagnostics = {'candidate_count':len(candidates),'scored_count':len(valid),'seed':self.seed,
                       'tier_sizes':{k:len(v) for k,v in tiers.items()},'selected_sizes':{k:sum(m['complexity_tier']==k for m in selected) for k in tiers},
                       'min_lloc':self.min_lloc,'lloc_metric_version':LLOC_VERSION,'cc_metric_version':CC_VERSION,'structural_metric_version':STRUCTURAL_VERSION,'metric_stats':dict(self.metric_stats),'metric_errors':self.metric_errors,'parse_errors':self.parse_errors,
                       'call_metric_errors':self.call_metric_errors,'context_errors':self.context_errors,
                       'production_file_count':len(self.files),'source_policy':self.root_strategy,'source_exclusions':source_exclusions,
                       'extraction_backend':'tree_sitter_only','source_roots':list(self.source_roots),'context_enabled':self.include_context,
                       'index_skipped':(self.repository_index or {}).get('skipped',[]),'elapsed_seconds':time.monotonic()-started}
        if self.output_file:
            path = Path(self.output_file)
            path.parent.mkdir(parents=True,exist_ok=True)
            for dest,data in ((path,selected),(path.with_suffix('.candidates.json'),audit),(path.with_suffix('.diagnostics.json'),diagnostics)):
                dest.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
        print(f'[分层] {diagnostics["tier_sizes"]}；抽样 {len(selected)}；总耗时 {diagnostics["elapsed_seconds"]:.2f}s',flush=True)
        return selected


def main():
    parser=argparse.ArgumentParser(description='Python 四指标百分位评分及三分位抽样')
    parser.add_argument('--project-root',required=True)
    parser.add_argument('--output',default='selected_functions.json')
    parser.add_argument('--min-lloc',type=int,default=DEFAULT_MIN_LLOC,help='Minimum logical statements (default: %(default)s); 0 disables this filter')
    parser.add_argument('--samples-per-tier',type=int,default=10)
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--source-root',action='append',default=[],help='Optional production directory relative to project root; repeatable')
    parser.add_argument('--no-context',action='store_true')
    args=parser.parse_args()
    EnhancedPythonFocalExtractor(args.project_root,output_file=args.output,
                                 samples_per_tier=args.samples_per_tier,random_seed=args.seed,
                                 include_context=not args.no_context,source_roots=args.source_root,min_lloc=args.min_lloc).extract_and_select_functions()

if __name__=='__main__':
    main()
