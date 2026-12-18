"""Replay saved LLOC50 mutations in disposable, network-disabled containers."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'test_results/lloc50_cross_language/replay'
HISTORY = dict(python='python/lloc50_all_20261213', javascript='javascript/lloc50_reviewed_20261216')
LABELS = ('model_a', 'model_b')


def read(path):
    return json.loads(path.read_text())


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    tmp.replace(path)


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def jobs(js_setup=False):
    """Keep setup replays distinct from the published historical decisions."""
    for lang, history in HISTORY.items():
        if js_setup and lang != 'javascript':
            continue
        for path in sorted((ROOT / 'test_results/lloc50_cross_language/history' / history).glob('*/entry_*/filter_stats.json')):
            folder = path.parent
            entry, = read(folder / 'input.json')
            stats, = read(path)
            final = read(folder / 'final_results.json')
            project = folder.parent.name
            for attempt in stats['attempts']:
                n = attempt['attempt']
                if attempt['outcome'] == 'accepted':
                    row, = final
                    assert row['code'] == entry['code'] and row['filter_attempts'] == n
                    code, = row['buggy_code']
                    suites = dict(zip(LABELS, row['tests']))
                    validation = row['validation_result']
                elif lang == 'javascript':
                    code = attempt.get('bug_code')
                    suites = {k: attempt[k]['generated_tests'] for k in LABELS
                              if (attempt.get(k, {}).get('generated_tests') or '').strip()}
                    validation = None
                else:
                    continue
                if code and suites:
                    key = f'{lang}/{project}/{folder.name}/attempt_{n:02d}'
                    job = dict(language=lang, project=project, entry=entry, code=code,
                                    suites=suites, validation=validation, outcome=attempt['outcome'],
                                    summary=attempt.get('bug_summary') or (final[0].get('bug_summary') if validation else ''))
                    if js_setup:
                        job['js_setup'] = True
                    yield key, job


def worker(job):
    root = Path('/testbed')
    assert Path('/.dockerenv').exists() and not root.is_mount()
    entry = job['entry']
    src = (root / entry['src_file']).resolve()
    assert root in src.parents
    original = src.read_bytes()
    js = job['language'] == 'javascript'
    if js:
        import adver_dual_js as runner
        runner.delete_test_files_in_test_dirs(str(root))
        binary, error = runner.working_jest(root)
        if not binary:
            raise RuntimeError(error)
        assert entry['code'] in src.read_text()
        test = (root / entry['test_file']).resolve()
        assert root in test.parents and test != src
        test.parent.mkdir(parents=True, exist_ok=True)
        uid, gid = int(os.environ['RUN_UID']), int(os.environ['RUN_GID'])
        for item in (src, test.parent):
            os.chown(item, uid, gid)
        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
    else:
        import adver_dual_py as runner
    results = {}
    try:
        patch = runner.patch_function(src, entry, job['code'])
        buggy = src.read_bytes()
        assert buggy != original
        for label, tests in job['suites'].items():
            if not js:
                test = runner.generated_test_path(root, entry, label, 0)
                test.parent.mkdir(parents=True, exist_ok=True)
            pair = results[label] = {}
            if js and job.get('js_setup'):
                prepared, suffix = runner.prepare_suite(root, entry, tests)
                test = (root / entry['test_file']).resolve().with_suffix(suffix)
                if test == src or test.exists() or test.is_symlink():
                    raise ValueError(f'Unsafe generated test destination: {test}')
                if prepared != tests:
                    pair['prepared_tests'] = prepared
                pair['test_file'] = str(test.relative_to(root))
                tests = prepared
            for version, content in [('buggy', buggy), ('original', original)]:
                src.write_bytes(content)
                test.write_text(tests)
                with tempfile.TemporaryDirectory() as tmp:
                    report = Path(tmp) / 'report.json'
                    if js:
                        target = (src, entry.get('callable_start_line') or entry['start_line'])
                        run = runner.run_jest(root, test, binary, 180, report, target)
                    else:
                        import ast
                        import textwrap
                        name = ast.parse(textwrap.dedent(entry['code'])).body[0].name
                        proc = runner.run_pytest(root, test, report, python_executable=sys.executable,
                                                 target=(str(src), name, patch['start_line']))
                        summary = runner.parse_pytest_report(proc.report, str(test.relative_to(root)))
                        run = dict(passed=runner.clean_execution(proc, summary), total_cases=summary.executed,
                                   target_execution=proc.target_execution, returncode=proc.returncode,
                                   output=runner.build_repair_feedback(summary, proc) if not summary.clean else '',
                                   tests=summary.to_dict())
                    pair[version] = run
                assert src.read_bytes() == content and test.read_bytes() == tests.encode()
            pair['status'] = ('invalid_baseline' if not pair['original']['passed'] else
                              'survived' if pair['buggy']['passed'] else 'detected')
            pair['covered'] = all(((pair[v].get('target_execution') or {}).get('calls') or 0) > 0
                                  for v in ['buggy', 'original'])
            test.unlink(missing_ok=True)
    finally:
        src.write_bytes(original)
    return results


def execute(job, log):
    import run_js_lloc50_adverbug as js
    if job['language'] == 'javascript':
        cmd = js.docker(job['project'])
        image = 'adverbug-js-' + js.IMAGES[job['project']]
    else:
        cmd = ['docker', 'run', '--rm', '--entrypoint', 'python', '-e', 'PYTHONPATH=/runner',
               '-v', f'{ROOT}/AdverBug:/runner:ro']
        image = f"adverbug-python-{job['project']}-dual:20261213-readonly-v1"
    cmd += ['--network', 'none', '-i', '-v', f'{Path(__file__).resolve()}:/replay.py:ro',
            image, '/replay.py', 'worker']
    proc = subprocess.run(cmd, input=json.dumps(job), text=True, capture_output=True)
    output, _, payload = proc.stdout.rpartition('REPLAY_RESULT=')
    log.write_text(proc.stderr + (output if payload else proc.stdout))
    if proc.returncode or not payload:
        raise RuntimeError(f'Container failed, see {log}')
    return json.loads(payload)


def classify(results, validation):
    if any(r['status'] == 'detected' for r in results.values()):
        return 'detected'
    if any(r['status'] == 'invalid_baseline' for r in results.values()):
        return 'repair'
    if len(results) < 2:
        return 'missing_suite'
    return 'confirmed' if (validation or {}).get('is_valid_bug') else 'needs_judge'


def replay(item):
    key, job = item
    path = OUT / key / 'replay.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and read(path)['digest'] == digest(job):
        return
    try:
        results = execute(job, path.with_suffix('.log'))
        record = dict(digest=digest(job), results=results, status=classify(results, job['validation']),
                      covered=all(r['covered'] for r in results.values()), previous=job['outcome'])
        save(path, record)
        print(key, record['status'], flush=True)
    except Exception as exc:
        print(key, 'ERROR', exc, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['worker', 'run', 'summary'])
    parser.add_argument('--js-setup', action='store_true', help='Replay JS only in replay_js_setup with corrected module loading')
    parser.add_argument('--startup-retry', action='store_true')
    parser.add_argument('--workers', type=int, default=8)
    args = parser.parse_args()
    if args.action == 'worker':
        print('REPLAY_RESULT=' + json.dumps(worker(json.load(sys.stdin))))
        return
    global OUT
    if args.js_setup:
        OUT = OUT.with_name('replay_js_setup')
    items = sorted(jobs(args.js_setup), key=lambda p: (p[1]['outcome'] != 'accepted', p[0].split('/')[-2], p[0]))
    if args.action == 'run':
        with ThreadPoolExecutor(args.workers) as pool:
            queue = items
            if args.startup_retry:
                queue = [item for item in items if (OUT / item[0] / 'replay.log').exists()
                         and 'IndexError: 1' in (OUT / item[0] / 'replay.log').read_text()]
            list(pool.map(replay, queue))
    summary = {}
    for lang in sorted({job['language'] for _, job in items}):
        subset = {k: v for k, v in items if v['language'] == lang}
        counts = Counter()
        for key, job in subset.items():
            path = OUT / key / 'replay.json'
            record = read(path) if path.exists() else {}
            counts[record['status'] if record.get('digest') == digest(job) else 'pending'] += 1
        summary[lang] = dict(entries=len({k.rsplit('/', 1)[0] for k in subset}), attempts=len(subset),
                             suites=sum(len(j['suites']) for j in subset.values()), outcomes=counts)
    print(json.dumps(summary))
    save(OUT / 'summary.json', summary)


if __name__ == '__main__':
    main()
