"""Compare three metric ablations against four-metric replay on frozen pools."""
import argparse
import hashlib
import json
from pathlib import Path

from java_metric_ablation import RANK_METRICS, identity, overlap, replay

VARIANTS = {'no_mnd': ['cc', 'fanout', 'max_bpc'],
            'no_max_bpc': ['cc', 'fanout', 'mnd'],
            'cc_fanout': ['cc', 'fanout']}


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--output-dir', type=Path, default=Path('analysis_artifacts/cross_language_metric_ablation'))
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    report = {'policy': 'Replay four-metric baseline on current frozen candidates; quota=10; paired seeds 0..99',
              'variants': VARIANTS, 'languages': {}, 'inputs_sha256': {}}
    for language in ('python', 'js'):
        rows, skipped = [], []
        for path in sorted(Path('dataset/lloc50_cross_language', language).glob('*.candidates.json')):
            project = path.name.removesuffix('.candidates.json')
            saved_path = path.with_name(project+'.json')
            if not saved_path.exists():
                skipped.append({'project': project, 'reason': 'No saved selected dataset; outside active project set'})
                continue
            diag_path = path.with_name(project+'.diagnostics.json')
            for source in (path, saved_path, diag_path):
                report['inputs_sha256'][str(source)] = hashlib.sha256(source.read_bytes()).hexdigest()
            candidates = json.loads(path.read_text())
            saved = json.loads(saved_path.read_text())
            seed = json.loads(diag_path.read_text())['seed']
            baseline, four = replay(candidates, seed, 10, RANK_METRICS)
            assert len({identity(m) for m in candidates}) == len(candidates), project
            row = {'project': project, 'candidates': len(candidates), 'selected': len(baseline),
                   'seed': seed, 'saved_selected': len(saved),
                   'saved_order_reproduced': [identity(m) for m in baseline] == [identity(m) for m in saved],
                   'saved_vs_replay': overlap(saved, baseline), 'variants': {}}
            seeded_baselines = [replay(candidates, s, 10, RANK_METRICS)[0] for s in range(100)]
            for variant, labels in VARIANTS.items():
                metrics = {k: RANK_METRICS[k] for k in labels}
                selected, records = replay(candidates, seed, 10, metrics)
                result = overlap(baseline, selected)
                result['tier_unchanged'] = sum(a['complexity_tier'] == b['complexity_tier'] for a, b in zip(four, records))
                result['tier_overlap'] = {t: overlap([m for m in baseline if m['complexity_tier'] == t], [m for m in selected if m['complexity_tier'] == t]) for t in ('low', 'medium', 'high')}
                common_counts = [overlap(b, replay(candidates, s, 10, metrics)[0])['common'] for s, b in enumerate(seeded_baselines)]
                result['seeds_0_99_common'] = common_counts
                result['seeds_0_99_retention'] = {'mean': sum(common_counts)/100/len(baseline), 'min': min(common_counts)/len(baseline), 'max': max(common_counts)/len(baseline)}
                row['variants'][variant] = result
                dest = args.output_dir/language/variant
                dest.mkdir(parents=True, exist_ok=True)
                (dest/(project+'.json')).write_text(json.dumps(selected, ensure_ascii=False, indent=2)+'\n')
            rows.append(row)
        totals = {}
        for variant in VARIANTS:
            total = {'candidates': sum(r['candidates'] for r in rows), 'selected': sum(r['selected'] for r in rows),
                     'common': sum(r['variants'][variant]['common'] for r in rows),
                     'tier_unchanged': sum(r['variants'][variant]['tier_unchanged'] for r in rows)}
            total['retention'] = total['common']/total['selected']
            total['jaccard'] = total['common']/(2*total['selected']-total['common'])
            sampled = [r for r in rows if r['candidates'] > r['selected']]
            n = sum(r['selected'] for r in sampled)
            total['actually_sampled'] = {'projects': [r['project'] for r in sampled], 'selected': n,
                                        'common': sum(r['variants'][variant]['common'] for r in sampled)}
            total['actually_sampled']['retention'] = total['actually_sampled']['common']/n
            total['actually_sampled']['seeds_0_99_mean_retention'] = sum(sum(r['variants'][variant]['seeds_0_99_common']) for r in sampled)/100/n
            totals[variant] = total
        report['languages'][language] = {'projects': rows, 'skipped': skipped, 'totals': totals}
    (args.output_dir/'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({k: v['totals'] for k, v in report['languages'].items()}, indent=2))


if __name__ == '__main__':
    main()
