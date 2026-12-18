"""Judge saved dual-suite survivors, selecting the first valid attempt per function."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from complete_js_second_suite import OUTPUT, inputs, read, save
from complete_lloc50_replay import LABELS, MODELS, agent, digest


def judge(task):
    key, job, result = task
    entry = job["entry"]
    tests = [result["suites"][label] for label in LABELS]
    path = OUTPUT / key / "incremental/judge.json"
    fingerprint = digest([MODELS["judge"], entry, job["code"], tests])
    if path.exists():
        cached = read(path)
        assert cached["digest"] == fingerprint
        validation = cached["validation"]
    else:
        validation = agent("javascript", "judge").validate(
            entry, entry["code"], job["code"], "\n\n".join(tests))
        if validation.get("reason") == "unparseable judge response":
            raise ValueError(f"Malformed response for {key}")
        save(path, dict(model=MODELS["judge"], digest=fingerprint, validation=validation))
    print(key, validation, flush=True)
    return key, job, result, validation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    summary = read(OUTPUT / "summary.json")
    tasks = []
    for key, job, record in inputs():
        if summary["candidates"][key] != "needs_judge":
            continue
        result = read(OUTPUT / key / "incremental/result.json")
        assert result["digest"] == record["digest"] and result["status"] == "needs_judge"
        assert result["covered"] and all(result["results"][k]["status"] == "survived" for k in LABELS)
        assert job["entry"]["code"] != job["code"]
        tasks.append((key, job, result))
    assert len(tasks) == 3
    pending = read(OUTPUT / "pending_judge.json")
    if pending:
        assert {r["key"]: (r["buggy_code"], r["tests"]) for r in pending} == {
            k: (j["code"], r["suites"]) for k, j, r in tasks}
    print([t[0] for t in tasks], flush=True)
    if not args.run:
        return
    grouped = defaultdict(list)
    with ThreadPoolExecutor(3) as pool:
        for item in pool.map(judge, tasks):
            grouped[item[0].rsplit("/", 1)[0]].append(item)
    outcomes = {}
    selected = []
    for group, items in grouped.items():
        decisions = {k: "confirmed" if v["is_valid_bug"] else "judge_rejected" for k, _, _, v in items}
        outcomes.update(decisions)
        rows = []
        for key, job, result, validation in sorted(items):
            if not validation["is_valid_bug"]:
                continue
            rows.append(dict(job["entry"], buggy_code=[job["code"]], bug_summary=job["summary"],
                             tests=[result["suites"][k] for k in LABELS], status="accepted",
                             validation_result=validation, replay_key=key, filter_results=result["results"],
                             covered=result["covered"]))
            selected.append(key)
            break
        save(OUTPUT / group / "final_results.json", rows)
        save(OUTPUT / group / "decision.json", dict(status="confirmed" if rows else "not_confirmed",
             key=rows[0]["replay_key"] if rows else None, covered=bool(rows), outcomes=decisions))
    save(OUTPUT / "judge_summary.json", dict(model=MODELS["judge"], outcomes=outcomes, selected=selected))
    save(OUTPUT / "pending_judge.json", [])


if __name__ == "__main__":
    main()
