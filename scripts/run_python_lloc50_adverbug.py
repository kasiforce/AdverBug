"""Run all 154 Python targets with prepared specs in isolated Docker containers."""

import concurrent.futures
import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

INPUT = ROOT / 'dataset/lloc50_cross_language/python'
SPECS = ROOT / 'dataset/lloc50_cross_language/python_adverbug_20261213'
OUTPUT = ROOT / 'test_results/lloc50_cross_language/history/python/lloc50_inplace_20261217'
IMAGES = {
    'jc': 'adverbug-jc-check:latest',
    'sqlglot': 'adverbug-sqlglot-check:latest',
    'plotly': 'adverbug-plotly-check:latest',
    'textual': 'adverbug-textual-check:latest',
    'dowhy': 'adverbug-python-dowhy:loc100',
    'darts': 'adverbug-python-darts:loc100',
    'sktime': 'adverbug-sktime-check:latest',
    'scikit': 'adverbug-python-scikit:loc100',
}
LOCK = threading.Lock()
IMAGE_LOCKS = {project: threading.Lock() for project in IMAGES}
IMAGE_ERRORS = {}
RUNTIME = ['adver_execution_probe.py', 'adver_dual_py.py', 'py_filter_agent.py', 'py_source_tools.py', 'py_runner.py', 'llm_config.py', 'repair_guard.py', 'usage_tracker.py']
RECORDS = {}


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
    temp = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temp.unlink(missing_ok=True)


def cached_input(path, entry):
    if not path.exists():
        return entry
    try:
        records = json.loads(path.read_text())
    except (json.JSONDecodeError, UnicodeDecodeError):
        # Keep exact damaged bytes for diagnosis; the reviewed spec is authoritative.
        backup = path.with_name(f'input.corrupt-{time.time_ns()}.json')
        path.replace(backup)
        save(path, [entry])
        return entry
    if (not isinstance(records, list) or len(records) != 1
            or not isinstance(records[0], dict)
            or any(records[0].get(k) != v for k, v in entry.items())):
        raise RuntimeError('Existing run input differs from original target')
    return records[0]


def progress():
    states = []
    for project in IMAGES:
        finals, stats = [], []
        directory = OUTPUT / project
        for path in sorted(directory.glob('entry_*/status.json')):
            states.append(json.loads(path.read_text()))
            for name, records in [('final_results.json', finals), ('filter_stats.json', stats)]:
                file = path.parent / name
                if file.exists():
                    records.extend(json.loads(file.read_text()))
        save(directory / 'final_results.json', finals)
        save(directory / 'filter_stats.json', stats)
    save(OUTPUT / 'progress.json', states)


