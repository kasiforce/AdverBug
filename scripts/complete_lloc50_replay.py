"""Complete only missing/invalid filters and judges after offline replay."""
import argparse
import json
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from replay_lloc50_saved import ROOT, OUT, LABELS, digest, execute, jobs, read, replay, save
from run_python_lloc50_adverbug import resolve_credentials

sys.path.insert(0, str(ROOT))
from AdverBug import adver_dual_js as js, adver_dual_py as py
from AdverBug.llm_config import dual_model_config
from AdverBug.repair_guard import js_repair_kind, repair_violation

MODELS = dict(model_a='gpt-5-nano', model_b='gpt-5.6-luna', judge='gpt-5.6-luna')


def agent(lang, label):
    key, endpoint = resolve_credentials()
    if not key or endpoint.rstrip('/') != 'https://api.agicto.cn/v1':
        raise RuntimeError('Agicto credentials missing')
    config = dual_model_config(MODELS[label], api_key=key, api_endpoint=endpoint)
    if label == 'judge':
        return (js.JavaScriptSemanticJudge if lang == 'javascript' else py.PythonSemanticJudge)(config)
    cls = js.JavaScriptFilterAgent if lang == 'javascript' else py.PythonFilterAgent
    return cls(config, temperature=0.2)


def cached(path, fn):
    if not path.exists():
        save(path, fn())
    return read(path)


def complete(key, job, record, *, tests_only=False):
    folder = OUT / key / 'incremental'
    folder.mkdir(parents=True, exist_ok=True)
    entry, code, lang = job['entry'], job['code'], job['language']
    suites, runs = job['suites'].copy(), record['results'].copy()
    for label, pair in runs.items():
        if 'prepared_tests' in pair:
            suites[label] = pair['prepared_tests']
    actions = []
    previous = folder / 'result.json'
    backup = folder / 'result.before_setup_guard.json'
    if previous.exists() and not backup.exists():
        save(backup, read(previous))

    def finish(status, validation=None):
        result = dict(status=status, key=key, actions=actions, suites=suites, results=runs,
                      covered=len(runs) == 2 and all(r['covered'] for r in runs.values()),
                      validation=validation, digest=record['digest'])
        save(folder / 'result.json', result)
        return result

    runtime_used = False
    for label, tests in list(suites.items()):
        pair = runs[label]
        empty_jest = (job.get("js_setup") and all(
            pair.get(version, {}).get("total_cases") == 0
            and "Your test suite must contain at least one test" in pair[version].get("output", "")
            for version in ("original", "buggy")
        ))
        if empty_jest or (js if lang == 'javascript' else py).trivial_test_violation(tests):
            actions.append([label, 'discard_invalid_saved_suite'])
            suites.pop(label)
            runs.pop(label)
    if any(pair['status'] == 'detected' for pair in runs.values()):
        return finish('detected')
    for label in LABELS:
        if label in runs and runs[label]['status'] == 'survived':
            continue
        for step in range(6):
            pair = runs.get(label)
            old = suites.get(label, '')
            if pair and step == 5:
                break
            prefix = folder / f'{label}_{step}'
            kind = 'generate'
            if not pair:
                action = 'generate'
                def request():
                    return agent(lang, label).generate_tests(entry, entry['code'], code)
            else:
                action = 'repair'
                baseline = pair['original']
                if baseline.get('returncode') == -1:
                    return finish('infrastructure_review')
                kind = js_repair_kind(pair['buggy'], baseline) if lang == 'javascript' else 'false_positive'
                if kind == 'runtime':
                    action = 'repair_runtime'
                    runtime_used = True
                def request():
                    if kind == 'runtime':
                        return agent(lang, label).repair_runtime(old, baseline['output'])
                    if kind == 'load':
                        feedback = pair['buggy']['output']
                        if job.get('js_setup'):
                            path = pair.get('test_file', entry['test_file'])
                            target = js.relative_import(entry['src_file'], path)
                            feedback = (f"Jest test file: {path}. Import target via {target!r}. "
                                        "Use Jest, not node:test. In ESM import {jest} from '@jest/globals'. "
                                        "Do not substitute the implementation or mock the target.\n" + feedback)
                        return agent(lang, label).fix_compile(old, feedback)
                    return agent(lang, label).repair_false_positive(old, baseline['output'])
            if runtime_used:
                prefix = folder / f'runtime_{label}_{step}'
            actions.append([label, action, MODELS[label]])
            tests = cached(prefix.with_suffix('.json'), request)
            if not tests or tests.strip() == old.strip():
                break
            if old and kind != 'load' and repair_violation(lang, old, tests, runtime=kind == 'runtime'):
                return finish('protected_test_change')
            if (js if lang == 'javascript' else py).trivial_test_violation(tests):
                return finish('invalid_suite')
            suites[label] = tests
            def rerun():
                return execute(dict(job, suites={label: tests}), prefix.with_suffix('.log'))[label]
            runs[label] = cached(prefix.with_suffix('.run.json'), rerun)
            suites[label] = runs[label].get('prepared_tests', tests)
            if runs[label]['status'] == 'detected':
                return finish('detected')
            if runs[label]['status'] == 'survived':
                break
        if label not in runs or runs[label]['status'] != 'survived':
            return finish('unresolved_suite')
    if tests_only:
        return finish('needs_judge')
    validation = job['validation']
    if not validation:
        actions.append(['judge', 'validate', MODELS['judge']])
        judge_file = 'runtime_judge.json' if runtime_used else 'judge.json'
        validation = cached(folder / judge_file, lambda: agent(lang, 'judge').validate(
            entry, entry['code'], code, '\n\n'.join(suites[k] for k in LABELS)))
    return finish('confirmed' if validation.get('is_valid_bug') else 'judge_rejected', validation)


