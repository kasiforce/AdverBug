"""Generate JavaScript specifications, resuming from validated results."""
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from generate_python_lloc50_specs import ROOT, FullSourceGenerator, save
from run_python_lloc50_adverbug import resolve_credentials

SOURCE = ROOT / 'dataset/lloc50_cross_language/js'
OUTPUT = SOURCE.parent / 'js_adverbug_20261216'
OLD = ROOT / 'dataset/loc_ge_100_out_3_loose/js'
MODEL = 'gpt-6-luna'


def valid(row):
    spec = row.get('specification') or ''
    sections = FullSourceGenerator.REQUIRED_SPEC_SECTIONS
    positions = [spec.find(s) for s in sections]
    return (row.get('specification_status') == 'ok' and min(positions) >= 0
            and positions == sorted(positions))


def main():
    OUTPUT.mkdir(exist_ok=True)
    records, reused, jobs = {}, {}, []
    for source in sorted(SOURCE.glob('*.json')):
        if source.name.endswith(('.candidates.json', '.command.json', '.diagnostics.json')):
            continue
        dest = OUTPUT / f'{source.stem}_specification.json'
        original = json.loads(source.read_text())
        rows = json.loads(dest.read_text()) if dest.exists() else original
        assert len(rows) == len(original)
        records[dest] = rows
        old = json.loads((OLD / dest.name).read_text())
        reused[dest] = 0
        for i, row in enumerate(rows):
            assert all(row[k] == v for k, v in original[i].items())
            matches = [r for r in old if valid(r) and all(
                row.get(k) == r.get(k) for k in ('name', 'code', 'src_file', 'class_name'))]
            if len(matches) == 1:
                # Preserve reviewed specifications when resuming.
                if not valid(row):
                    row.update(specification=matches[0]['specification'], specification_status='ok')
                reused[dest] += 1
            elif not valid(row):
                jobs.append((dest, i, row))
        save(dest, rows)
    print('Reused', sum(reused.values()), 'pending', len(jobs), flush=True)
    if jobs:
        key, endpoint = resolve_credentials()
        if not key:
            write_summary(records, reused)
            raise SystemExit('Missing Agicto GPT_API_KEY')
        if endpoint.rstrip('/') != 'https://api.agicto.cn/v1':
            raise SystemExit('Expected Agicto endpoint')
        generator = FullSourceGenerator(api_key=key, model=MODEL,
            base_url=endpoint,
            timeout=180, max_output_tokens=6000, max_retries=3)

        def generate(job):
            dest, i, row = job
            prompt = generator.generate_test_prompt(row)
            spec = generator.call_llm(prompt)
            spec = re.sub(r'^\s*(?:#{1,6}\s*)?(?:\*\*)?(Functional Description|Args|Returns|Preconditions|Postconditions|Invariants|Exception):(?:\*\*)?\s*$',
                          r'\1:', spec, flags=re.M)
            return dest, i, dict(row, specification=spec, specification_status='ok')

        def store(result):
            dest, i, row = result
            assert valid(row)
            records[dest][i] = row
            save(dest, records[dest])
            print(dest.name, i, 'ok', flush=True)

        store(generate(jobs[0]))
        with ThreadPoolExecutor(max_workers=6) as pool:
            for future in as_completed([pool.submit(generate, job) for job in jobs[1:]]):
                try:
                    store(future.result())
                except Exception as exc:
                    print(type(exc).__name__, flush=True)
    write_summary(records, reused)
    assert all(valid(row) for rows in records.values() for row in rows)


def write_summary(records, reused):
    projects = []
    for dest, rows in records.items():
        ok = sum(map(valid, rows))
        projects.append(dict(file=dest.name, total=len(rows), successful=ok,
                             reused=reused[dest], newly_generated=ok-reused[dest],
                             failed=len(rows)-ok, sha256=hashlib.sha256(dest.read_bytes()).hexdigest()))
    save(OUTPUT / 'specification_generation_summary.json',
         dict(model=MODEL, reuse_source=str(OLD.relative_to(ROOT)), projects=projects))
if __name__ == '__main__':
    main()
