"""Prepare GPT-6-Luna inputs excluding targets present in the legacy dataset."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NEW = ROOT / "dataset/lloc50_cross_language"
OLD = ROOT / "dataset/loc_ge_100_out_3_loose"
RESULTS = ROOT / "results/lloc50_cross_language/gpt_6_luna_src/_runs/gpt_6_luna_remaining"
OUTPUT = ROOT / "dataset/lloc50_cross_language/nonoverlap_loc_ge_100_out_3_loose"
PROJECTS = {
    "python": ["darts", "dowhy", "jc", "plotly", "sktime", "textual"],
    "java": ["flink", "graphhopper", "leaf", "ofdrw", "parquet"],
    "js": ["CyberChef", "bitcoinjs-lib", "opentype.js", "pdf.js", "undici"],
}


def identity(item: dict) -> tuple:
    return item.get("src_file"), item.get("name"), item.get("start_line")


def main() -> None:
    counts = {"targets": 0, "overlap": 0, "nonoverlap": 0, "reused": 0}
    for language, projects in PROJECTS.items():
        (OUTPUT / language).mkdir(parents=True, exist_ok=True)
        for project in projects:
            source = json.loads((NEW / language / f"{project}.json").read_text(encoding="utf-8"))
            old_path = OLD / language / f"{project}.json"
            old = json.loads(old_path.read_text(encoding="utf-8")) if old_path.is_file() else []
            old_ids = {identity(item) for item in old}
            nonoverlap = [item for item in source if identity(item) not in old_ids]
            counts["targets"] += len(source)
            counts["overlap"] += len(source) - len(nonoverlap)
            counts["nonoverlap"] += len(nonoverlap)

            input_path = OUTPUT / language / f"{project}.json"
            input_path.write_text(json.dumps(nonoverlap, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            output_path = RESULTS / language / f"{project}.json"
            if output_path.is_file():
                previous = json.loads(output_path.read_text(encoding="utf-8"))
                previous_by_id = {identity(item): item for item in previous}
                seeded = [previous_by_id.get(identity(item), item) for item in nonoverlap]
            else:
                seeded = nonoverlap
            counts["reused"] += sum(
                bool(item.get("generated_tests"))
                and (item.get("mini_swe_agent") or {}).get("exit_status") == "Submitted"
                for item in seeded
            )
            output_path.write_text(json.dumps(seeded, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"{language}/{project}: {len(source)} total, {len(nonoverlap)} nonoverlap")
    print(json.dumps(counts, ensure_ascii=False))


if __name__ == "__main__":
    main()
