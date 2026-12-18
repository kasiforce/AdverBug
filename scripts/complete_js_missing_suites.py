"""Supplement JS candidates with a surviving suite and judge successful pairs."""

from concurrent.futures import ThreadPoolExecutor

import complete_lloc50_replay as batch


def run_group(group):
    name, candidates = group
    folder = batch.OUT / name
    if (folder / "decision.json").exists() or (folder / "missing_suite_decision.json").exists():
        return True
    batch.process_group(group)
    decision = folder / "decision.json"
    if not decision.exists():
        return False
    if batch.read(decision)["status"] != "confirmed":
        # A future full repair run can still try the remaining baseline failures.
        decision.rename(folder / "missing_suite_decision.json")
    return True


def main():
    original = batch.OUT
    batch.OUT = original.with_name("replay_js_setup")
    items = list(batch.jobs(True))
    groups, pending = batch.inventory(items)
    if pending:
        raise RuntimeError("Complete the offline JS replay before supplementing tests")
    work = []
    for name, candidates in groups.items():
        previous = original / name / "decision.json"
        accepted = previous.exists() and batch.read(previous)["status"] == "confirmed"
        selected = [
            item for item in candidates
            if item[2]["status"] == "needs_judge"
            or (item[2]["status"] == "missing_suite" and not accepted)
        ]
        if selected:
            work.append((name, selected))
    print(f"{len(work)} functions, {sum(len(x) for _, x in work)} candidates", flush=True)
    with ThreadPoolExecutor(5) as pool:
        completed = list(pool.map(run_group, work))
    batch.inventory(items)
    return int(not all(completed))


if __name__ == "__main__":
    raise SystemExit(main())
