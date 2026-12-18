"""Describe static metric changes after retaining only CC and fanout."""
import argparse
import csv
import hashlib
import json
import statistics
from pathlib import Path

from java_metric_ablation import RANK_METRICS, identity, replay

METRICS = ['complexity', 'loose_project_outgoing_degree', 'mnd', 'max_bpc', 'lloc']
OUTPUT = Path('analysis_artifacts/cross_language_metric_ablation/static_comparison')


def quantile(values, p):
    ordered = sorted(values)
    position = (len(ordered)-1)*p
    lo = int(position)
    hi = min(lo+1, len(ordered)-1)
    return ordered[lo] + (ordered[hi]-ordered[lo])*(position-lo)


def describe(records, metric):
    values = [m[metric] for m in records]
    return dict(count=len(values), mean=statistics.mean(values), std=statistics.pstdev(values),
                minimum=min(values), q1=quantile(values, .25), median=statistics.median(values),
                q3=quantile(values, .75), p90=quantile(values, .9), maximum=max(values))


def compare(original, new, language, project, comparison):
    rows = []
    for metric in METRICS:
        before, after = describe(original, metric), describe(new, metric)
        row = dict(comparison=comparison, language=language, project=project, metric=metric)
        row.update({'original_'+k: v for k, v in before.items()})
        row.update({'new_'+k: v for k, v in after.items()})
        for stat in ('mean', 'median', 'p90'):
            row[stat+'_delta'] = after[stat]-before[stat]
            row[stat+'_change_pct'] = 100*(after[stat]/before[stat]-1) if before[stat] else None
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--exclude-imba-inflate', action='store_true')
    parser.add_argument('--output-dir', type=Path, default=OUTPUT)
    args = parser.parse_args()
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    rows, hashes, audits = [], {}, []
    all_saved, all_replayed, all_new = [], [], []
    for language, folder in [('java', Path('analysis_artifacts/java_metric_ablation')),
                             ('python', Path('analysis_artifacts/cross_language_metric_ablation/python/cc_fanout')),
                             ('js', Path('analysis_artifacts/cross_language_metric_ablation/js/cc_fanout'))]:
        saved_language, replayed_language, new_language = [], [], []
        for path in sorted(Path('dataset/lloc50_cross_language', language).glob('*.candidates.json')):
            project = path.name.removesuffix('.candidates.json')
            saved_path, new_path = path.with_name(project+'.json'), folder/(project+'.json')
            if not saved_path.exists() or not new_path.exists():
                continue
            diagnostics_path = path.with_name(project+'.diagnostics.json')
            for source in (path, saved_path, new_path, diagnostics_path):
                hashes[str(source)] = hashlib.sha256(source.read_bytes()).hexdigest()
            saved, new, candidates = [json.loads(p.read_text()) for p in (saved_path, new_path, path)]
            seed = json.loads(diagnostics_path.read_text())['seed']
            baseline, _ = replay(candidates, seed, 10, RANK_METRICS)
            expected, _ = replay(candidates, seed, 10, {k: RANK_METRICS[k] for k in ('cc', 'fanout')})
            if args.exclude_imba_inflate and language == 'js' and project == 'imba':
                def keep(m):
                    return not (m.get('name') == 'inflate' and m.get('src_file') == 'packages/imba/polyfills/zlib/zlib-lib/inflate.js')
                expected = [m for m in expected if keep(m)]
                baseline = [m for m in baseline if keep(m)]
                assert all(keep(m) for m in new)
            assert [identity(m) for m in new] == [identity(m) for m in expected], (language, project)
            lookup = {identity(m): m for m in candidates}
            mismatches = []
            for m in saved:
                if identity(m) in lookup:
                    for metric in METRICS:
                        if m[metric] != lookup[identity(m)][metric]:
                            mismatches.append(dict(identity=identity(m), metric=metric))
            assert not mismatches, (language, project, mismatches)
            audits.append(dict(language=language, project=project, original_count=len(saved), new_count=len(new),
                               replayed_original_count=len(baseline), shared_metric_values_consistent=True))
            rows.extend(compare(saved, new, language, project, 'saved_original'))
            rows.extend(compare(baseline, new, language, project, 'replayed_original'))
            saved_language.extend(saved)
            replayed_language.extend(baseline)
            new_language.extend(new)
        rows.extend(compare(saved_language, new_language, language, 'ALL', 'saved_original'))
        rows.extend(compare(replayed_language, new_language, language, 'ALL', 'replayed_original'))
        all_saved.extend(saved_language)
        all_replayed.extend(replayed_language)
        all_new.extend(new_language)
    rows.extend(compare(all_saved, all_new, 'ALL', 'ALL', 'saved_original'))
    rows.extend(compare(all_replayed, all_new, 'ALL', 'ALL', 'replayed_original'))
    with (output/'metrics.csv').open('w') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (output/'summary.json').write_text(json.dumps(dict(rows=rows, audits=audits, input_sha256=hashes), ensure_ascii=False, indent=2)+'\n')
    original_count, new_count = len(all_saved), len(all_new)
    js_original = sum(a['original_count'] for a in audits if a['language'] == 'js')
    js_new = sum(a['new_count'] for a in audits if a['language'] == 'js')
    names = dict(complexity='圈复杂度', loose_project_outgoing_degree='项目内调用出度', mnd='最大嵌套深度', max_bpc='最大原子条件数', lloc='LLOC')
    lines = ['# 两指标新版数据集静态指标对比', '', '复现：`python scripts/compare_ablation_static_metrics.py' + (' --exclude-imba-inflate' if args.exclude_imba_inflate else '') + ' --output-dir ' + str(output) + '`。', '', f'新版仅以圈复杂度和项目内调用出度评分抽样。主对照为保存版原始数据集{original_count}个函数与新版{new_count}个函数，seed=42。原版Java/Python/JavaScript分别156/154/{js_original}个，新版分别156/154/{js_new}个。JavaScript两版数量差异来自历史清理与当前候选池重放的区别。' + (' 新版已删除Imba inflate（695 LLOC），不补选。敏感性检查的四指标重放基线也在抽样后删除此函数。PDF.js的A不在当前候选池和新版中。' if args.exclude_imba_inflate else ''), '', '指标使用原始静态值，不比较含义已经改变的complexity_score。所有保存版与候选池中共有函数的五项指标值一致，所有新版选中顺序均通过两指标重放及指定剔除规则核验。标准差为总体标准差，分位数用线性插值。']
    for comparison, title in [('saved_original', '与保存版原始数据集比较'), ('replayed_original', '敏感性检查：与当前候选池四指标重放基线比较')]:
        lines += ['', '## '+title, '', '| 语言 | 指标 | 均值 原→新 | 均值变化 | 中位数 原→新 | P90 原→新 |', '|---|---|---:|---:|---:|---:|']
        for r in rows:
            if r['comparison'] == comparison and r['project'] == 'ALL':
                lines.append(f"| {r['language']} | {names[r['metric']]} | {r['original_mean']:.2f} → {r['new_mean']:.2f} | {r['mean_change_pct']:+.1f}% | {r['original_median']:.2f} → {r['new_median']:.2f} | {r['original_p90']:.2f} → {r['new_p90']:.2f} |")
    lines += ['', 'metrics.csv和summary.json另含每项目结果、标准差、最小/最大值及Q1/Q3。三语言合并值按函数数加权，不能替代语言内比较；不同语言的度量规则、项目组成也不同。这里是一个固定seed的描述性对照，不能据此宣称统计显著性、测试难度变化或模型效果变化。三层都抽样的设计也不保证新版每项均值升高或降低。']
    (output/'report.md').write_text('\n'.join(lines)+'\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
