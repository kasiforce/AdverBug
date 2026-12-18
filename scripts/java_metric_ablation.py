"""Replay Java sampling on frozen candidates with four versus a configurable metric subset."""
import argparse
import copy
import csv
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'extract_functions'))
from benchmark_sampling import LEGACY_RANK_METRICS as RANK_METRICS, rank_and_sample



def identity(m):
    return (m['src_file'], m['start_line'], m['name'], m.get('method_key', ''))


def replay(candidates, seed, quota, metrics):
    records = copy.deepcopy(candidates)
    # Extraction originally ranks absolute paths before writing relative paths.
    for m in records:
        m['src_file'] = str(Path(m['project_root']) / m['src_file'])
        for key in list(m):
            if key.endswith('_percentile'):
                del m[key]
    selected, _ = rank_and_sample(records, quota, seed, metrics)
    for m in records:
        m['src_file'] = Path(m['src_file']).relative_to(m['project_root']).as_posix()
    return selected, records


def overlap(a, b):
    a, b = {identity(m) for m in a}, {identity(m) for m in b}
    common = len(a & b)
    return dict(original=len(a), ablation=len(b), common=common,
                retention=common / len(a) if a else 1,
                jaccard=common / len(a | b) if a | b else 1)


def correlation(a, b):
    if len(a) < 2 or len(set(a)) < 2 or len(set(b)) < 2:
        return None
    ma, mb = statistics.mean(a), statistics.mean(b)
    return sum((x-ma)*(y-mb) for x, y in zip(a, b)) / math.sqrt(
        sum((x-ma)**2 for x in a) * sum((y-mb)**2 for y in b))


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--input-dir', type=Path, default=Path('dataset/lloc50_cross_language/java'))
    parser.add_argument('--metrics', nargs='+', choices=list(RANK_METRICS), default=['cc', 'fanout'])
    parser.add_argument('--output-dir', type=Path, default=Path('analysis_artifacts/java_metric_ablation'))
    args = parser.parse_args()
    ablation_metrics = {k: RANK_METRICS[k] for k in args.metrics}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    results, hashes = [], {}
    for path in sorted(args.input_dir.glob('*.candidates.json')):
        project = path.name.removesuffix('.candidates.json')
        candidates = json.loads(path.read_text())
        original_path = path.with_name(project + '.json')
        diagnostics_path = path.with_name(project + '.diagnostics.json')
        original = json.loads(original_path.read_text())
        diag = json.loads(diagnostics_path.read_text())
        for source in (path, original_path, diagnostics_path):
            hashes[str(source)] = hashlib.sha256(source.read_bytes()).hexdigest()
        seed = diag['seed']
        quota = max(diag['selected_sizes'].values())
        baseline, four = replay(candidates, seed, quota, RANK_METRICS)
        assert [identity(m) for m in baseline] == [identity(m) for m in original], project
        assert all(a['complexity_tier'] == b['complexity_tier'] for a, b in zip(baseline, original)), project
        selected, two = replay(candidates, seed, quota, ablation_metrics)
        row = dict(project=project, candidates=len(candidates), seed=seed, quota=quota,
                   baseline_reproduced=True, **overlap(original, selected))
        row['tier_unchanged'] = sum(a['complexity_tier'] == b['complexity_tier'] for a, b in zip(four, two))
        row['tier_unchanged_fraction'] = row['tier_unchanged'] / len(candidates)
        row['tier_overlap'] = {tier: overlap([m for m in original if m['complexity_tier'] == tier],
                                           [m for m in selected if m['complexity_tier'] == tier])
                               for tier in ('low', 'medium', 'high')}
        row['spearman'] = {f'{a}__{b}': correlation([m[a+'_percentile'] for m in four],
                                                   [m[b+'_percentile'] for m in four])
                           for a, b in [('cc', 'mnd'), ('cc', 'max_bpc'), ('cc', 'fanout'), ('mnd', 'max_bpc')]}
        values = [overlap(replay(candidates, s, quota, RANK_METRICS)[0],
                          replay(candidates, s, quota, ablation_metrics)[0])['retention'] for s in range(100)]
        row['seeds_0_99_retention'] = dict(mean=statistics.mean(values), min=min(values), max=max(values))
        selected_ids = {identity(m) for m in selected}
        original_ids = {identity(m) for m in original}
        for m in two:
            m['selected_original'] = identity(m) in original_ids
            m['selected_ablation'] = identity(m) in selected_ids
        (args.output_dir / (project+'.candidates.json')).write_text(json.dumps(two, ensure_ascii=False, indent=2)+'\n')
        (args.output_dir / (project+'.json')).write_text(json.dumps(selected, ensure_ascii=False, indent=2)+'\n')
        results.append(row)
    total = {k: sum(r[k] for r in results) for k in ('candidates', 'original', 'ablation', 'common', 'tier_unchanged')}
    total['retention'] = total['common']/total['original']
    total['jaccard'] = total['common']/(total['original']+total['ablation']-total['common'])
    report = dict(metrics_original=RANK_METRICS, metrics_ablation=ablation_metrics,
                  input_sha256=hashes, projects=results, total=total)
    (args.output_dir/'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    fields = ['project', 'candidates', 'original', 'ablation', 'common', 'retention', 'jaccard', 'tier_unchanged_fraction']
    with (args.output_dir/'summary.csv').open('w') as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(results)
    print(json.dumps(dict(total=total, projects=results), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
