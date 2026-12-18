"""Build project-level AdverBug results in benchmark order without changing run data."""

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "dataset/lloc50_cross_language"
OUT = ROOT / "test_results/lloc50_cross_language"
ALIASES = {"thymeleaf": "leaf", "parquet-java": "parquet"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def identity(row):
    return tuple(row[k] for k in ("src_file", "name", "start_line", "end_line", "code"))


def candidates():
    for path in sorted((OUT / "history/java").glob("*/*/final_results.json")):
        project = path.parents[1].name
        if project.startswith("lloc50_"):
            project = path.parent.name
        yield "java", ALIASES.get(project, project), path, read(path)
    # Keep previously published confirmations and only supplement missing targets.
    published_js = set()
    for lang, directory in (("python", "replay/python"), ("js", "replay/javascript"),
                            ("js", "replay_js_setup/javascript"), ("js", "replay_js_runtime/javascript"),
                            ("js", "js_second_suite/javascript")):
        for path in sorted((OUT / directory).glob("*/entry_*/decision.json")):
            decision = read(path)
            if decision["status"] != "confirmed":
                continue
            final = path.with_name("final_results.json")
            row, = read(final)
            if row["replay_key"] != decision["key"] or row["covered"] != decision["covered"]:
                raise ValueError(f"Replay decision mismatch in {path}")
            if lang == "js":
                key = path.parents[1].name, identity(row)
                if key in published_js:
                    continue
                published_js.add(key)
            yield lang, path.parents[1].name, final, [row]


def main():
    projects = {}
    with (DATA / "summary.csv").open(encoding="utf-8", newline="") as stream:
        for entry in csv.DictReader(stream):
            lang = entry["language"].replace("javascript", "js")
            project = entry["project"]
            projects[lang, project] = read(DATA / lang / f"{project}.json")
    indices = {key: {identity(row): i for i, row in enumerate(rows)} for key, rows in projects.items()}
    if not projects or any(len(indices[k]) != len(v) for k, v in projects.items()):
        raise ValueError("Empty benchmark or duplicate target")
    matched = defaultdict(dict)
    excluded = []
    for lang, project, path, rows in candidates():
        key = lang, project
        for offset, row in enumerate(rows):
            origin = dict(source=str(path.relative_to(OUT)), source_index=offset)
            index = indices[key].get(identity(row))
            if index is None:
                excluded.append(dict(language=lang, project=project, name=row["name"], **origin))
                continue
            if (index in matched[key] or row["status"] != "accepted"
                    or row["validation_result"].get("is_valid_bug") is not True
                    or len(row["tests"]) != 2 or len(row["buggy_code"]) != 1
                    or row["buggy_code"][0] == row["code"]):
                raise ValueError(f"Invalid or duplicate result in {path} at {offset}")
            matched[key][index] = row, origin

    languages = defaultdict(Counter)
    stats = {}
    manifest = []
    for (lang, project), targets in projects.items():
        selected = matched[lang, project]
        results = []
        for i, target in enumerate(targets):
            record = dict(language=lang, project=project, target_index=i, result_index=None,
                          src_file=target["src_file"], name=target["name"],
                          start_line=target["start_line"], end_line=target["end_line"])
            if i in selected:
                row, origin = selected[i]
                record.update(origin, result_index=len(results))
                results.append(row)
            manifest.append(record)
        counts = dict(targets=len(targets), accepted=len(results), missing=len(targets)-len(results))
        if lang != "java":
            counts["replay_covered"] = sum(row["covered"] is True for row in results)
        stats[f"{lang}/{project}"] = counts
        languages[lang].update(counts)
        save(OUT / lang / project / "final_results.json", results)
    total = sum(languages.values(), Counter())
    save(OUT / "manifest.json", manifest)
    save(OUT / "missing_targets.json", [r for r in manifest if r["result_index"] is None])
    save(OUT / "excluded.json", excluded)
    save(OUT / "summary.json", dict(overall=total, languages=languages, projects=stats,
                                    excluded_count=len(excluded)))
    print(dict(total), dict(languages), "excluded", len(excluded))


if __name__ == "__main__":
    main()
