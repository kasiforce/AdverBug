"""Run the 30 source-reviewed GraphHopper targets with Java restricted AdverBug."""
import concurrent.futures
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.run_python_lloc50_adverbug import cached_input, resolve_credentials, save

DATA = ROOT / 'dataset/lloc50_cross_language/graphhopper_adverbug_20261215'
OUTPUT = ROOT / 'test_results/lloc50_cross_language/history/java/graphhopper/lloc50_reviewed_spec_20261215'
BASE_IMAGE = 'adverbug-graphhopper:lloc50'
IMAGE = 'adverbug-graphhopper-adver-runtime:20261215'
RUNTIME = ['adver_dual.py', 'test_gen.py', 'filter_test_gen.py',
           'bug_generation_agent.py', 'llm_config.py', 'repair_guard.py', 'usage_tracker.py', 'valid_agent.py']
PREFIX = 'adver-graphhopper-20261215-'
LOCK = threading.Lock()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reviewed_entries():
    spec = DATA / 'graphhopper_specification.json'
    validation = json.loads((DATA / 'specification_validation.json').read_text())
    raw = ROOT / validation['input']
    if digest(spec) != validation['output_sha256'] or digest(raw) != validation['input_sha256']:
        raise RuntimeError('Reviewed specification or original dataset checksum differs')
    entries, originals = json.loads(spec.read_text()), json.loads(raw.read_text())
    if len(entries) != 30 or len(originals) != 30 or validation['direct_source_reviewed'] != 30:
        raise RuntimeError('Expected 30 source-reviewed targets')
    headings = ['Functional Description', 'Args', 'Returns', 'Preconditions',
                'Postconditions', 'Invariants', 'Exception']
    for entry, original in zip(entries, originals):
        if any(entry.get(key) != value for key, value in original.items()):
            raise RuntimeError('Original function fields differ')
        if entry.get('specification_status') != 'ok':
            raise RuntimeError('Specification is not ready')
        if re.findall(r'^(Functional Description|Args|Returns|Preconditions|Postconditions|Invariants|Exception):$',
                      entry.get('specification', ''), re.MULTILINE) != headings:
            raise RuntimeError('Specification sections differ')
    return entries, validation


def docker(*args, timeout=30, **kwargs):
    return subprocess.run(['docker', *args], timeout=timeout, check=False, **kwargs)


def wait_for_docker():
    while True:
        try:
            result = docker('info', '--format', '{{.ServerVersion}}',
                            capture_output=True, text=True)
            if result.returncode == 0:
                return
            message = result.stderr[-500:]
        except (OSError, subprocess.TimeoutExpired) as exc:
            message = str(exc)
        print(f'Docker not ready: {message}; retry in 30 seconds', flush=True)
        time.sleep(30)


def ensure_image(validation):
    image = docker('image', 'inspect', IMAGE, capture_output=True, text=True)
    if image.returncode == 0:
        return
    if 'no such image' not in image.stderr.lower() and 'no such object' not in image.stderr.lower():
        raise RuntimeError(f'Docker image inspection failed: {image.stderr[-500:]}')
    context = OUTPUT / 'image'
    context.mkdir(parents=True, exist_ok=True)
    save(context / 'review.json', validation)
    (context / 'verify.py').write_text('''import hashlib,json
from pathlib import Path
root=Path('/testbed')
review=json.loads(Path('/graphhopper-review.json').read_text())
for record in review['review']:
    source=root/record['src_file']
    if hashlib.sha256(source.read_bytes()).hexdigest()!=record['source_sha256']:
        raise RuntimeError('Source differs from reviewed specification: '+record['src_file'])
print('Verified all 30 GraphHopper source targets against reviewed repository files',flush=True)
''')
    (context / 'Dockerfile').write_text(
        f'FROM {BASE_IMAGE}\nUSER root\n'
        'RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates '
        '&& rm -rf /var/lib/apt/lists/*\n'
        'RUN python3 -m venv /opt/adver-venv '
        '&& /opt/adver-venv/bin/pip install --no-cache-dir openai==2.54.0\n'
        'ENV PATH="/opt/adver-venv/bin:${PATH}"\n'
        'COPY review.json /graphhopper-review.json\n'
        'COPY verify.py /verify-graphhopper.py\n'
        'RUN python3 /verify-graphhopper.py\n'
        'RUN mvn -B -ntp -DskipTests -Dmaven.javadoc.skip=true test-compile\n')
    env = os.environ.copy()
    env['DOCKER_BUILDKIT'] = '0'
    with (context / 'build.log').open('a') as log:
        result = docker('build', '-t', IMAGE, str(context), timeout=3600, env=env,
                        stdout=log, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f'Runtime image/baseline build failed; see {context / "build.log"}')


