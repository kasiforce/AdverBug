"""Resume JS baseline repairs without rerunning published or completed targets."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

import complete_lloc50_replay as batch


def runtime_candidates(directory, repairs):
    """Resume at the failing suite, including any earlier successful setup fixes."""
    for key, job, record in repairs:
        path = directory / key / "incremental/result.json"
        if not path.exists():
            continue
        saved = batch.read(path)
        if saved["digest"] != record["digest"]:
            raise ValueError(f"Stale baseline result: {key}")
        if saved["status"] not in ("protected_test_change", "unresolved_suite"):
            continue
        label = saved["actions"][-1][0]
        pair = saved["results"].get(label)
        if not pair or batch.js_repair_kind(pair["buggy"], pair["original"]) != "runtime":
            continue
        yield key, dict(job, suites=saved["suites"]), dict(record, results=saved["results"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retry-runtime", action="store_true",
                        help="Retry previously blocked runtime errors in a separate directory")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args()
    original = batch.OUT
    batch.OUT = original.with_name("replay_js_setup")
    items = list(batch.jobs(True))
    groups, pending = batch.inventory(items)
    if pending:
        raise RuntimeError("Incomplete offline JS replay")
    baseline = batch.OUT
    if args.retry_runtime:
        batch.OUT = original.with_name("replay_js_runtime")
    work = []
    summary = Counter()
    for name, candidates in groups.items():
        repairs = [item for item in candidates if item[2]["status"] == "repair"]
        if not repairs:
            continue
        summary["attempts"] += len(repairs)
        previous = original / name / "decision.json"
        current = batch.OUT / name / "decision.json"
        if previous.exists() and batch.read(previous)["status"] == "confirmed":
            summary["previously_confirmed"] += len(repairs)
            continue
        if args.retry_runtime:
            previous = baseline / name / "decision.json"
            if previous.exists() and batch.read(previous)["status"] == "confirmed":
                continue
            repairs = list(runtime_candidates(baseline, repairs))
            if not repairs:
                continue
        if current.exists():
            decision = batch.read(current)
            if decision["status"] == "confirmed" or all(k in decision["outcomes"] for k, _, _ in repairs):
                summary["already_processed"] += len(repairs)
                continue
        # Try candidates with an already valid second suite first.
        repairs.sort(key=lambda item: -sum(r["status"] == "survived" for r in item[2]["results"].values()))
        work.append((name, repairs))
        summary["pending_attempts"] += len(repairs)
    print(len(work), "functions", dict(summary), flush=True)
    if not args.run:
        return 0
    failures = []
    with ThreadPoolExecutor(args.workers) as pool:
        futures = {pool.submit(batch.process_group, group): group[0] for group in work}
        for count, future in enumerate(as_completed(futures), 1):
            future.result()
            name = futures[future]
            if not (batch.OUT / name / "decision.json").exists():
                failures.append(name)
            if not args.retry_runtime and count % 10 == 0:
                batch.inventory(items)
    if not args.retry_runtime:
        batch.inventory(items)
    print("Incomplete:", failures, flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
