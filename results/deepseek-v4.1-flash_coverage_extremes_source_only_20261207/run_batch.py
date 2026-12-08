"""Run the two static-sampling pilots with the existing DeepSeek model alias."""
import json
import os
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).resolve().parent
PYTHON = Path('/tmp/adver-testgen-venv/bin/python')
DATASET = ROOT / 'dataset/coverage_extremes_loc10_per_cell3/sample/selected'
RUNNER = ROOT / 'mini-swe-agent/src/minisweagent/run/benchmarks/testgen.py'
CONFIG = ROOT / 'mini-swe-agent/src/minisweagent/config/benchmarks/testgen_target_scoped.yaml'
PROJECTS = {'imba': ('js', 'adverbug-js-imba:check'), 'scikit': ('python', 'adverbug-python-scikit:loc100')}


def now():
    return datetime.now(timezone.utc).isoformat()


def save(status):
    temporary = OUTPUT / 'status.json.tmp'
    temporary.write_text(json.dumps(status, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(OUTPUT / 'status.json')


def main():
    status = {'model_label': 'deepseek-v4.1-flash', 'model': 'deepseek/deepseek-flash',
              'input_scenario': 'source-code-only', 'workers_per_project': 1,
              'started_at': now(), 'state': 'running', 'projects': {}}
    active = {}
    environment = os.environ.copy()
    environment['PYTHONPATH'] = str(ROOT / 'mini-swe-agent/src')
    environment['MSWEA_COST_TRACKING'] = 'ignore_errors'
    environment['PYTHONUNBUFFERED'] = '1'
    for name, (language, image) in PROJECTS.items():
        dataset = DATASET / language / f'{name}.json'
        rows = json.loads(dataset.read_text())
        command = [str(PYTHON), str(RUNNER), '--dataset', str(dataset), '--image', image,
                   '--language', language, '--input-scenario', 'source-code-only',
                   '--workers', '1', '--model', 'deepseek/deepseek-flash', '--model-class', 'litellm',
                   '--output-dataset', str(OUTPUT / f'{name}.json'), '--output', str(OUTPUT / f'{name}_run'),
                   '--config', str(CONFIG), '--config', 'environment.pull_timeout=600']
        (OUTPUT / f'{name}_command.json').write_text(json.dumps(command, indent=2) + '\n')
        log = (OUTPUT / f'{name}_launcher.log').open('a')
        process = subprocess.Popen(command, cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT)
        active[name] = (process, log)
        status['projects'][name] = {'targets': len(rows), 'state': 'running', 'pid': process.pid,
                                    'image': image, 'dataset': str(dataset), 'started_at': now()}
        save(status)
    while active:
        for name, (process, log) in list(active.items()):
            project = status['projects'][name]
            result = OUTPUT / f'{name}.json'
            if result.exists():
                try:
                    rows = json.loads(result.read_text())
                    counts = Counter((r.get('mini_swe_agent') or {}).get('exit_status') or 'pending' for r in rows)
                    project['exit_status_counts'] = dict(counts)
                    project['test_files_created'] = sum(bool((r.get('mini_swe_agent') or {}).get('test_file_created')) for r in rows)
                except json.JSONDecodeError:
                    pass
            returncode = process.poll()
            if returncode is not None:
                project.update(returncode=returncode, state='finished' if returncode == 0 else 'failed', finished_at=now())
                log.close()
                del active[name]
        status['updated_at'] = now()
        save(status)
        if active:
            time.sleep(10)
    status.update(state='finished' if all(p['state'] == 'finished' for p in status['projects'].values()) else 'failed', finished_at=now())
    save(status)


if __name__ == '__main__':
    main()
