#!/usr/bin/env python3
"""Sample a static CC/fan-out grid without reading model evaluation results."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from collections import defaultdict
from pathlib import Path


LEVELS = ("low", "medium", "high")


def quantiles(values: list[int]) -> tuple[int, int]:
    ordered = sorted(values)
    return tuple(ordered[math.ceil(len(ordered) * p / 3) - 1] for p in (1, 2))


def level(value: int, cuts: tuple[int, int]) -> int:
    return 0 if value <= cuts[0] else 1 if value <= cuts[1] else 2


def load_candidates(directory: Path) -> tuple[list[dict], dict[str, str]]:
    candidates = []
    hashes = {}
    seen = set()
    for path in sorted(directory.glob("*.json")):
        if path.stem.endswith("_specification"):
            continue
        hashes[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
        records = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            raise ValueError(f"Expected a JSON list: {path}")
        for index, record in enumerate(records):
            project = Path(record["project_root"]).name
            identity = tuple(str(record.get(key, "")) for key in (
                "src_file", "name", "start_line", "end_line", "full_class_name",
                "method_key",
            ))
            key = (project, *identity)
            if key in seen:
                raise ValueError(f"Duplicate target: {key}")
            seen.add(key)
            metrics = {key: record[key] for key in (
                "loc", "complexity", "loose_project_outgoing_degree",
            )}
            if any(type(value) is not int or value < 0 for value in metrics.values()):
                raise ValueError(f"Invalid static metrics: {path}:{index}")
            candidates.append({
                "project": project,
                "input_file": str(path),
                "input_index": index,
                "name": record["name"],
                "src_file": record["src_file"],
                "start_line": record.get("start_line"),
                "identity": list(identity),
                **metrics,
            })
    if not candidates:
        raise ValueError(f"No candidates: {directory}")
    return candidates, hashes


def sample_cell(rows: list[dict], count: int, rng: random.Random) -> list[dict]:
    """Round-robin projects inside each cell, randomizing targets and order."""
    projects = defaultdict(list)
    for row in rows:
        projects[row["project"]].append(row)
    for project in sorted(projects):
        rng.shuffle(projects[project])
    selected = []
    while len(selected) < count:
        active = sorted(project for project, pool in projects.items() if pool)
        rng.shuffle(active)
        for project in active:
            selected.append(projects[project].pop())
            if len(selected) == count:
                break
    return selected


def build_manifest(directory: Path, count: int, seed: int) -> dict:
    rows, hashes = load_candidates(directory)
    cc = quantiles([row["complexity"] for row in rows])
    fanout = quantiles([row["loose_project_outgoing_degree"] for row in rows])
    cells = {(i, j): [] for i in range(3) for j in range(3)}
    for row in rows:
        i = level(row["complexity"], cc)
        j = level(row["loose_project_outgoing_degree"], fanout)
        row.update(cc_level=LEVELS[i], fanout_level=LEVELS[j])
        cells[i, j].append(row)
    shortages = {str(key): len(pool) for key, pool in cells.items() if len(pool) < count}
    if shortages:
        raise ValueError(
            f"{directory}: cells below quota {count}: {shortages}; "
            "reduce --per-cell or expand the static candidate pool"
        )
    rng = random.Random(seed)
    selected = [row for pool in cells.values() for row in sample_cell(pool, count, rng)]
    return {
        "candidate_root": str(directory),
        "input_sha256": hashes,
        "seed": seed,
        "per_cell": count,
        "quantile_method": "nearest-rank: ceil(n*p), p=1/3,2/3",
        "interval_rule": "low <= q1; q1 < medium <= q2; high > q2",
        "cc_cutpoints": cc,
        "fanout_cutpoints": fanout,
        "candidate_count": len(rows),
        "candidate_counts": [[len(cells[i, j]) for j in range(3)] for i in range(3)],
        "selected_count": len(selected),
        "sampling": "seeded project round-robin within each cell; no global project cap",
        "selected": selected,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--languages", nargs="+", default=["python", "java", "js"])
    parser.add_argument("--per-cell", type=int, default=6)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.per_cell < 1:
        parser.error("--per-cell must be positive")
    manifests = {language: build_manifest(
        args.dataset_root / language, args.per_cell, args.seed,
    ) for language in args.languages}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for language, manifest in manifests.items():
        path = args.output_dir / f"{language}_manifest.json"
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{language}: {manifest['candidate_count']} candidates, "
              f"{manifest['selected_count']} selected; "
              f"CC={manifest['cc_cutpoints']}, fan-out={manifest['fanout_cutpoints']}; {path}")


if __name__ == "__main__":
    main()
