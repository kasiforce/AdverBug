"""Fill missing Python specifications while preserving all reused records."""

import concurrent.futures
import hashlib
import json
import os
import re
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gen_specification import TestCodeGenerator

BASE = ROOT / 'dataset/lloc50_cross_language/python_adverbug_20261213'
ORIGINAL = ROOT / 'dataset/lloc50_cross_language/python'
PROJECTS = ['darts','dowhy','jc','plotly','scikit','sktime','sqlglot','textual']


class FullSourceGenerator(TestCodeGenerator):
    def generate_test_prompt(self, entry):
        prompt = super().generate_test_prompt(entry)
        code = entry['code']
        if len(code) > 20000:
            # Keep the existing prompt and context policy, but never remove a
            # target function's middle branches from the specification input.
            truncated = self._truncate_middle(code, 20000)
            needle = f'{truncated}\n\nClass Information:'
            assert needle in prompt
            prompt = prompt.replace(needle, f'{code}\n\nClass Information:', 1)
        return prompt


def save(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    temporary.replace(path)


def main():
    key = os.environ.get('GPT_API_KEY') or os.environ.get('OPENAI_API_KEY')
    if not key:
        for line in Path('/tmp/adver_gpt6_luna.env').read_text().splitlines():
            parts = shlex.split(line)
            if parts and parts[0] == 'export':
                parts.pop(0)
            if parts and parts[0].startswith('OPENAI_API_KEY='):
                key = parts[0].split('=',1)[1]
    if not key:
        raise RuntimeError('No API credential configured')
    generator = FullSourceGenerator(api_key=key,model='gpt-6-luna',
        base_url=os.environ.get('GPT_API_ENDPOINT','https://api.agicto.cn/v1'),
        timeout=180,max_output_tokens=6000,max_retries=3)
    records, jobs, initial = {}, [], {}
    for project in PROJECTS:
        path = BASE / f'{project}_specification.json'
        records[project] = json.loads(path.read_text())
        original = json.loads((ORIGINAL / f'{project}.json').read_text())
        assert len(records[project]) == len(original)
        for before,after in zip(original,records[project]):
            assert all(after.get(k)==v for k,v in before.items())
        for index,record in enumerate(records[project]):
            if record.get('specification') and record.get('specification_status') == 'ok':
                generator._validate_specification(record['specification'])
                initial[f'{project}/{index}'] = record
            else:
                jobs.append((project,index,record))
    snapshot = BASE / 'specification_generation_initial.json'
    if not snapshot.exists():
        assert len(initial) == 56 and len(jobs) == 98
        save(snapshot,initial)
    protected = json.loads(snapshot.read_text())
    print(f'Generating {len(jobs)} missing specifications; protecting {len(protected)} reused records; model gpt-6-luna; 5 workers',flush=True)

    def generate(job):
        project,index,entry = job
        result = generator.generate_test_for_function(entry)
        if result.get('specification_status') == 'ok':
            result['specification'] = re.sub(
                r'^\s*(?:#{1,6}\s*)?(?:\*\*)?(Functional Description|Args|Returns|Preconditions|Postconditions|Invariants|Exception):(?:\*\*)?\s*$',
                r'\1:',result['specification'],flags=re.M)
        return project,index,result

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(generate,job) for job in jobs]
        for future in concurrent.futures.as_completed(futures):
            project,index,result = future.result()
            records[project][index] = result
            save(BASE / f'{project}_specification.json',records[project])
            print(f'{project}/{index} {result["name"]}: {result["specification_status"]}',flush=True)
    for identity,before in protected.items():
        project,index = identity.split('/')
        assert records[project][int(index)] == before, f'Reused record changed: {identity}'
    summary = []
    for project,data in records.items():
        original = json.loads((ORIGINAL / f'{project}.json').read_text())
        assert all(all(row.get(k)==v for k,v in before.items()) for before,row in zip(original,data))
        ok = sum(bool(r.get('specification')) and r.get('specification_status') == 'ok' for r in data)
        reused = sum(identity.startswith(project+'/') for identity in protected)
        for row in data:
            if row.get('specification_status') == 'ok':
                positions = [row['specification'].find(section) for section in generator.REQUIRED_SPEC_SECTIONS]
                assert min(positions)>=0 and positions==sorted(positions)
        path = BASE / f'{project}_specification.json'
        summary.append(dict(project=project,total=len(data),reused=reused,newly_generated=ok-reused,
                            successful=ok,failed=len(data)-ok,file=path.name,
                            sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    save(BASE/'specification_generation_summary.json',dict(model='gpt-6-luna',
        reused_records_unchanged=True,original_fields_unchanged=True,
        required_sections_complete_and_ordered=True,projects=summary))
    print(json.dumps(summary,ensure_ascii=False),flush=True)
    return any(row['failed'] for row in summary)


if __name__ == '__main__':
    sys.exit(main())
