"""Re-evaluate blocked JS setup repairs from disk. No model calls."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from complete_lloc50_replay import OUT, digest, execute, jobs, js, read, save
from AdverBug.repair_guard import js_setup_failure


def inspect_repair(item):
    key, job = item
    directory = OUT / key / 'incremental'
    path = directory / 'result.json'
    if not path.exists():
        return
    result = read(path)
    if result['status'] != 'protected_test_change':
        return
    if result['digest'] != digest(job):
        raise ValueError(f'History changed for {key}')
    label = result['actions'][-1][0]
    index = sum(len(a) == 3 and a[0] == label for a in result['actions']) - 1
    prefix = directory / f'{label}_{index}'
    tests = read(prefix.with_suffix('.json'))
    before = result['suites'][label]
    pair = result['results'][label]
    data = dict(key=key, label=label, step=index, repair_digest=digest(tests))
    if not js_setup_failure(pair['buggy'], pair['original']):
        return dict(data, status='runtime_guard')
    if js.trivial_test_violation(tests):
        return dict(data, status='setup_guard')
    run = prefix.with_suffix('.run.json')
    if not run.exists():
        replay = execute(dict(job, suites={label: tests}), prefix.with_suffix('.log'))[label]
        save(run, replay)
    tested = read(run)
    return dict(data, status=tested['status'], covered=tested['covered'])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--workers', type=int, default=4)
    args = parser.parse_args()
    items = [item for item in jobs() if item[1]['language'] == 'javascript']
    with ThreadPoolExecutor(args.workers) as pool:
        checks = [r for r in pool.map(inspect_repair, items) if r]
    counts = Counter(r['status'] for r in checks)
    print(counts, flush=True)
    save(OUT / 'setup_recheck.json', dict(counts=counts, checks=checks))


if __name__ == '__main__':
    main()
