"""Run the 73 selected Java targets in isolated containers, with resumable output."""

import concurrent.futures
import hashlib
import json
import os
import shlex
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

INPUT = ROOT / 'dataset/lloc50_cross_language/missing_bug_code_java_20261212'
OUTPUT = ROOT / 'test_results/lloc50_cross_language/history/java/lloc50_missing_nonoverlap_corrected_spec_20261212'
IMAGES = {
    'flink': 'adverbug-flink-adver-runtime:20261212',
    'ofdrw': 'java-repo-ofdrw:latest',
    'parquet': 'java-repo-parquet-java:latest',
    'TwelveMonkeys': 'java-repo-twelvemonkeys:latest',
    'undertow': 'java-repo-undertow:latest',
    'leaf': 'java-repo-thymeleaf:latest',
}
SCRIPTS = ['adver_dual.py', 'test_gen.py', 'filter_test_gen.py',
           'mini_swe_test_agent.py', 'bug_generation_agent.py', 'llm_config.py',
           'repair_guard.py', 'usage_tracker.py', 'valid_agent.py']
LOCK = threading.Lock()


def save(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


def aggregate():
    progress = []
    for project in IMAGES:
        directory = OUTPUT / project
        finals, stats = [], []
        for status in sorted(directory.glob('entry_*/status.json')):
            state = json.loads(status.read_text())
            progress.append(state)
            for name, target in [('final_results.json', finals), ('filter_stats.json', stats)]:
                path = status.parent / name
                if path.exists():
                    target.extend(json.loads(path.read_text()))
        save(directory / 'final_results.json', finals)
        save(directory / 'filter_stats.json', stats)
    save(OUTPUT / 'progress.json', progress)


def run_one(project, index, entry):
    directory = OUTPUT / project / f'entry_{index:03d}'
    directory.mkdir(parents=True, exist_ok=True)
    status = directory / 'status.json'
    if status.exists() and json.loads(status.read_text()).get('state') == 'completed':
        return
    state = dict(project=project, index=index, name=entry['name'], state='preparing')
    try:
        save(status, state)
        spec_path = directory / 'input.json'
        if spec_path.exists():
            if json.loads(spec_path.read_text()) != [entry]:
                raise RuntimeError('Existing input differs from reviewed specification')
        if not entry.get('specification') or entry.get('specification_status') != 'ok':
            raise RuntimeError('A reviewed specification is required')
        save(spec_path, [entry])
        state['state'] = 'running_adverbug'
        save(status, state)
        container_name = f'adver-missing-20261212-{project.lower()}-{index}'
        command = ['docker', 'run', '--rm', '--name', container_name,
                   '-v', f'{directory}:/results', '-v', f'{spec_path}:/testbed/adver_input.json:ro']
        for name in SCRIPTS:
            command.extend(['-v', f'{OUTPUT / "runtime" / name}:/testbed/{name}:ro'])
        for name in ['GPT_API_KEY', 'GPT_API_ENDPOINT', 'LLM_REQUEST_TIMEOUT']:
            if os.environ.get(name):
                command.extend(['-e', name])
        command.extend([IMAGES[project], 'python3', '-u', '/testbed/adver_dual.py',
            '--data-path', '/testbed/adver_input.json', '--results-dir', '/results',
            '--bug-model', 'gpt-5.6-luna', '--judge-model', 'gpt-5.6-luna',
            '--filter-model-a', 'gpt-5-nano', '--filter-model-b', 'gpt-5.6-luna',
            '--attempts', '3', '--suite-retries', '1', '--test-agent', 'restricted'])
        outputs = [directory / name for name in ['filter_stats.json', 'final_results.json']]
        existing = subprocess.run(['docker', 'inspect', '--type', 'container', '--format',
            '{{.State.Running}}', container_name], capture_output=True, text=True)
        if existing.returncode == 0 and existing.stdout.strip() == 'true':
            # A launcher interruption can leave its Docker children running.
            # Reattach to their completion rather than repeating model requests.
            result = subprocess.run(['docker', 'wait', container_name], capture_output=True, text=True)
            returncode = int(result.stdout.strip()) if result.returncode == 0 else result.returncode
        elif all(path.exists() for path in outputs) and len(json.loads(outputs[0].read_text())) == 1:
            returncode = 0
        else:
            save(directory / 'command.json', command)
            with (directory / 'run.log').open('a') as log:
                result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            returncode = result.returncode
        if returncode or not all(path.exists() for path in outputs):
            raise RuntimeError(f'Container failed (exit {returncode}); see run.log')
        state['state'] = 'completed'
        state['accepted'] = len(json.loads((directory / 'final_results.json').read_text()))
    except Exception as exc:
        state.update(state='error', error=str(exc))
    with LOCK:
        save(status, state)
        aggregate()
        print(json.dumps(state, ensure_ascii=False), flush=True)


def main():
    # Read the existing local provider configuration without logging credentials.
    if not os.environ.get('GPT_API_KEY'):
        for line in Path('/tmp/adver_gpt6_luna.env').read_text().splitlines():
            parts = shlex.split(line)
            if parts and parts[0] == 'export':
                parts.pop(0)
            if parts and parts[0].startswith('OPENAI_API_KEY='):
                os.environ['GPT_API_KEY'] = parts[0].split('=', 1)[1]
    os.environ.setdefault('GPT_API_ENDPOINT', 'https://api.agicto.cn/v1')
    if not os.environ.get('GPT_API_KEY'):
        raise RuntimeError('No GPT_API_KEY is configured')
    validation = json.loads((INPUT / 'specification_validation.json').read_text())
    for record in validation['files']:
        path = INPUT / record['file']
        if hashlib.sha256(path.read_bytes()).hexdigest() != record['sha256']:
            raise RuntimeError(f'Reviewed specification checksum differs: {path}')
    runtime = OUTPUT / 'runtime'
    runtime.mkdir(parents=True, exist_ok=True)
    for name in SCRIPTS:
        path = runtime / name
        if not path.exists():
            path.write_bytes((ROOT / 'AdverBug' / name).read_bytes())
    jobs = []
    for project in IMAGES:
        (OUTPUT / project).mkdir(parents=True, exist_ok=True)
        for index, entry in enumerate(json.loads((INPUT / f'{project}_specification.json').read_text())):
            jobs.append((project, index, entry))
            directory = OUTPUT / project / f'entry_{index:03d}'
            directory.mkdir(exist_ok=True)
            if not (directory / 'status.json').exists():
                save(directory / 'status.json', dict(project=project,index=index,name=entry['name'],state='queued'))
    assert len(jobs) == 73
    jobs.sort(key=lambda job: (
        json.loads((OUTPUT / job[0] / f'entry_{job[1]:03d}' /
            'status.json').read_text()).get('state') != 'running_adverbug',
        job[0] == 'flink'))
    save(OUTPUT / 'manifest.json', dict(count=len(jobs), workers=2,
         specification_model='gpt-6-luna with direct source-review corrections',
         bug_model='gpt-5.6-luna', judge_model='gpt-5.6-luna',
         filter_models=['gpt-5-nano', 'gpt-5.6-luna'], input=str(INPUT),
         specification_checksums=validation['files'], images=IMAGES))
    aggregate()
    print(f'Starting {len(jobs)} targets, 2 isolated workers', flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(lambda args: run_one(*args), jobs))


if __name__ == '__main__':
    main()
