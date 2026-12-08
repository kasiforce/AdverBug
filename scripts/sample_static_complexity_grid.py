#!/usr/bin/env python3
"""Sample a separate static CC/fan-out grid for every project."""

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
    if not values:
        raise ValueError("Cannot compute cutpoints for an empty project")
    ordered = sorted(values)
    return ordered[math.ceil(len(ordered) / 3) - 1], ordered[math.ceil(2 * len(ordered) / 3) - 1]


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
            key = (record["project_root"], *identity)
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
                "project_root": record["project_root"],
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


def build_project_manifest(
    rows: list[dict], count: int, seed: int, stratification: str = "project-quantile",
    loc_stratified: bool = False,
) -> dict:
    if count < 1:
        raise ValueError("Per-cell quota must be positive")
    if loc_stratified and (count % 3 or any(row["loc"] < 10 for row in rows)):
        raise ValueError("LOC stratification requires LOC >= 10 and a quota divisible by 3")
    project_root = rows[0]["project_root"]
    # Independent random streams: adding another project does not change this one.
    project_seed = int.from_bytes(
        hashlib.sha256(f"{seed}:{project_root}".encode()).digest(), "big"
    )
    rng = random.Random(project_seed)
    if stratification not in ("fixed", "project-quantile"):
        raise ValueError(f"Unknown stratification: {stratification}")
    cc = (10, 20) if stratification == "fixed" else quantiles([row["complexity"] for row in rows])
    fanout = (2, 5) if stratification == "fixed" else quantiles(
        [row["loose_project_outgoing_degree"] for row in rows]
    )
    cells = {(i, j): [] for i in range(3) for j in range(3)}
    for row in rows:
        i = level(row["complexity"], cc)
        j = level(row["loose_project_outgoing_degree"], fanout)
        row.update(cc_level=LEVELS[i], fanout_level=LEVELS[j])
        cells[i, j].append(row)
    selected = []
    selected_counts = [[0] * 3 for _ in range(3)]
    shortages = []
    loc_cells = []
    for (i, j), pool in cells.items():
        size = min(count, len(pool))
        if loc_stratified:
            loc_cuts = quantiles([row["loc"] for row in pool]) if pool else None
            for row in pool:
                row["loc_level"] = LEVELS[level(row["loc"], loc_cuts)]
            chosen = []
            bins = [[row for row in pool if row["loc_level"] == label] for label in LEVELS]
            for items in bins:
                chosen.extend(rng.sample(items, min(count // 3, len(items))))
            initial_counts = [sum(row["loc_level"] == label for row in chosen) for label in LEVELS]
            chosen_ids = {tuple(row["identity"]) for row in chosen}
            remaining = [row for row in pool if tuple(row["identity"]) not in chosen_ids]
            backfill = rng.sample(remaining, size - len(chosen))
            chosen.extend(backfill)
            loc_cells.append({
                "cc_level": LEVELS[i], "fanout_level": LEVELS[j],
                "loc_cutpoints": loc_cuts,
                "tied_cutpoints": loc_cuts[0] == loc_cuts[1] if loc_cuts else None,
                "actual_loc_ranges": [
                    [min(row["loc"] for row in items), max(row["loc"] for row in items)]
                    if items else None for items in bins
                ],
                "loc_order": LEVELS, "requested_per_loc_layer": count // 3,
                "candidate_counts": [len(items) for items in bins],
                "initial_counts": initial_counts,
                "backfill_counts": [sum(row["loc_level"] == label for row in backfill) for label in LEVELS],
                "selected_counts": [sum(row["loc_level"] == label for row in chosen) for label in LEVELS],
            })
        else:
            chosen = rng.sample(pool, size) if size < len(pool) else list(pool)
        selected.extend(chosen)
        selected_counts[i][j] = size
        if len(pool) < count:
            shortages.append({
                "cc_level": LEVELS[i], "fanout_level": LEVELS[j],
                "available": len(pool), "requested": count, "shortfall": count - len(pool),
            })
    return {
        "project": rows[0]["project"],
        "project_root": project_root,
        "cc_cutpoints": cc,
        "fanout_cutpoints": fanout,
        "tied_cutpoints": {"cc": cc[0] == cc[1], "fanout": fanout[0] == fanout[1]},
        "candidate_count": len(rows),
        "candidate_counts": [[len(cells[i, j]) for j in range(3)] for i in range(3)],
        "requested_count": 9 * count,
        "selected_count": len(selected),
        "selected_counts": selected_counts,
        "shortfalls": shortages,
        "loc_cells": loc_cells,
        "candidates": rows,
        "selected": selected,
    }


def build_manifest(
    directory: Path, count: int, seed: int, stratification: str = "project-quantile",
    loc_stratified: bool = False,
) -> dict:
    rows, hashes = load_candidates(directory)
    projects = defaultdict(list)
    for row in rows:
        projects[row["project_root"]].append(row)
    manifests = [
        build_project_manifest(projects[key], count, seed, stratification, loc_stratified)
        for key in sorted(projects)
    ]
    return {
        "schema_version": 4,
        "stratification_scope": "project",
        "stratification_method": stratification,
        "fanout_metric": "loose_project_outgoing_degree",
        "loc_stratification": ({
            "scope": "project/grid cell",
            "minimum_loc": 10,
            "quantile_method": "nearest-rank: ceil(n*p), p=1/3,2/3",
            "interval_rule": "low <= q1; q1 < medium <= q2; high > q2; equal values stay together",
            "allocation": "equal quota per LOC layer; fill shortages from remaining candidates in the same grid cell",
        } if loc_stratified else None),
        "candidate_root": str(directory),
        "input_sha256": hashes,
        "seed": seed,
        "per_cell": count,
        "quantile_method": (
            None if stratification == "fixed"
            else "nearest-rank: ceil(n*p), p=1/3,2/3"
        ),
        "interval_rule": "low <= cut1; cut1 < medium <= cut2; high > cut2; equal values stay together",
        "sampling": "uniform without replacement within each project/cell",
        "shortage_policy": "keep all available; do not backfill from other cells",
        "matrix_axes": {"rows": "cc_level", "columns": "fanout_level", "order": LEVELS},
        "candidate_count": len(rows),
        "selected_count": sum(project["selected_count"] for project in manifests),
        "projects": manifests,
    }


def write_selected_datasets(manifest: dict, directory: Path) -> None:
    """Export original records unchanged; labels and provenance live in the manifest."""
    indices = {path: set() for path in manifest["input_sha256"]}
    for project in manifest["projects"]:
        for row in project["selected"]:
            indices[row["input_file"]].add(row["input_index"])
    directory.mkdir(parents=True, exist_ok=True)
    for filename, selected in indices.items():
        source = Path(filename)
        target = directory / source.name
        if source.resolve() == target.resolve():
            raise ValueError(f"Refusing to overwrite input: {source}")
        content = source.read_bytes()
        if hashlib.sha256(content).hexdigest() != manifest["input_sha256"][filename]:
            raise ValueError(f"Candidate file changed during sampling: {source}")
        records = json.loads(content)
        target.write_text(json.dumps(
            [record for index, record in enumerate(records) if index in selected],
            ensure_ascii=False, indent=2,
        ) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--languages", nargs="+", default=["python", "java", "js"])
    parser.add_argument("--per-cell", type=int, default=6)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--loc-stratified", action="store_true",
                        help="Within each project/grid cell sample LOC terciles equally; backfill within cell")
    parser.add_argument(
        "--stratification", choices=("fixed", "project-quantile"), default="project-quantile",
        help="fixed: CC 1–10/11–20/>20; loose fanout 0–2/3–5/>5",
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.per_cell < 1:
        parser.error("--per-cell must be positive")
    if args.loc_stratified and args.per_cell % 3:
        parser.error("--loc-stratified requires --per-cell divisible by 3")
    manifests = {language: build_manifest(
        args.dataset_root / language, args.per_cell, args.seed, args.stratification, args.loc_stratified,
    ) for language in args.languages}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for language, manifest in manifests.items():
        write_selected_datasets(manifest, args.output_dir / "selected" / language)
        path = args.output_dir / f"{language}_manifest.json"
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{language}: {manifest['candidate_count']} candidates, "
              f"{manifest['selected_count']} selected; "
              f"{len(manifest['projects'])} projects; {path}")
        for project in manifest["projects"]:
            print(f"  {project['project']}: CC={project['cc_cutpoints']}, "
                  f"fan-out={project['fanout_cutpoints']}; "
                  f"{project['selected_count']}/{project['requested_count']} selected; "
                  f"{len(project['shortfalls'])} cells below quota")


if __name__ == "__main__":
    main()
