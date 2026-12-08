"""Run from the repository root with python eval_results/benchmark_difficulty_analysis/paired_old/analyze.py."""
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from statistics import mean, median

OUT = Path(__file__).parent
BASE = Path('eval_results')
DATA = Path('dataset/loc_ge_100_out_3_loose')
QWEN = {'java': '20261125', 'js': '20261201', 'python': '20261130'}
MODELS = ('deepseek', 'qwen', 'luna')
METRICS = ('complexity', 'project_outgoing_degree', 'loose_project_outgoing_degree')
LEVELS = ('low', 'middle', 'high')


def read(path):
    return json.loads(Path(path).read_bytes())


def save(name, rows):
    with (OUT / (name + '.csv')).open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def key(r):
    return (Path(r['project_root']).name, r['src_file'], r['start_line'], r['name'])


def digest(r):
    return hashlib.sha256(r['code'].strip().encode()).hexdigest()


def trajectory_costs(path):
    costs = {}
    for ident, item in read(path).items():
        usages = []
        for msg in item['messages']:
            usage = msg.get('extra', {}).get('response', {}).get('usage')
            if usage:
                usages.append(usage)
        cost = 0
        for u in usages:
            cached = (u.get('prompt_tokens_details') or {}).get('cached_tokens', 0) or 0
            cost += ((u['prompt_tokens'] - cached) * .8 + cached * .1 + u['completion_tokens'] * 2.7) / 1e6
        costs[ident] = (cost if usages else None, len(usages))
    return costs


def paths(lang, model):
    if model == 'deepseek' and lang != 'python':
        root = BASE / lang
        if lang == 'java':
            root /= 'loc_ge_100'
        for project in read(root / 'final_summary.json')['projects']:
            directory = root / project
            if project == 'twelvemonkeys':
                directory = root / 'twelvemonkeys_source_supplement_20261118/original_directory_backup'
            yield directory / 'evaluated_results.json'
        return
    run = {'qwen': 'qwen3_8_flash_source_only_' + QWEN[lang],
           'luna': 'agicto_gpt-6-luna_source_only_original',
           'deepseek': 'deepseek_v4_1_flash_source_only_20261130'}[model]
    yield from sorted((BASE / lang / run / 'original').glob('*/evaluated_results.json'))


def replays(lang):
    root = BASE / lang / 'agicto_gpt-6-luna_source_only_original'
    updates = {}
    if lang == 'js':
        path = root / 'agent_config_replay/results.json'
        for item in read(path):
            updates[key(item['item'])] = (item['evaluation'], path)
    if lang == 'java':
        directory = root / 'zero_coverage_reevaluation'
        for item in read(directory / 'results.json'):
            if item['instance_id'] in ('0003_create_3ce2344314', '0000_main_85a67ec573'):
                path = directory / item['file']
                updates[key(read(path)['input'])] = (item['evaluation'], path)
    return updates


def mid(values):
    values = [v for v in values if v is not None]
    return round(median(values), 4) if values else None


