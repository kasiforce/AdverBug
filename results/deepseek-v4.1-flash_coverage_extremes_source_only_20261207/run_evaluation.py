"""Evaluate the two completed source-only generation batches on original code."""
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(__file__).resolve().parent
RUN = 'deepseek-v4.1-flash_coverage_extremes_source_only_original_20261207'
PROJECTS = {'imba': ('js', 'adverbug-js-imba:check', 'eval_js.py'),
            'scikit': ('python', 'adverbug-python-scikit:loc100', 'eval_py.py')}


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def save(status):
    path = SOURCE / 'evaluation_status.json'
    temporary = path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(status, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


def main():
    status = {'model': 'deepseek-v4.1-flash', 'code_variant': 'original',
              'state': 'running', 'started_at': timestamp(), 'projects': {}}
    active = {}
    for name, (language, image, script) in PROJECTS.items():
        output = ROOT / 'eval_results' / language / RUN
        output.mkdir(parents=True, exist_ok=True)
        target = output / 'original' / name
        command = [sys.executable, str(ROOT / 'eval' / script),
                   '--data-file', str(SOURCE / f'{name}.json'), '--image', image,
                   '--output-dir', str(target), '--workers', '1', '--timeout', '1200',
                   '--test-timeout', '60', '--resume', '--keep-logs']
        (output / 'command.json').write_text(json.dumps(command, indent=2) + '\n')
        log = (output / 'evaluation.log').open('a')
        process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        active[name] = (process, log, target)
        status['projects'][name] = {'state': 'running', 'targets': 27, 'image': image,
                                   'output': str(target), 'pid': process.pid,
                                   'started_at': timestamp()}
        save(status)
    while active:
        for name, (process, log, target) in list(active.items()):
            summary = target / 'summary.json'
            if summary.exists():
                try:
                    status['projects'][name]['summary'] = json.loads(summary.read_text())
                except json.JSONDecodeError:
                    pass
            code = process.poll()
            if code is not None:
                status['projects'][name].update(state='finished' if code == 0 else 'failed',
                                               returncode=code, finished_at=timestamp())
                log.close()
                del active[name]
        status['updated_at'] = timestamp()
        save(status)
        if active:
            time.sleep(10)
    status.update(state='finished' if all(p['state'] == 'finished' for p in status['projects'].values()) else 'failed',
                  finished_at=timestamp())
    save(status)


if __name__ == '__main__':
    main()
