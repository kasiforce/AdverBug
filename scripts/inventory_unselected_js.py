"""Inventory saved JS filtering evidence without changing benchmark decisions."""
import csv
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / 'test_results/lloc50_cross_language'
OUT = ROOT / 'analysis_artifacts/lloc50_cross_language/js_unselected_inventory'


def read(path):
    return json.loads(path.read_text())


def reason(record):
    pairs = record.get('results', {})
    if any(p.get('status') == 'detected' for p in pairs.values()):
        return 'detected'
    validation = record.get('validation')
    if validation and not validation.get('is_valid_bug'):
        return 'semantic_rejected'
    if record.get('status') == 'confirmed':
        return 'confirmed_not_selected'
    for pair in pairs.values():
        run = pair.get('original', {})
        if pair.get('status') == 'invalid_baseline' or run.get('passed') is False:
            text = run.get('output', '')
            if run.get('load_error'):
                return 'baseline_load_error'
            if run.get('returncode') == -1 or 'timeout' in text.lower():
                return 'baseline_timeout'
            return 'baseline_failed'
    if len(pairs) < 2:
        return 'missing_suite'
    if not all(p.get('covered') for p in pairs.values()):
        return 'target_uncovered'
    if all(p.get('status') == 'survived' for p in pairs.values()):
        return 'needs_semantic_judge'
    return record.get('status', 'unknown')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    accepted = {r['replay_key'] for p in (BASE/'js').glob('*/final_results.json') for r in read(p)}
    independent_path = ROOT/'analysis_artifacts/lloc50_cross_language/js_candidate_detection/candidates.csv'
    with independent_path.open() as handle:
        independent = {r['key']:r for r in csv.DictReader(handle)}
    rows = []
    for p in sorted((BASE/'history/javascript/lloc50_reviewed_20261216').glob('*/entry_*/filter_stats.json')):
        entry = read(p.parent/'input.json')[0]
        for attempt in read(p)[0]['attempts']:
            if not attempt.get('bug_code'):
                continue
            key = f"javascript/{p.parent.parent.name}/{p.parent.name}/attempt_{attempt['attempt']:02d}"
            if key in accepted:
                continue
            paths = [BASE/'replay_js_setup'/key/'replay.json',
                     BASE/'replay_js_setup'/key/'incremental/result.json',
                     BASE/'js_second_suite'/key/'incremental/result.json']
            evidence = [(q,read(q)) for q in paths if q.exists()]
            # Later stages deliberately supersede earlier saved suites.
            if evidence:
                source, record = evidence[-1]
                category = reason(record)
                judge_path = source.parent/'judge.json'
                if judge_path.exists():
                    validation = read(judge_path).get('validation')
                    if validation:
                        category = 'semantic_valid_not_selected' if validation.get('is_valid_bug') else 'semantic_rejected'
            else:
                source, record, category = p, {}, 'no_saved_replay'
            tests = record.get('results', {})
            # Expose offline surviving variants separately, preserving the stage above.
            offline = BASE/'replay_js_runtime_offline/ passing_versions.json'.replace(' ', '')
            variants = [v for v in read(offline) if v['key']==key] if offline.exists() else []
            audit = independent[key]
            rows.append(dict(key=key, project=p.parent.parent.name, name=entry['name'],
                             initial=attempt['outcome'], category=category,
                             source=str(source.relative_to(ROOT)), offline_passing_variants=len(variants),
                             model_a_status=tests.get('model_a',{}).get('status','missing'),
                             model_b_status=tests.get('model_b',{}).get('status','missing'),
                             baseline_details=json.dumps({label:{k:pair.get('original',{}).get(k) for k in
                                 ('returncode','passed','total_cases','load_error','failure_kinds')}
                                 for label,pair in tests.items()},ensure_ascii=False),
                             deepseek=audit['deepseek_flash'], gpt=audit['gpt_6_luna'],
                             independent_detected=int(audit['detected'])))
    assert len(rows)==410
    with (OUT/'candidates.csv').open('w',newline='') as handle:
        writer=csv.DictWriter(handle,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    counts=Counter(r['category'] for r in rows)
    summary=dict(candidates=len(rows),functions=len({r['key'].rsplit('/',1)[0] for r in rows}),
                 categories=dict(counts),independent_detected=sum(r['independent_detected']>0 for r in rows),
                 by_project={p:dict(Counter(r['category'] for r in rows if r['project']==p))
                             for p in sorted({r['project'] for r in rows})})
    (OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