def process_group(group):
    name, candidates = group
    dest = OUT / name / 'decision.json'
    if dest.exists():
        previous = read(dest)
        if previous['status'] == 'confirmed':
            return
        if not name.startswith('javascript/') or 'protected_test_change' not in previous['outcomes'].values():
            return
        backup = dest.with_name('decision.before_setup_guard.json')
        if not backup.exists():
            save(backup, previous)
    try:
        order = ['confirmed', 'needs_judge', 'missing_suite', 'repair', 'detected']
        ranked = sorted(candidates, key=lambda item: order.index(item[2]['status']))
        outcomes = {}
        for key, job, record in ranked:
            result = complete(key, job, record)
            outcomes[key] = result['status']
            if result['status'] == 'confirmed':
                final = dict(job['entry'], buggy_code=[job['code']], bug_summary=job['summary'],
                             tests=[result['suites'][k] for k in LABELS], status='accepted',
                             validation_result=result['validation'], replay_key=key,
                             filter_results=result['results'], covered=result['covered'])
                save(dest.parent / 'final_results.json', [final])
                save(dest, dict(status='confirmed', key=key, covered=result['covered'], outcomes=outcomes))
                print(name, 'confirmed', result['covered'], flush=True)
                return
        save(dest.parent / 'final_results.json', [])
        save(dest, dict(status='not_confirmed', outcomes=outcomes, setup_guard_checked=True))
        print(name, 'not_confirmed', flush=True)
    except Exception as exc:
        print(name, 'ERROR', type(exc).__name__, flush=True)


def inventory(items):
    groups = defaultdict(list)
    counts = defaultdict(Counter)
    pending = []
    for key, job in items:
        path = OUT / key / 'replay.json'
        r = read(path) if path.exists() else {}
        if r.get('digest') != digest(job):
            pending.append(key)
            counts[job['language']]['pending'] += 1
            continue
        counts[job['language']][r['status']] += 1
        groups[key.rsplit('/', 1)[0]].append((key, job, r))
    decisions = defaultdict(Counter)
    for name in groups:
        path = OUT / name / 'decision.json'
        if path.exists():
            d = read(path)
            stats = decisions[name.split('/')[0]]
            stats[d['status']] += 1
            if d.get('covered'):
                stats['confirmed_with_coverage'] += 1
    status = dict(attempts=counts, entries=decisions, pending=pending)
    save(OUT / 'progress.json', status)
    print(json.dumps(dict(attempts=counts, entries=decisions)), flush=True)
    return groups, pending


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--js-setup', action='store_true')
    parser.add_argument('--run', action='store_true')
    options = parser.parse_args()
    if options.js_setup:
        import replay_lloc50_saved
        OUT = replay_lloc50_saved.OUT = OUT.with_name('replay_js_setup')
    items = list(jobs(options.js_setup))
    while True:
        groups, pending = inventory(items)
        if not options.run:
            sys.exit(0)
        if not pending:
            break
        sessions = subprocess.run(['tmux', 'list-sessions', '-F', '#S'], capture_output=True, text=True)
        if not {'adver-replay-1217', 'adver-replay-retry-1217'}.intersection(sessions.stdout.splitlines()):
            with ThreadPoolExecutor(4) as pool:
                list(pool.map(replay, [item for item in items if item[0] in pending]))
            groups, pending = inventory(items)
            if pending:
                print('Incomplete entries held for review:', pending, flush=True)
                for key in pending:
                    groups.pop(key.rsplit('/', 1)[0], None)
            break
        time.sleep(60)
    with ThreadPoolExecutor(5) as pool:
        for index, _ in enumerate(pool.map(process_group, groups.items()), 1):
            if index % 10 == 0:
                inventory(items)
        for _ in range(2):
            missing = [(name, group) for name, group in groups.items() if not (OUT / name / 'decision.json').exists()]
            if not missing:
                break
            list(pool.map(process_group, missing))
    inventory(items)
