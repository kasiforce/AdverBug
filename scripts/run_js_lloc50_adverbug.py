"""Run reviewed LLOC50 JS entries in disposable project containers."""
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from run_python_lloc50_adverbug import ROOT, resolve_credentials

SPECS = ROOT / 'dataset/lloc50_cross_language/js_adverbug_20261216'
OUT = ROOT / 'test_results/lloc50_cross_language/history/javascript/lloc50_inplace_20261217'
DEPS = Path(os.getenv('JS_ADVER_DEPS', '/tmp/jsllocdeps1216'))
IMAGES = dict(zip(['CyberChef', 'bitcoinjs-lib', 'engine', 'imba', 'opentype.js', 'pdf.js', 'undici'],
                  ['cyberchef:check', 'bitcoinjs-lib:loc100', 'engine:check', 'imba:check',
                   'opentype:check', 'pdfjs:loc100', 'undici:check']))


def read(path):
    return json.loads(path.read_text())


def save(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    tmp.replace(path)


def prepare():
    jobs = []
    reviews = read(SPECS / 'spec_review/review.json')
    for project in IMAGES:
        data = read(SPECS / f'{project}_specification.json')
        for index, entry in enumerate(data):
            review = next(x for x in reviews if x['project'] == project and x['index'] == index)
            digest = hashlib.sha256(entry['specification'].encode()).hexdigest()
            assert digest == review.get('corrected_spec_sha256', review['spec_sha256'])
            assert entry['code'] in (ROOT / 'projects' / project / entry['src_file']).read_text()
            directory = OUT / project / f'entry_{index:03}'
            directory.mkdir(parents=True, exist_ok=True)
            source = directory / 'input.json'
            if source.exists():
                assert read(source) == [entry]
            else:
                save(source, [entry])
            jobs.append((project, index, directory))
    assert len(jobs) == 151
    return sorted(jobs, key=lambda job: job[1])


def docker(project):
    cmd = ['docker', 'run', '--rm', '--user', '0:0',
           '-e', f'RUN_UID={os.getuid()}', '-e', f'RUN_GID={os.getgid()}',
           '-e', 'HOME=/tmp', '-e', 'PYTHONPATH=/deps:/runner/AdverBug',
           '-v', f'{DEPS}:/deps:ro', '--entrypoint', 'python3']
    for name in ['AdverBug', 'extract_functions', 'gen_test']:
        cmd.extend(['-v', f'{ROOT / name}:/runner/{name}:ro'])
    return cmd


def check(project):
    script = """
import json, pathlib, shutil, sys
print(sys.version, shutil.which('jest'),flush=True)
import adver_dual_js
root = pathlib.Path('/testbed')
for row in json.load(open('/input.json')):
    assert row['code'] in (root / row['src_file']).read_text(), row['src_file']
binary, error = adver_dual_js.working_jest(root)
assert binary, error
"""
    command = docker(project) + ['--network', 'none', '-v',
        f'{SPECS}/{project}_specification.json:/input.json:ro',
        'adverbug-js-' + IMAGES[project], '-c', script]
    result = subprocess.run(command, capture_output=True, text=True)
    print(project, result.returncode, result.stdout.strip(), result.stderr[-400:], flush=True)
    return result.returncode == 0


def entry_command(project, index, directory):
    return docker(project) + ['--name', f'llocjs1216-{project.lower()}-{index}',
        '-e', 'GPT_API_KEY', '-e', 'GPT_API_ENDPOINT', '-v', f'{directory}:/results',
        'adverbug-js-' + IMAGES[project], '-u', '-c', """
import json, os
from pathlib import Path
import adver_dual_js as runner
root = Path('/testbed')
entry = json.loads(Path('/results/input.json').read_text())[0]
source = (root / entry['src_file']).resolve()
test = (root / (entry.get('test_file') or '.adverbug_generated/test.js')).resolve()
assert root in source.parents and root in test.parents and not root.is_mount()
uid, gid = int(os.environ['RUN_UID']), int(os.environ['RUN_GID'])
runner.delete_test_files_in_test_dirs(str(root))
test.parent.mkdir(parents=True, exist_ok=True)
for path in (source, test.parent):
    os.chown(path, uid, gid)
os.setgroups([])
os.setgid(gid)
os.setuid(uid)
original_config = runner.make_config
key = os.environ.pop("GPT_API_KEY")
def make_config(args, model, **options):
    args.api_key = key
    return original_config(args, model, **options)
runner.make_config = make_config
runner.main()
""", '--in-place', '--data-path', '/results/input.json', '--project-root', '/testbed',
        '--results-path', '/results/final_results.json', '--stats-path', '/results/filter_stats.json']


def run(job):
    project, index, directory = job
    done = directory / 'status.json'
    if done.exists() and read(done)['state'] == 'completed':
        return
    cmd = entry_command(project, index, directory)
    save(done, dict(state='running'))
    with (directory / 'run.log').open('a') as log:
        result = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)
    stats = read(directory / 'filter_stats.json') if result.returncode == 0 else []
    outcome = stats[0]['status'] if len(stats) == 1 else 'runtime_error'
    state = 'error' if outcome in ('failed', 'skipped', 'bug_generation_error', 'runtime_error') else 'completed'
    save(done, dict(state=state, outcome=outcome))
    print(project, index, outcome, flush=True)


if __name__ == '__main__':
    jobs = prepare()
    if 'prepare' in sys.argv:
        sys.exit(0)
    with ThreadPoolExecutor(max_workers=5) as pool:
        if not all(list(pool.map(check, IMAGES))):
            sys.exit(1)
        if 'check' in sys.argv:
            sys.exit(0)
        key, endpoint = resolve_credentials()
        assert key and endpoint.rstrip('/') == 'https://api.agicto.cn/v1'
        os.environ.update(GPT_API_KEY=key, GPT_API_ENDPOINT=endpoint)
        pending = [j for j in jobs if not (j[2] / 'status.json').exists() or
                   read(j[2] / 'status.json')['state'] != 'completed']
        list(pool.map(run, pending[:5]))
        if pending and all(read(j[2] / 'status.json')['state'] == 'error' for j in pending[:5]):
            sys.exit('Initial batch failed')
        list(pool.map(run, pending[5:]))
    print(Counter(read(d / 'status.json')['outcome'] for _, _, d in jobs))
