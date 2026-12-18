"""Supplement only model B for the ten candidates in the offline passing list."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import complete_lloc50_replay as batch
from replay_js_runtime_offline import DEST, digest, read, save, selected, variants
from replay_js_saved_pairs import pairs

KEYS = {f"javascript/{project}/entry_{entry:03d}/attempt_{attempt:02d}"
        for project, rows in {
            "CyberChef": [(2, 2), (13, 2), (16, 1), (16, 2), (23, 3), (26, 1), (29, 1), (29, 3)],
            "bitcoinjs-lib": [(7, 2), (7, 3)],
        }.items() for entry, attempt in rows}
OUTPUT = DEST.parent / "js_second_suite"


def inputs():
    passing = {}
    for row in read(DEST / "passing_versions.json"):
        if row["status"] == "missing_suite" and row["suites"] == ["model_a"] and row["covered"]:
            passing.setdefault(row["key"], row["version"])
    if set(passing) != KEYS:
        raise ValueError("Offline candidate list changed")
    paired = {key: (first, second, payload) for key, first, second, payload in pairs()
              if key in KEYS and second == "replay_model_b_1"}
    for key, job, _ in selected():
        if key not in KEYS:
            continue
        version = passing[key]
        if key in paired:
            first, second, payload = paired[key]
            assert first == version
            record = read(DEST / key / "pairs" / (second + ".json"))
            assert record["results"]["model_b"]["status"] == "invalid_baseline"
        else:
            payload = variants(key, job)[0][version]
            record = read(DEST / key / (version + ".json"))
        assert digest(payload) == record["digest"]
        first_run = record["results"]["model_a"]
        assert first_run["status"] == "survived" and first_run["covered"]
        first_text = first_run.get("prepared_tests", payload["suites"]["model_a"])
        assert not batch.js.trivial_test_violation(first_text)
        yield key, payload, record


def run(item):
    key, job, record = item
    path = OUTPUT / key / "incremental/result.json"
    if path.exists():
        result = read(path)
    else:
        result = batch.complete(key, job, record, tests_only=True)
    assert result["digest"] == record["digest"]
    assert result["results"]["model_a"] == record["results"]["model_a"]
    assert all(action[0] == "model_b" for action in result["actions"])
    print(key, result["status"], flush=True)
    return key, result["status"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    tasks = list(inputs())
    assert len(tasks) == 10 and {k for k, _, _ in tasks} == KEYS
    assert sum("model_b" in job["suites"] for _, job, _ in tasks) == 2
    print("8 missing, 2 repairs", flush=True)
    if not args.run:
        return
    batch.OUT = OUTPUT
    original_agent = batch.agent

    def second_only(lang, label):
        if (lang, label) != ("javascript", "model_b"):
            raise ValueError("Only JavaScript model B is authorized")
        return original_agent(lang, label)

    batch.agent = second_only
    with ThreadPoolExecutor(5) as pool:
        results = dict(pool.map(run, tasks))
    summary = dict(counts=Counter(results.values()), candidates=results)
    save(OUTPUT / "summary.json", summary)
    print(summary["counts"])


if __name__ == "__main__":
    main()