def analyze(lang, cost_cache):
    tasks = {}
    for p in sorted((DATA / lang).glob('*.json')):
        if p.stem.endswith('_specification') or p.stem == 'llmgen_js_menace-classic':
            continue
        for r in read(p):
            k = key(r)
            assert k not in tasks
            tasks[k] = (digest(r), {col: r[col] for col in ('loc', *METRICS)})
    models = defaultdict(dict)
    updates = replays(lang)
    audit = []
    for model in MODELS:
        seen = matched = 0
        for path in paths(lang, model):
            for r in read(path):
                seen += 1
                k = key(r)
                if k not in tasks or tasks[k][0] != digest(r):
                    assert model == 'deepseek' and lang != 'python', (lang, model, k)
                    continue
                assert model not in models[k], (lang, model, k)
                matched += 1
                e, ep = updates.get(k, (r['evaluation'], path)) if model == 'luna' else (r['evaluation'], path)
                cov = (e.get('coverage') or {}).get('target_function') or {}
                m = r.get('mini_swe_agent') or {}
                ntests = e.get('test_summary') or {}
                ran = (ntests.get('total') or 0) > (ntests.get('skipped') or 0)
                cost = m.get('model_cost')
                cny = cost * 6.6527 if cost is not None and model == 'luna' else None
                calls = None
                if model == 'qwen' and m.get('trajectory') and Path(m['trajectory']).is_file():
                    tr = m['trajectory']
                    if tr not in cost_cache:
                        cost_cache[tr] = trajectory_costs(tr)
                    cny, calls = cost_cache[tr].get(m['instance_id'], (None, None))
                v = dict(language=lang, project=k[0], src=k[1], start=k[2], name=k[3], model=model,
                         **tasks[k][1], sha256=tasks[k][0], image=m.get('image'), evaluation_id=e['instance_id'],
                         compiled=e.get('compile_pass'), ran=ran, passed=e.get('test_pass'),
                         failure_stage=e.get('failure_stage'), generation_status=m.get('exit_status'),
                         tests=ntests.get('total'), errors=ntests.get('errors'), failures=ntests.get('failures'),
                         ran_zero_reported_errors=ran and ntests.get('errors') == 0,
                         failure_message=e.get('failure_message'),
                         generation_s=m.get('time_seconds'), evaluation_s=e.get('duration_seconds'),
                         recorded_cost_usd=cost if model != 'qwen' else None, estimated_cost_cny=cny,
                         priced_calls=calls, api_calls=m.get('api_calls'), result=str(path), effective_result=str(ep))
                for metric in ('line', 'branch'):
                    count = cov.get(metric) or {}
                    v[metric + '_total'] = count.get('total')
                    v[metric + '_covered'] = count.get('covered')
                models[k][model] = v
        audit.append(dict(language=lang, model=model, records_in_batch=seen,
                          exact_matches=matched, assigned_in_reference=len(tasks)))
        if lang == 'python' or model != 'deepseek':
            assert matched == len(tasks), (lang, model, matched)
    for k, ms in models.items():
        for v in ms.values():
            for metric in ('line', 'branch'):
                measured = v[metric + '_total']
                totals = {r[metric + '_total'] for m, r in ms.items()
                          if m in ('qwen', 'luna') and r[metric + '_total']}
                if len(totals) > 1:
                    # Keep a measured denominator specific to each run.
                    assert measured is not None, (k, totals)
                total = measured if measured is not None else next(iter(totals), None)
                if total is None and lang == 'java' and 'ChunkedStreamSourceConduit.java' in k[1] and k[3] == 'read':
                    total = {'line': 72, 'branch': 44}[metric]
                covered = v[metric + '_covered']
                usable = bool(v['passed'] and v['ran'])
                rate = 100 * covered / total if measured and covered is not None else None
                effective = rate if usable else (0 if total else None)
                v[metric + '_denom'] = total
                v[metric + '_observed_pct'] = rate
                v[metric + '_effective_pct'] = effective
    summaries, pairs = [], []
    for field in ('all', *METRICS):
        groups = {'all': list(tasks)}
        if field != 'all':
            vals = sorted(t[1][field] for t in tasks.values())
            q1, q2 = (vals[math.ceil(len(vals)*p/3)-1] for p in (1, 2))
            groups = defaultdict(list)
            for k, (_, t) in tasks.items():
                groups[LEVELS[int(t[field] > q1) + int(t[field] > q2)]].append(k)
        for group, keys in groups.items():
            bounds = [tasks[k][1][field] for k in keys] if field != 'all' else []
            project, count = Counter(k[0] for k in keys).most_common(1)[0]
            base = dict(language=lang, metric=field, group=group, low=min(bounds, default=None),
                        high=max(bounds, default=None), targets=len(keys), largest_project=project,
                        largest_project_n=count, median_loc=mid(tasks[k][1]['loc'] for k in keys))
            for model in MODELS:
                vs = [models[k][model] for k in keys if model in models[k]]
                usable = [v for v in vs if v['passed'] and v['ran']]
                summaries.append(dict(**base, model=model, matched=len(vs), compiled=sum(bool(v['compiled']) for v in vs),
                                      ran=sum(v['ran'] for v in vs), passed=len(usable),
                                      measured_passed=sum(v['branch_observed_pct'] is not None for v in usable),
                                      median_passed_branch_pct=mid(v['branch_observed_pct'] for v in usable),
                                      macro_passed_branch_pct=avg(v['branch_observed_pct'] for v in usable),
                                      pass_fraction=len(usable)/len(vs) if vs else None,
                                      effective_n=sum(v['branch_effective_pct'] is not None for v in vs),
                                      median_effective_branch_pct=mid(v['branch_effective_pct'] for v in vs),
                                      macro_effective_branch_pct=avg(v['branch_effective_pct'] for v in vs),
                                      median_generation_s=mid(v['generation_s'] for v in vs),
                                      median_evaluation_s=mid(v['evaluation_s'] for v in vs)))
            for a,b in combinations(MODELS, 2):
                paired = [(models[k][a], models[k][b]) for k in keys if a in models[k] and b in models[k]]
                same = [(x,y) for x,y in paired if x['branch_denom'] and x['branch_denom']==y['branch_denom']]
                for mode in ('effective','both_passed'):
                    selected = same if mode=='effective' else [(x,y) for x,y in same if x['passed'] and y['passed'] and x['ran'] and y['ran']]
                    diffs = [x['branch_effective_pct']-y['branch_effective_pct'] for x,y in selected
                             if None not in (x['branch_effective_pct'], y['branch_effective_pct'])]
                    pairs.append(dict(**base, first=a, second=b, mode=mode, exact_matches=len(paired),
                                      compared=len(diffs), median_delta_pp=mid(diffs), mean_delta_pp=avg(diffs),
                                      abs_gap_ge20=sum(abs(d)>=20-1e-9 for d in diffs)))
    return [v for ms in models.values() for v in ms.values()], summaries, pairs, audit


def avg(seq):
    values = [v for v in seq if v is not None]
    return round(mean(values), 4) if values else None


if __name__ == '__main__':
    outputs = [[], [], [], []]
    for language in QWEN:
        for bucket, rows in zip(outputs, analyze(language, {})):
            bucket.extend(rows)
    for name, rows in zip(('functions', 'strata', 'pairs', 'batch_audit'), outputs):
        save(name, rows)
