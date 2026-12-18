"""Regression checks for the shared two-metric selection policy."""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'extract_functions'))
from benchmark_sampling import LEGACY_RANK_METRICS, RANK_METRICS, rank_and_sample


def test_structural_metrics_do_not_affect_default_selection():
    records = [dict(src_file='sample', start_line=i, name=f'f{i}',
                    complexity=i % 11, loose_project_outgoing_degree=i % 7,
                    mnd=i, max_bpc=60-i) for i in range(60)]
    changed = copy.deepcopy(records)
    for row in changed:
        row['mnd'] = 1000-row['mnd']
        row['max_bpc'] *= row['start_line']
    selected, tiers = rank_and_sample(records)
    changed_selected, changed_tiers = rank_and_sample(changed)
    assert RANK_METRICS == {'cc': 'complexity', 'fanout': 'loose_project_outgoing_degree'}
    assert [r['name'] for r in selected] == [r['name'] for r in changed_selected]
    assert {k: [r['name'] for r in v] for k, v in tiers.items()} == {
        k: [r['name'] for r in v] for k, v in changed_tiers.items()}
    for row in records:
        assert row['complexity_score'] == (row['cc_percentile']+row['fanout_percentile'])/2
        assert 'mnd_percentile' not in row and 'max_bpc_percentile' not in row


def test_default_requires_only_two_metrics_and_legacy_remains_explicit():
    rows = [dict(src_file='sample', start_line=i, name=f'f{i}', complexity=i,
                 loose_project_outgoing_degree=i, mnd=2-i, max_bpc=2-i) for i in range(3)]
    minimal = [{k: v for k, v in row.items() if k not in {'mnd', 'max_bpc'}} for row in rows]
    selected, _ = rank_and_sample(minimal)
    assert len(selected) == 3
    assert [r['complexity_score'] for r in minimal] == [0, .5, 1]
    rank_and_sample(rows, metrics=LEGACY_RANK_METRICS)
    assert all(row['complexity_score'] == .5 for row in rows)
