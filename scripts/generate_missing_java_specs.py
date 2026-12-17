"""Generate and checkpoint specifications for the 73 remaining Java targets."""

import concurrent.futures
import json
import os
import re
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gen_specification import TestCodeGenerator

DIRECTORY = ROOT / 'dataset/lloc50_cross_language/missing_bug_code_java_20261212'
PROJECTS = ['flink', 'ofdrw', 'parquet', 'TwelveMonkeys', 'undertow', 'leaf']


def save(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


def main():
    key = os.environ.get('GPT_API_KEY') or os.environ.get('OPENAI_API_KEY')
    if not key:
        for line in Path('/tmp/adver_gpt6_luna.env').read_text().splitlines():
            parts = shlex.split(line)
            if parts and parts[0] == 'export':
                parts.pop(0)
            if parts and parts[0].startswith('OPENAI_API_KEY='):
                key = parts[0].split('=', 1)[1]
    if not key:
        raise RuntimeError('No API credential configured')
    generator = TestCodeGenerator(api_key=key, model='gpt-6-luna',
        base_url=os.environ.get('GPT_API_ENDPOINT', 'https://api.agicto.cn/v1'),
        timeout=180, max_output_tokens=6000, max_retries=3)
    records = {}
    jobs = []
    for project in PROJECTS:
        data = json.loads((DIRECTORY / f'{project}.json').read_text())
        output = DIRECTORY / f'{project}_specification.json'
        if output.exists():
            previous = json.loads(output.read_text())
            if len(previous) != len(data):
                raise ValueError(f'Existing output count differs: {project}')
            for index, row in enumerate(previous):
                if any(row.get(k) != data[index].get(k) for k in data[index]):
                    raise ValueError(f'Existing output differs from input: {project}/{index}')
            data = previous
        records[project] = data
        for index, row in enumerate(data):
            if row.get('specification_status') == 'ok':
                generator._validate_specification(row.get('specification', ''))
            else:
                jobs.append((project, index, row))
    print(f'Generating {len(jobs)} specifications with gpt-6-luna (5 workers)', flush=True)
    def generate(job):
        project, index, row = job
        result = generator.generate_test_for_function(row)
        if result.get('specification_status') == 'ok':
            result['specification'] = re.sub(
                r'^\s*(?:#{1,6}\s*)?(?:\*\*)?(Functional Description|Args|Returns|Preconditions|Postconditions|Invariants|Exception):(?:\*\*)?\s*$',
                r'\1:', result['specification'], flags=re.MULTILINE)
        return project, index, result
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(generate, job) for job in jobs]
        for future in concurrent.futures.as_completed(futures):
            project, index, row = future.result()
            records[project][index] = row
            save(DIRECTORY / f'{project}_specification.json', records[project])
            print(f'{project}/{index} {row["name"]}: {row["specification_status"]}', flush=True)
    failures = 0
    summary = []
    for project, data in records.items():
        ok = sum(row.get('specification_status') == 'ok' for row in data)
        failures += len(data) - ok
        summary.append(dict(project=project, total=len(data), successful=ok, failed=len(data)-ok))
    save(DIRECTORY / 'specification_summary.json', summary)
    print(json.dumps(summary), flush=True)
    return bool(failures)


if __name__ == '__main__':
    sys.exit(main())
