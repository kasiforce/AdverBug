"""Resume unfinished Python targets after Docker recovers, preserving checkpoints."""
import fcntl
import json
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import run_python_lloc50_adverbug as batch

CONTROLLERS = {
    'adver-python-lloc50-controller-20261214',
    'adver-python-lloc50-retry-20261214',
}
TARGET_NAME = re.compile(r'adver-py-lloc50-20261213-(?:' + '|'.join(batch.IMAGES) + r')-\d+')


def docker(*args):
    return subprocess.run(['docker', *args], capture_output=True, text=True,
                          timeout=20, check=False)


def states():
    return [(path, json.loads(path.read_text()))
            for path in batch.OUTPUT.glob('*/entry_*/status.json')]


def recover_checkpoint(directory, state):
    """A completed function may have saved results before the Docker client failed."""
    try:
        stats = json.loads((directory / 'filter_stats.json').read_text())
        results = json.loads((directory / 'final_results.json').read_text())
        if not isinstance(stats, list) or len(stats) != 1 or not isinstance(results, list):
            return False
        outcome = stats[0].get('status')
        if stats[0].get('name') != state['name'] or outcome not in {
            'accepted', 'rejected', 'detected_by_filter', 'suite_generation_failed',
            'equivalent_mutation', 'compile_failed', 'bug_generation_empty',
        }:
            return False
        expected = 1 if outcome == 'accepted' else 0
        if len(results) != expected or (expected and results[0].get('status') != 'accepted'):
            return False
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    state.pop('error', None)
    state.update(state='completed', outcome=outcome, accepted=expected, recovered_checkpoint=True)
    return True


def main():
    batch.OUTPUT.mkdir(parents=True, exist_ok=True)
    lock = (batch.OUTPUT / 'host_resume.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('A host resume service is already active.', flush=True)
        return
    passes = 0
    while True:
        current = states()
        counts = Counter(state['state'] for _, state in current)
        print(f'Progress: {dict(counts)}', flush=True)
        if len(current) == 154 and counts.get('completed') == 154:
            print('All 154 targets completed.', flush=True)
            return
        key, _ = batch.resolve_credentials()
        if not key:
            print('Waiting for GPT credentials: set ADVERBUG_GPT_ENV or configure '
                  '.env.adverbug.local; retry in 30 seconds.', flush=True)
            time.sleep(30)
            continue
        try:
            health = docker('info', '--format', '{{.ServerVersion}}')
            if health.returncode:
                raise RuntimeError(health.stderr.strip()[-500:])
            active = docker('ps', '--format', '{{.Names}}')
            if active.returncode:
                raise RuntimeError(active.stderr.strip()[-500:])
            names = active.stdout.splitlines()
            if any(name in CONTROLLERS or TARGET_NAME.fullmatch(name) for name in names):
                print('Existing batch containers are active; waiting.', flush=True)
                time.sleep(30)
                continue
            created = docker('ps', '-a', '--filter', 'status=created',
                             '--format', '{{.Names}}')
            if created.returncode:
                raise RuntimeError(created.stderr.strip()[-500:])
            unused = [name for name in created.stdout.splitlines() if TARGET_NAME.fullmatch(name)]
            if unused:
                removed = docker('rm', *unused)  # Never force-remove a running task.
                if removed.returncode:
                    raise RuntimeError(removed.stderr.strip()[-500:])
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            print(f'Docker unavailable: {exc}; retry in 30 seconds.', flush=True)
            time.sleep(30)
            continue

        recovered = 0
        for path, state in current:
            if state['state'] != 'completed' and recover_checkpoint(path.parent, state):
                batch.save(path, state)
                recovered += 1
        print(f'Recovered {recovered} completed checkpoints.', flush=True)
        if passes >= 3:
            raise RuntimeError('Three recovery passes finished; remaining failures need inspection.')
        passes += 1
        batch.IMAGE_ERRORS.clear()
        print(f'Starting recovery pass {passes}; completed functions will be skipped.', flush=True)
        # No wrapper arguments are passed to the batch CLI.
        sys.argv = [str(ROOT / 'scripts/run_python_lloc50_adverbug.py')]
        batch.main()
        time.sleep(30)


if __name__ == '__main__':
    main()
