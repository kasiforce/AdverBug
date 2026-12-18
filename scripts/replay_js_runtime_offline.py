"""Offline comparison of saved JS tests and previously blocked runtime repairs."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from repair_js_baselines import runtime_candidates
from replay_lloc50_saved import OUT, classify, digest, execute, jobs, read, save
from AdverBug.adver_dual_js import trivial_test_violation
from AdverBug.repair_guard import repair_violation

BASE = OUT.with_name("replay_js_setup")
DEST = OUT.with_name("replay_js_runtime_offline")


def selected():
    for key, job in jobs(True):
        record = read(BASE / key / "replay.json")
        if record["status"] != "repair":
            continue
        name = key.rsplit("/", 1)[0]
        if any(p.exists() and read(p)["status"] == "confirmed"
               for p in (base / name / "decision.json" for base in (OUT, BASE))):
            continue
        yield from runtime_candidates(BASE, [(key, job, record)])


def variants(key, job):
    """Keep both suites paired with the same mutation; never reuse another attempt."""
    saved = read(BASE / key / "incremental/result.json")
    label = saved["actions"][-1][0]
    original = job["suites"][label]
    versions = {"baseline": job}
    checks = {}
    for base in (BASE, OUT):
        folder = base / key / "incremental"
        for path in sorted(folder.glob(f"{label}_[0-9].json")):
            text = read(path)
            reason = trivial_test_violation(text)
            if not reason and any(text.strip() == v["suites"][label].strip() for v in versions.values()):
                reason = "unchanged_or_duplicate"
            if not reason:
                reason = repair_violation("javascript", original, text, runtime=True)
            version = base.name + "_" + path.stem
            checks[version] = reason or "eligible"
            if not reason:
                versions[version] = dict(job, suites={**job["suites"], label: text})
    return versions, checks


def run(item):
    key, job, _ = item
    versions, checks = variants(key, job)
    folder = DEST / key
    folder.mkdir(parents=True, exist_ok=True)
    save(folder / "checks.json", checks)
    outcomes = {}
    for name, payload in versions.items():
        path = folder / (name + ".json")
        record = read(path) if path.exists() else {}
        if record.get("digest") != digest(payload):
            try:
                results = execute(payload, path.with_suffix(".log"))
            except RuntimeError as error:
                print(key, name, error, flush=True)
                outcomes[name] = "infrastructure_error"
                continue
            record = dict(digest=digest(payload), results=results, status=classify(results, None),
                          covered=all(pair["covered"] for pair in results.values()))
            save(path, record)
        outcomes[name] = record["status"]
    return key, outcomes


def summarize_candidates(outcomes):
    """Count each mutation once even when several saved versions pass."""
    candidates = []
    for key, versions in outcomes.items():
        for name, status in versions.items():
            if status not in ("missing_suite", "needs_judge"):
                continue
            record = read(DEST / key / (name + ".json"))
            candidates.append(dict(key=key, version=name, status=status,
                                   suites=sorted(record["results"]), covered=record["covered"]))
    save(DEST / "passing_versions.json", candidates)
    return {
        "passing_attempts": len({row["key"] for row in candidates}),
        "passing_functions": len({row["key"].rsplit("/", 1)[0] for row in candidates}),
        "passing_versions_with_coverage": sum(row["covered"] for row in candidates),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    tasks = list(selected())
    checks = Counter(v for key, job, _ in tasks for v in variants(key, job)[1].values())
    summary = dict(attempts=len(tasks), functions=len({k.rsplit("/", 1)[0] for k, _, _ in tasks}),
                   saved_repairs=checks)
    print(summary, flush=True)
    if not args.run:
        return
    outcomes = {}
    with ThreadPoolExecutor(args.workers) as pool:
        for key, result in pool.map(run, tasks):
            outcomes[key] = result
            if len(outcomes) % 10 == 0:
                print(len(outcomes), "completed", flush=True)
    summary["baseline"] = Counter(row["baseline"] for row in outcomes.values())
    summary["alternatives"] = Counter(v for row in outcomes.values() for k, v in row.items() if k != "baseline")
    summary.update(summarize_candidates(outcomes))
    save(DEST / "outcomes.json", outcomes)
    save(DEST / "summary.json", summary)
    print(summary)
    return int(any("infrastructure_error" in row.values() for row in outcomes.values()))


if __name__ == "__main__":
    raise SystemExit(main())
