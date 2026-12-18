"""Check older independent suites for offline JS candidates with one passing suite."""

from concurrent.futures import ThreadPoolExecutor
from replay_js_runtime_offline import (
    BASE, DEST, OUT, classify, digest, execute, read, repair_violation, save,
    selected, trivial_test_violation, variants,
)


def pairs():
    passing = {}
    for row in read(DEST / "passing_versions.json"):
        if row["status"] == "missing_suite":
            passing.setdefault(row["key"], row["version"])
    for key, job, _ in selected():
        if key not in passing:
            continue
        version = passing[key]
        first = variants(key, job)[0][version]
        label, = first["suites"]
        other = "model_b" if label == "model_a" else "model_a"
        seen = set()
        for base in (BASE, OUT):
            folder = base / key / "incremental"
            path = folder / "result.json"
            if not path.exists():
                continue
            saved = read(path)
            previous = saved["suites"].get(other)
            if not previous:
                continue
            for file in sorted(folder.glob(f"{other}_[0-9].json")):
                text = read(file)
                if text in seen or trivial_test_violation(text):
                    continue
                if repair_violation("javascript", previous, text, runtime=True):
                    continue
                seen.add(text)
                yield key, version, base.name + "_" + file.stem, dict(
                    job, suites={**first["suites"], other: text})


def run(spec):
    key, first, second, payload = spec
    path = DEST / key / "pairs" / (second + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    result = read(path) if path.exists() else {}
    if result.get("digest") != digest(payload):
        runs = execute(payload, path.with_suffix(".log"))
        result = dict(digest=digest(payload), results=runs, status=classify(runs, None),
                      covered=all(r["covered"] for r in runs.values()))
        save(path, result)
    return dict(key=key, first=first, second=second, status=result["status"], covered=result["covered"])


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(run, pairs()))
    save(DEST / "pair_checks.json", results)
    print(results)