def runtime_image(project):
    image = f'adverbug-python-{project}-dual:20261213-readonly-v1'
    with IMAGE_LOCKS[project]:
        if project in IMAGE_ERRORS:
            raise RuntimeError(IMAGE_ERRORS[project])
        inspect = subprocess.run(['docker', 'image', 'inspect', image], capture_output=True)
        if inspect.returncode:
            context = OUTPUT / project / 'image'
            context.mkdir(exist_ok=True)
            (context / 'input.json').write_bytes((INPUT / f'{project}.json').read_bytes())
            (context / 'prepare.py').write_bytes((ROOT / 'scripts/prepare_python_adver_project.py').read_bytes())
            overlay = ''
            if project == 'sqlglot':
                # This base image carries another SQLGlot revision. Use the
                # complete reviewed package, retaining the dependency environment.
                records = json.loads((SPECS / f'{project}_specification.json').read_text())
                source = Path(records[0]['project_root']) / 'sqlglot'
                shutil.copytree(source, context / 'source/sqlglot', dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
                overlay = 'COPY source/ /testbed/\n'
                save(context / 'source_checksums.json', {
                    str(path.relative_to(source)): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in source.rglob('*.py') if '__pycache__' not in path.parts})
            install = (
                'import subprocess,sys; '
                'sdk="2.48.0" if sys.version_info < (3,10) else "2.54.0"; '
                'subprocess.check_call([sys.executable,"-m","pip","install","--no-cache-dir",'
                '"openai=="+sdk,"pytest-json-report","pytest-timeout","pytest-asyncio","pytest-mock"])'
            )
            (context / 'Dockerfile').write_text(
                f'FROM {IMAGES[project]}\n'
                'USER root\n'
                f'RUN python -c {shlex.quote(install)}\n'
                + overlay +
                'COPY input.json /adver-input.json\n'
                'COPY prepare.py /prepare-adver-project.py\n'
                'RUN python /prepare-adver-project.py\n')
            env = os.environ.copy()
            env['DOCKER_BUILDKIT'] = '0'
            with (context / 'build.log').open('a') as log:
                try:
                    subprocess.run(['docker', 'build', '-t', image, str(context)], env=env,
                                   stdout=log, stderr=subprocess.STDOUT, check=True)
                except subprocess.CalledProcessError:
                    IMAGE_ERRORS[project] = f'Runtime image build failed; see {context / "build.log"}'
                    raise
        return image


def run_one(job):
    project, index, entry = job
    directory = OUTPUT / project / f'entry_{index:03d}'
    status_path = directory / 'status.json'
    state = json.loads(status_path.read_text())
    if state['state'] == 'completed':
        return
    state.pop('error', None)
    try:
        input_path = directory / 'input.json'
        entry = cached_input(input_path, entry)
        if not entry.get('specification'):
            from gen_specification import TestCodeGenerator

            state['state'] = 'generating_specification'
            save(status_path, state)
            generator = TestCodeGenerator(api_key=os.environ['LLM_API_KEY'], model='gpt-6-luna',
                base_url=os.environ['LLM_API_ENDPOINT'], timeout=180, max_output_tokens=6000)
            entry = generator.generate_test_for_function(entry)
            save(input_path, [entry])
        if entry.get('specification_status') != 'ok':
            raise RuntimeError(entry.get('specification_error', 'Specification generation failed'))
        save(input_path, [entry])
        with LOCK:
            RECORDS[project][index] = entry
            save(SPECS / f'{project}_specification.json', RECORDS[project])
        state['state'] = 'preparing_image'
        save(status_path, state)
        image = runtime_image(project)
        state['state'] = 'running_adverbug'
        save(status_path, state)
        command = ['docker', 'run', '--rm', '--name', f'adver-py-lloc50-20261213-{project}-{index}',
            '--entrypoint', 'python', '-e', 'LLM_API_KEY', '-e', 'LLM_API_ENDPOINT',
            '-e', 'LLM_REQUEST_TIMEOUT', '-e', 'LLM_MODEL_PRICING_JSON', '-v', f'{directory}:/results',
            '-v', f'{input_path}:/input.json:ro', '-v', f'{OUTPUT / "runtime"}:/runner:ro',
            image, '-u', '/runner/adver_dual_py.py', '--data-path', '/input.json',
            '--in-place', '--source-project-root', '/testbed', '--work-dir', '/work',
            '--results-path', '/results/final_results.json', '--stats-path', '/results/filter_stats.json',
            '--bug-model', 'gpt-5.6-luna', '--judge-model', 'gpt-5.6-luna',
            '--filter-model-a', 'gpt-5-nano', '--filter-model-b', 'gpt-5.6-luna',
            '--attempts', '3', '--suite-retries', '1', '--repair-rounds', '5', '--pytest-timeout', '120']
        save(directory / 'command.json', command)
        with (directory / 'run.log').open('a') as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
        stats = json.loads((directory / 'filter_stats.json').read_text())
        if len(stats) != 1:
            raise RuntimeError('Expected exactly one function result')
        state.update(state='completed', outcome=stats[0]['status'],
                     accepted=len(json.loads((directory / 'final_results.json').read_text())))
    except Exception as exc:
        state.update(state='error', error=str(exc))
    with LOCK:
        save(status_path, state)
        progress()
        print(json.dumps(state, ensure_ascii=False), flush=True)


def resolve_credentials():
    """Read configured credentials without relying on a reboot-persistent /tmp."""
    values = {}
    explicit = os.environ.get('ADVERBUG_GPT_ENV')
    candidates = ([Path(explicit)] if explicit else [
        ROOT / '.env.adverbug.local', Path('/tmp/adver_gpt6_luna.env')])
    for path in candidates:
        if not path.is_file():
            continue
        for line in path.read_text().splitlines():
            parts = shlex.split(line, comments=True)
            if parts and parts[0] == 'export':
                parts.pop(0)
            if len(parts) == 1 and '=' in parts[0]:
                name, value = parts[0].split('=', 1)
                values.setdefault(name, value)
    names = ('GPT_API_KEY', 'OPENAI_API_KEY', 'LLM_API_KEY')
    key = next((os.environ[name] for name in names if os.environ.get(name)), None)
    key = key or next((values[name] for name in names if values.get(name)), None)
    endpoints = ('GPT_API_ENDPOINT', 'LLM_API_ENDPOINT', 'OPENAI_BASE_URL')
    endpoint = next((os.environ[name] for name in endpoints if os.environ.get(name)), None)
    endpoint = endpoint or next((values[name] for name in endpoints if values.get(name)),
                               'https://api.agicto.cn/v1')
    return key, endpoint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-only', nargs='+', choices=tuple(IMAGES),
                        help='Build/check environments without calling model APIs')
    parser.add_argument('--wait-for-current', action='store_true',
                        help='Resume failed jobs after the active batch drains')
    args = parser.parse_args()
    if args.prepare_only:
        for project in args.prepare_only:
            print(f'Preparing {project}: {runtime_image(project)}', flush=True)
        return
    if args.wait_for_current:
        while True:
            states = [json.loads(path.read_text()) for path in OUTPUT.glob('*/entry_*/status.json')]
            pending = sum(state['state'] not in {'completed', 'error'} for state in states)
            if not pending:
                # Let the old executor finish saving its final aggregate files.
                time.sleep(10)
                break
            print(f'Waiting for active batch: {pending} queued/running/preparing targets', flush=True)
            time.sleep(30)
    key, endpoint = resolve_credentials()
    if not key:
        raise RuntimeError('No model API credential configured; set ADVERBUG_GPT_ENV '
                           'or configure .env.adverbug.local')
    os.environ['LLM_API_KEY'] = key
    os.environ['LLM_API_ENDPOINT'] = endpoint
    os.environ.setdefault('LLM_REQUEST_TIMEOUT', '180')
    runtime = OUTPUT / 'runtime'
    runtime.mkdir(parents=True, exist_ok=True)
    for name in RUNTIME:
        path = runtime / name
        path.write_bytes((ROOT / 'AdverBug' / name).read_bytes())
    jobs = []
    for project in IMAGES:
        original = json.loads((INPUT / f'{project}.json').read_text())
        prepared = SPECS / f'{project}_specification.json'
        RECORDS[project] = json.loads(prepared.read_text()) if prepared.exists() else original
        if len(RECORDS[project]) != len(original) or any(
            any(record.get(k) != value for k,value in before.items())
            for before,record in zip(original,RECORDS[project])):
            raise RuntimeError(f'Prepared specification source differs: {project}')
        for index, entry in enumerate(RECORDS[project]):
            directory = OUTPUT / project / f'entry_{index:03d}'
            directory.mkdir(parents=True, exist_ok=True)
            if not (directory / 'status.json').exists():
                save(directory / 'status.json', dict(project=project,index=index,name=entry['name'],state='queued'))
            jobs.append((project,index,entry))
    assert len(jobs) == 154
    # Start with inexpensive pure-Python projects, sharing one prepared image.
    save(OUTPUT / 'manifest.json', dict(count=154,workers=2,scope='all functions; no overlap removal',
         bug_model='gpt-5.6-luna',judge_model='gpt-5.6-luna',
         filter_models=['gpt-5-nano','gpt-5.6-luna'],specification_model='gpt-6-luna',
         base_images=IMAGES,input_checksums={p:hashlib.sha256((INPUT/f'{p}.json').read_bytes()).hexdigest() for p in IMAGES},
         specification_checksums={p:hashlib.sha256((SPECS/f'{p}_specification.json').read_bytes()).hexdigest() for p in IMAGES},
         runtime_checksums={name:hashlib.sha256((runtime/name).read_bytes()).hexdigest() for name in RUNTIME},
         policy=dict(test_agent='restricted',max_bug_candidates=3,max_filter_suites=2,
                     max_repairs_per_suite=5,bug_tool_calls=2,test_tool_calls=10)))
    progress()
    print('Starting 154 Python targets, two workers; use reviewed specs and Java-aligned restricted workflow',flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(run_one,jobs))


if __name__ == '__main__':
    main()
