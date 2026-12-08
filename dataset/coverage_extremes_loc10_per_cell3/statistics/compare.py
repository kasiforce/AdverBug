"""Compare static metrics of old targets, new candidates and new samples."""
import csv
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUTPUT = Path(__file__).resolve().parent
BASE = ROOT / 'dataset/coverage_extremes_loc10_per_cell3'
METRICS = {
    'loc': '函数行数（提取器 LOC）',
    'complexity': '圈复杂度 CC',
    'loose_project_outgoing_degree': '宽松项目内调用出度',
    'project_outgoing_degree': '严格项目内调用出度',
    'outgoing_degree': '原始调用指标 outgoing_degree',
    'param_count': '参数数量',
}
SETS = [('old', '旧数据集'), ('candidates', '新候选池'), ('new', '新抽样数据集')]


def quantile(values, p):
    values = sorted(values)
    position = (len(values) - 1) * p
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    return values[lower] + (values[upper] - values[lower]) * (position - lower)


def identity(row):
    return row['src_file'], row['name'], row.get('start_line'), row.get('full_class_name')


def main():
    summary = []
    raw = []
    datasets = {}
    sources = {}
    for project, language in [('scikit', 'python'), ('imba', 'js')]:
        paths = {
            'old': ROOT / 'dataset/loc_ge_100_out_3_loose' / language / f'{project}.json',
            'candidates': BASE / 'candidates' / language / f'{project}.json',
            'new': BASE / 'sample/selected' / language / f'{project}.json',
        }
        datasets[project] = {}
        sources[project] = {key: str(path.relative_to(ROOT)) for key, path in paths.items()}
        for group, path in paths.items():
            rows = json.loads(path.read_text())
            datasets[project][group] = rows
            for row in rows:
                raw.append({'project': project, 'dataset': group, 'src_file': row['src_file'],
                            'name': row['name'], 'start_line': row.get('start_line'),
                            'full_class_name': row.get('full_class_name'),
                            **{metric: row.get(metric) for metric in METRICS}})
            for metric in METRICS:
                values = [row[metric] for row in rows if row.get(metric) is not None]
                result = {'project': project, 'dataset': group, 'metric': metric,
                          'total': len(rows), 'available': len(values)}
                if values:
                    result.update(mean=statistics.mean(values), median=statistics.median(values),
                                  min=min(values), q1=quantile(values, .25), q3=quantile(values, .75),
                                  p90=quantile(values, .9), max=max(values),
                                  population_std=statistics.pstdev(values))
                summary.append(result)
    for filename, rows in [('metric_summary.csv', summary), ('function_metrics.csv', raw)]:
        fields = list(dict.fromkeys(key for row in rows for key in row))
        with (OUTPUT / filename).open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
    (OUTPUT / 'statistics.json').write_text(json.dumps({'sources': sources, 'metrics': summary},
                                                     ensure_ascii=False, indent=2) + '\n')
    text = ['# 新旧函数数据集静态指标比较', '',
            '按项目比较旧目标、新候选池与新抽样目标。新抽样使用项目内 CC 与宽松项目内出度的三分位点，每格最多 3 个，种子 42。', '',
            '行数使用 JSON 中的 loc，不能直接等同于覆盖工具的可执行行数。宽松项目内出度等于唯一解析目标数加未消歧候选调用点数，严格出度仅包含唯一解析的不同目标。outgoing_degree 是提取器保存的另一种原始调用指标，单独列出。参数数量缺失时记为缺失。', '',
            'Q1、Q3 和 P90 使用排序位置 (n−1)p 的线性插值；它们用于描述分布，区别于抽样器的 nearest-rank 三分位点。标准差使用总体标准差。', '']
    for project in datasets:
        text += [f'## {project}', '', '|数据集|函数数|LOC ≥100|CC >10|CC ≥20|宽松出度 =0|',
                 '|---|---:|---:|---:|---:|---:|']
        for key, label in SETS:
            rows = datasets[project][key]
            counts = [sum(r['loc'] >= 100 for r in rows), sum(r['complexity'] > 10 for r in rows),
                      sum(r['complexity'] >= 20 for r in rows), sum(r['loose_project_outgoing_degree'] == 0 for r in rows)]
            text.append(f'|{label}|{len(rows)}|' + '|'.join(f'{n}（{n/len(rows):.1%}）' for n in counts) + '|')
        old_ids = {identity(r) for r in datasets[project]['old']}
        new_ids = {identity(r) for r in datasets[project]['new']}
        candidate_ids = {identity(r) for r in datasets[project]['candidates']}
        text += ['', f'新旧入选目标重合 {len(old_ids & new_ids)} 个；旧目标中 {len(old_ids & candidate_ids)}/{len(old_ids)} 个仍在新候选池内。按源码路径、函数名、起始行和所属类型识别。', '',
                 '|指标|数据集|有效数|均值|最小值|Q1|中位数|Q3|P90|最大值|总体标准差|',
                 '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for metric, label in METRICS.items():
            for key, group in SETS:
                s = next(r for r in summary if r['project'] == project and r['dataset'] == key and r['metric'] == metric)
                cells = [f'{s[k]:.2f}' if k in s else '—' for k in ['mean', 'min', 'q1', 'median', 'q3', 'p90', 'max', 'population_std']]
                text.append(f'|{label}|{group}|{s["available"]}|' + '|'.join(cells) + '|')
        text += ['', '|分布区间|旧目标|新候选池|新目标|', '|---|---:|---:|---:|']
        bins = [('LOC 10–24', 'loc', 10, 25), ('LOC 25–49', 'loc', 25, 50),
                ('LOC 50–99', 'loc', 50, 100), ('LOC ≥100', 'loc', 100, float('inf')),
                ('CC 1–5', 'complexity', 1, 6), ('CC 6–10', 'complexity', 6, 11),
                ('CC 11–20', 'complexity', 11, 21), ('CC >20', 'complexity', 21, float('inf'))]
        for label, metric, low, high in bins:
            text.append('|' + label + '|' + '|'.join(str(sum(low <= r[metric] < high for r in datasets[project][key])) for key, _ in SETS) + '|')
        text += ['', '输入文件', ''] + [f'- {group} `{sources[project][key]}`' for key, group in SETS] + ['']
    text += ['## 解释范围', '',
             '本次比较描述筛选和抽样后静态指标的变化。旧目标由 LOC≥100、CC≥10、宽松项目内出度≥3 的门槛选出；新候选池放宽至 LOC≥10、CC≥1、宽松出度≥0。新九格标签采用项目内部的相对分位点，不能保证高层具有高绝对复杂度。', '',
             '现有新目标的评估与旧目标不是相同函数集合的配对比较，静态分布变化不足以单独证明覆盖率变化的原因。imba 的评估还包含框架不兼容和动态打包影响覆盖映射的问题，覆盖值需要结合日志解读。', '',
             '完整精度见 statistics.json 和 metric_summary.csv，逐函数值见 function_metrics.csv。从仓库根目录运行 python dataset/coverage_extremes_loc10_per_cell3/statistics/compare.py 可重新生成本报告。', '']
    (OUTPUT / 'summary.md').write_text('\n'.join(text), encoding='utf-8')
    for s in summary:
        if s['dataset'] != 'candidates' and s['metric'] in ['loc', 'complexity', 'loose_project_outgoing_degree']:
            print(s['project'], s['dataset'], s['metric'], 'n', s['available'], 'mean', round(s['mean'], 2),
                  'median', s['median'], 'range', (s['min'], s['max']))


if __name__ == '__main__':
    main()