def completed_result(directory, entry):
    try:
        stats = json.loads((directory / 'filter_stats.json').read_text())
        finals = json.loads((directory / 'final_results.json').read_text())
    except (OSError, ValueError):
        return None
    if (not isinstance(stats, list) or len(stats) != 1 or not isinstance(stats[0], dict)
            or stats[0].get('name') != entry['name'] or not stats[0].get('status')
            or not isinstance(finals, list)):
        return None
    accepted = stats[0]['status'] == 'accepted'
    if len(finals) != int(accepted):
        return None
    if accepted and (not isinstance(finals[0], dict) or not finals[0].get('buggy_code')
                     or finals[0].get('src_file') != entry['src_file']
                     or finals[0].get('name') != entry['name']):
        return None
    return dict(accepted=int(accepted), outcome=stats[0]['status'])


def aggregate():
    states, finals, stats = [], [], []
    for directory in sorted(OUTPUT.glob('entry_*')):
        states.append(json.loads((directory / 'status.json').read_text()))
        for name, destination in [('final_results.json', finals), ('filter_stats.json', stats)]:
            path = directory / name
            if path.is_file():
                try:
                    value = json.loads(path.read_text())
                except (ValueError, UnicodeDecodeError):
                    continue
                if isinstance(value, list):
                    destination.extend(value)
    save(OUTPUT / 'final_results.json', finals)
    save(OUTPUT / 'filter_stats.json', stats)
    save(OUTPUT / 'progress.json', states)


