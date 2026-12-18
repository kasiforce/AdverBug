"""Summarize the paired JS audit. Only count runs with prior target line coverage."""
import csv
import difflib
from collections import Counter
from audit_js_candidate_detection import OUT, jobs, read


def classify(record, key):
    if not record:
        return "missing"
    if "results" not in record:
        return "prior_baseline_failed"
    results = record["results"]
    if results["original"]["status"] != "pass":
        return "baseline_failed"
    if not (record.get("coverage") or {}).get("covered"):
        return "no_recorded_coverage"
    return results[key]["status"]


def summarize():
    rows = {}
    for model, project, entry, _, test, bugs in jobs():
        path = OUT / model / project / (entry + ".json")
        record = read(path) if path.exists() else {}
        for key, bug in bugs.items():
            if key not in rows:
                changes = difflib.ndiff(test["code"].splitlines(), bug["code"].splitlines())
                rows[key] = dict(key=key, project=project, name=test["name"], accepted=bug["accepted"],
                                 initial=bug["outcome"], change=" | ".join(
                                     line for line in changes if line.startswith(("- ", "+ ")))[:500])
            rows[key][model] = classify(record, key)
            rows[key][model + "_error"] = record.get("results", {}).get(key, {}).get("error", "").split("\n")[0]
    for row in rows.values():
        statuses = [row[m] for m in ("deepseek_flash", "gpt_6_luna")]
        row["valid"] = sum(s in ("pass", "detected") for s in statuses)
        row["detected"] = statuses.count("detected")
    with (OUT / "candidates.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=next(iter(rows.values())))
        writer.writeheader()
        writer.writerows(rows.values())
    for model in ("deepseek_flash", "gpt_6_luna"):
        print(model, Counter(r[model] for r in rows.values()))
    for group in ["all", True, False, *sorted({r["project"] for r in rows.values()})]:
        selected = [r for r in rows.values() if group in ("all", r["accepted"], r["project"])]
        print(group, len(selected), sorted(Counter((r["valid"], r["detected"]) for r in selected).items()))


if __name__ == "__main__":
    summarize()
