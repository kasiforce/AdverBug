"""Shared project-relative sampling policy for Python and Java targets."""
import random

DEFAULT_MIN_LLOC = 50
RANK_METRICS = {'cc': 'complexity', 'fanout': 'loose_project_outgoing_degree',
                'mnd': 'mnd', 'max_bpc': 'max_bpc'}


def rank_and_sample(records, quota=10, seed=42):
    n = len(records)
    for label, key in RANK_METRICS.items():
        ordered = sorted(records, key=lambda m: m[key])
        i = 0
        while i < n:
            j = i + 1
            while j < n and ordered[j][key] == ordered[i][key]:
                j += 1
            value = ((i + 1 + j) / 2 - 1) / (n - 1) if n > 1 else .5
            for m in ordered[i:j]:
                m[label + '_percentile'] = value
            i = j
    for m in records:
        m['complexity_score'] = sum(m[k + '_percentile'] for k in RANK_METRICS) / len(RANK_METRICS)
    rng = random.Random(seed)
    ordered = sorted(records, key=lambda m: (m['src_file'], m['start_line'], m['name'] or '', m.get('callable_start_byte', 0)))
    rng.shuffle(ordered)
    ordered.sort(key=lambda m: m['complexity_score'])
    q, r = divmod(n, 3)
    tiers, selected, start = {}, [], 0
    for i, tier in enumerate(('low', 'medium', 'high')):
        size = q + int(i < r)
        members = ordered[start:start + size]
        start += size
        tiers[tier] = members
        for m in members:
            m['complexity_tier'] = tier
        selected.extend(rng.sample(members, min(quota, size)))
    return selected, tiers