def run_one(job):
    index, entry = job
    directory = OUTPUT / f'entry_{index:03d}'
    status = directory / 'status.json'
    state = json.loads(status.read_text())
    if state['state'] == 'completed':
        return
    state.pop('error', None)
    try:
        input_path = directory / 'input.json'
        entry = cached_input(input_path, entry)
        save(input_path, [entry])
        recovered = completed_result(directory, entry)
        if recovered is None:
            name = PREFIX + str(index)
            existing = docker('inspect', '--type', 'container', '--format', '{{.State.Status}}',
                              name, capture_output=True, text=True)
            state['state'] = 'running_adverbug'
            save(status, state)
            if existing.returncode == 0 and existing.stdout.strip() == 'running':
                print(f'[{index}] Reattaching to {name}', flush=True)
                docker('wait', name, timeout=86400, capture_output=True, text=True)
            else:
                if existing.returncode == 0:
                    removed = docker('rm', name, capture_output=True, text=True)
                    if removed.returncode:
                        raise RuntimeError(f'Cannot remove inactive task container: {removed.stderr[-500:]}')
                elif not any(text in existing.stderr.lower() for text in ['no such object', 'no such container']):
                    raise RuntimeError(f'Docker container inspection failed: {existing.stderr[-500:]}')
                command = ['docker', 'run', '--rm', '--name', name, '--entrypoint', 'python3',
                           '-e', 'GPT_API_KEY', '-e', 'GPT_API_ENDPOINT', '-e', 'LLM_REQUEST_TIMEOUT',
                           '-v', f'{directory}:/results', '-v', f'{input_path}:/testbed/adver_input.json:ro']
                for script in RUNTIME:
                    command.extend(['-v', f'{OUTPUT / "runtime" / script}:/testbed/{script}:ro'])
                command.extend([IMAGE, '-u', '/testbed/adver_dual.py',
                    '--data-path', '/testbed/adver_input.json', '--results-dir', '/results',
                    '--bug-model', 'gpt-5.6-luna', '--judge-model', 'gpt-5.6-luna',
                    '--filter-model-a', 'gpt-5-nano', '--filter-model-b', 'gpt-5.6-luna',
                    '--attempts', '3', '--suite-retries', '1', '--test-agent', 'restricted'])
                save(directory / 'command.json', command)
                with (directory / 'run.log').open('a') as log:
                    subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                   timeout=86400, check=False)
            recovered = completed_result(directory, entry)
        if recovered is None:
            raise RuntimeError('No complete function output; see run.log')
        state.update(state='completed', **recovered)
    except Exception as exc:
        state.update(state='error', error=f'{type(exc).__name__}: {exc}')
    with LOCK:
        save(status, state)
        aggregate()
        print(json.dumps(state, ensure_ascii=False), flush=True)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    lock = (OUTPUT / 'launcher.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError('GraphHopper launcher is already running')
    entries, validation = reviewed_entries()
    for index, entry in enumerate(entries):
        directory = OUTPUT / f'entry_{index:03d}'
        directory.mkdir(parents=True, exist_ok=True)
        if not (directory / 'status.json').exists():
            save(directory / 'status.json', dict(project='graphhopper', index=index,
                 name=entry['name'], src_file=entry['src_file'], state='queued'))
    runtime = OUTPUT / 'runtime'
    runtime.mkdir(exist_ok=True)
    for script in RUNTIME:
        snapshot = runtime / script
        source = (ROOT / 'AdverBug' / script).read_bytes()
        if snapshot.exists() and snapshot.read_bytes() != source:
            raise RuntimeError(f'Runtime snapshot differs; keep the existing run immutable: {script}')
        if not snapshot.exists():
            snapshot.write_bytes(source)
    save(OUTPUT / 'manifest.json', dict(count=30, workers=2, base_image=BASE_IMAGE, image=IMAGE,
        specification=str(DATA / 'graphhopper_specification.json'),
        specification_sha256=validation['output_sha256'],
        bug_model='gpt-5.6-luna', judge_model='gpt-5.6-luna',
        filter_models=['gpt-5-nano', 'gpt-5.6-luna'],
        policy=dict(test_agent='restricted', max_bug_candidates=3, max_filter_suites=2,
                    max_repairs_per_suite=5, bug_tool_calls=2, test_tool_calls=10),
        runtime_checksums={script: digest(runtime / script) for script in RUNTIME}))
    aggregate()
    wait_for_docker()
    save(OUTPUT / 'launcher_status.json', dict(state='preparing_image'))
    ensure_image(validation)
    for recovery in range(1, 4):
        while True:
            key, endpoint = resolve_credentials()
            if key:
                break
            print('Waiting for GPT_API_KEY in the service environment/configuration', flush=True)
            time.sleep(30)
        os.environ.update(GPT_API_KEY=key, GPT_API_ENDPOINT=endpoint)
        os.environ.setdefault('LLM_REQUEST_TIMEOUT', '180')
        wait_for_docker()
        save(OUTPUT / 'launcher_status.json', dict(state='running_adverbug', recovery_pass=recovery))
        print(f'Starting 30 GraphHopper targets, 2 isolated workers; recovery pass {recovery}', flush=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(run_one, enumerate(entries)))
        states = [json.loads(path.read_text()) for path in OUTPUT.glob('entry_*/status.json')]
        if all(state['state'] == 'completed' for state in states):
            save(OUTPUT / 'launcher_status.json', dict(state='completed', count=30,
                 accepted=sum(state.get('accepted', 0) for state in states)))
            print('All 30 GraphHopper targets completed.', flush=True)
            return
        time.sleep(30)
    raise RuntimeError('Unfinished GraphHopper targets remain after three recovery passes')


if __name__ == '__main__':
    main()
