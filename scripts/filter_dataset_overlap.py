"""Remove functions already present in an older benchmark dataset."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path


LANGUAGES = ("python", "js", "java")
IDENTITY_FIELDS = ("src_file", "full_class_name", "name", "start_line")


def identity(project: str, record: dict) -> tuple:
    return (project, *(record.get(field) for field in IDENTITY_FIELDS))


def read_records(path: Path) -> list[dict]:
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError(f"Expected a list of functions: {path}")
    return records


def filter_dataset(new_selected: Path, old_dataset: Path, output_dir: Path) -> None:
    if output_dir.resolve() in (new_selected.resolve(), old_dataset.resolve()):
        raise ValueError("Output directory must differ from both input directories")

    summary = {"new_selected": str(new_selected), "old_dataset": str(old_dataset), "languages": {}}
    overlap_rows = []
    output_files = {}

    for language in LANGUAGES:
        old_records = defaultdict(list)
        for path in sorted((old_dataset / language).glob("*.json")):
            if path.stem.endswith("_specification"):
                continue
            for record in read_records(path):
                old_records[identity(path.stem, record)].append(record)

        language_summary = {"selected": 0, "overlap": 0, "remaining": 0, "projects": {}}
        for path in sorted((new_selected / language).glob("*.json")):
            records = read_records(path)
            remaining = []
            for record in records:
                matches = old_records.get(identity(path.stem, record), [])
                if matches:
                    if not any(record.get("code") == match.get("code") for match in matches):
                        raise ValueError(f"Function identity matches but source differs: {path}: {identity(path.stem, record)}")
                    overlap_rows.append({
                        "language": language,
                        "project": path.stem,
                        **{field: record.get(field) for field in IDENTITY_FIELDS},
                    })
                else:
                    remaining.append(record)

            output_files[output_dir / language / path.name] = remaining
            project_summary = {
                "selected": len(records),
                "overlap": len(records) - len(remaining),
                "remaining": len(remaining),
            }
            language_summary["projects"][path.stem] = project_summary
            for field in ("selected", "overlap", "remaining"):
                language_summary[field] += project_summary[field]
        summary["languages"][language] = language_summary

    summary["total"] = {
        field: sum(data[field] for data in summary["languages"].values())
        for field in ("selected", "overlap", "remaining")
    }
    for path, records in output_files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (output_dir / "overlap.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("language", "project", *IDENTITY_FIELDS))
        writer.writeheader()
        writer.writerows(overlap_rows)
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary["total"], ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--new-selected", type=Path, required=True)
    parser.add_argument("--old-dataset", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    filter_dataset(args.new_selected, args.old_dataset, args.output_dir)


if __name__ == "__main__":
    main()
