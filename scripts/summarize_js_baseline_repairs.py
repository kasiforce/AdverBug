"""Audit original JS baseline failures against the saved incremental results."""

from collections import Counter, defaultdict

from replay_lloc50_saved import OUT, read, save


def main():
    base = OUT.with_name("replay_js_setup")
    rows = []
    by_project = defaultdict(Counter)
    actions = Counter()
    for path in sorted(base.glob("javascript/*/entry_*/attempt_*/replay.json")):
        record = read(path)
        if record["status"] != "repair":
            continue
        key = path.parent.relative_to(base)
        project = key.parts[1]
        folder = path.parent / "incremental"
        result = folder / "result.json"
        old = OUT / key.parent / "decision.json"
        current = base / key.parent / "decision.json"
        decision = read(current) if current.exists() else {}
        if result.exists():
            item = read(result)
            assert item["key"] == str(key) and item["digest"] == record["digest"]
            status = item["status"]
            actions.update(action[1] for action in item["actions"])
            if status == "confirmed":
                assert item["validation"]["is_valid_bug"] is True
                assert set(item["results"]) == {"model_a", "model_b"}
                for pair in item["results"].values():
                    assert pair["status"] == "survived"
                    assert all(pair[k]["passed"] and pair[k]["total_cases"] > 0 for k in ("original", "buggy"))
                assert decision["key"] == str(key)
        elif old.exists() and read(old)["status"] == "confirmed":
            status = "previously_confirmed"
        elif decision.get("status") == "confirmed":
            status = "another_candidate_confirmed"
        else:
            status = "pending"
        by_project[project][status] += 1
        rows.append(dict(key=str(key), status=status))
    summary = dict(attempts=len(rows), outcomes=sum(by_project.values(), Counter()),
                   actions=actions, projects=by_project)
    save(base / "baseline_repair_summary.json", summary)
    save(base / "baseline_repair_attempts.json", rows)
    print(summary["outcomes"], actions)


if __name__ == "__main__":
    main()
