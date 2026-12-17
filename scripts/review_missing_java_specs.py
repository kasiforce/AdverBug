"""Audit generated specifications against verified local repository source."""

import concurrent.futures
import json
import os
import re
import shlex
import sys
from pathlib import Path

from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'dataset/lloc50_cross_language/missing_bug_code_java_20261212'
OUT = BASE / 'spec_review'
PROJECTS = ['flink', 'ofdrw', 'parquet', 'TwelveMonkeys', 'undertow', 'leaf']


def locate(text, code):
    # Retain offsets while ignoring whitespace differences.
    positions = [m.start() for m in re.finditer(r'\S', text)]
    normalized = ''.join(text[i] for i in positions)
    needle = re.sub(r'\s+', '', code)
    index = normalized.find(needle)
    if index < 0 or not needle:
        return None
    return positions[index], positions[index + len(needle) - 1] + 1


def numbered_source(path, code, extra=0):
    text = path.read_text()
    span = locate(text, code)
    if span is None:
        return None
    start = text.count('\n', 0, span[0])
    end = text.count('\n', 0, span[1]) + 1
    lines = text.splitlines()
    return '\n'.join(f'{i+1}: {lines[i]}' for i in range(max(0, start-extra), min(len(lines), end+extra)))


PROMPT = '''Review this Java specification against the supplied VERIFIED LOCAL REPOSITORY SOURCE.
The target implementation is the authority, including unusual behavior and apparent bugs.
Dependency implementations may establish observable effects only where actually called.
Find concrete false claims, incorrect guards/order/nullability/mutations/returns/exceptions,
and material omitted behavior needed to distinguish this implementation. Do not demand
an exhaustive restatement of every statement. Do not report stylistic issues or penalize
conservative None sections solely because incidental dereference failures are possible.
Follow catches, early returns, prior mutations, aliases, and pre/post increment carefully.
Do not infer caller obligations from ordinary use or from a throws declaration.
Every issue must quote the exact erroneous spec text and exact source evidence with file/line.
If more repository context is needed, put a precise repository search in needs_context,
rather than inventing behavior. Ignore documentation or tests that contradict source.
Output JSON only: {"issues": [{"severity":"error|material_omission",
"spec_quote":"...", "explanation":"...", "source_file":"...", "source_line":123,
"source_quote":"...", "replacement":"minimal corrected text"}],
"needs_context":["..."], "notes":"brief review coverage"}.
Do not write a whole new specification.'''


def main():
    OUT.mkdir(exist_ok=True)
    key = os.environ.get('GPT_API_KEY') or os.environ.get('OPENAI_API_KEY')
    if not key:
        for line in Path('/tmp/adver_gpt6_luna.env').read_text().splitlines():
            parts = shlex.split(line)
            if parts and parts[0] == 'export':
                parts.pop(0)
            if parts and parts[0].startswith('OPENAI_API_KEY='):
                key = parts[0].split('=', 1)[1]
    client = OpenAI(api_key=key, base_url='https://api.agicto.cn/v1', timeout=240)
    jobs = []
    for project in PROJECTS:
        for index, entry in enumerate(json.loads((BASE / f'{project}_specification.json').read_text())):
            jobs.append((project, index, entry))

    def review(job):
        project, index, entry = job
        output = OUT / f'{project}_{index:03d}.json'
        if output.exists() and not json.loads(output.read_text()).get('error'):
            return
        repo = ROOT / 'projects' / {'leaf':'thymeleaf','parquet':'parquet-java'}.get(project, project)
        target = repo / entry['src_file']
        code = numbered_source(target, entry['code'], extra=20)
        if code is None:
            raise ValueError(f'Target source mismatch: {project}/{index}')
        evidence = [{'file':entry['src_file'], 'code':code}]
        budget = 22000
        for item in entry.get('dependencies', []) + entry.get('related_types', []):
            if not isinstance(item, dict):
                continue
            file = item.get('file', '')
            snippet = item.get('code', '')
            path = repo / file
            if not file or not snippet or not path.is_file():
                continue
            source = numbered_source(path, snippet)
            if source and len(source) <= budget:
                evidence.append({'file':file, 'code':source})
                budget -= len(source)
        payload = dict(target=dict(file=entry['src_file'], method_key=entry['method_key'],
                       full_class_name=entry.get('full_class_name')), specification=entry['specification'],
                       verified_repository_source=evidence)
        result = dict(project=project,index=index,name=entry['name'],src_file=entry['src_file'])
        try:
            response = client.chat.completions.create(model='gpt-6-luna', temperature=0,
                max_tokens=7000, response_format={'type':'json_object'},
                messages=[{'role':'system','content':PROMPT},
                          {'role':'user','content':json.dumps(payload,ensure_ascii=False)}])
            audit = json.loads(response.choices[0].message.content)
            if not isinstance(audit.get('issues'), list):
                raise ValueError('Missing issues list')
            result.update(audit)
        except Exception as exc:
            result['error'] = str(exc)
        output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        print(project,index,entry['name'],len(result.get('issues',[])),result.get('error',''),flush=True)

    print('Reviewing 73 targets against projects/ source; 5 workers',flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        list(executor.map(review,jobs))


if __name__ == '__main__':
    main()
