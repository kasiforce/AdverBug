"""Append a 20-function generation batch using the existing JS runner unchanged."""
import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import run_js_lloc50_adverbug as runner

BASE = runner.ROOT / 'test_results/lloc50_cross_language'
OUT = BASE / 'history/javascript/lloc50_retry20_20261218'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = OUT / 'manifest.json'
    if not manifest.exists():
        groups = {}
        for project in runner.IMAGES:
            accepted = {(r['src_file'], r['name'], r['start_line']) for r in runner.read(BASE/'js'/project/'final_results.json')}
            data = runner.read(runner.SPECS/f'{project}_specification.json')
            groups[project] = [(i, e) for i,e in enumerate(data)
                              if (e['src_file'],e['name'],e['start_line']) not in accepted]
        selected = []
        while len(selected) < 20:
            for project, entries in groups.items():
                if entries and len(selected)<20:
                    index, entry = entries.pop(0)
                    selected.append(dict(project=project,index=index,name=entry['name'],
                                         src_file=entry['src_file'],start_line=entry['start_line']))
        runner.save(manifest,dict(selection='round_robin_projects_then_original_index',
                                  attempts_per_function=3, functions=selected))
    selected = runner.read(manifest)['functions']
    jobs = []
    for item in selected:
        project,index = item['project'],item['index']
        directory = OUT/project/f'entry_{index:03d}'
        directory.mkdir(parents=True,exist_ok=True)
        entry = runner.read(runner.SPECS/f'{project}_specification.json')[index]
        runner.save(directory/'input.json',[entry])
        jobs.append((project,index,directory))
    key,endpoint = runner.resolve_credentials()
    assert key and endpoint.rstrip('/') == 'https://api.agicto.cn/v1'
    os.environ.update(GPT_API_KEY=key,GPT_API_ENDPOINT=endpoint)
    print('Selected',len(jobs),'functions',flush=True)
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(runner.run,jobs))
    summary = dict(Counter(runner.read(d/'status.json')['outcome'] for _,_,d in jobs))
    runner.save(OUT/'summary.json',summary)
    print(summary,flush=True)


if __name__=='__main__':
    main()
