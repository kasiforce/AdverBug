"""Summarize DeepSeek evaluation with separately saved environment fixes."""

import json
import statistics
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "eval_results/lloc50_cross_language"
RAW = BASE / "deepseek_flash"
OUTPUT = BASE / "deepseek_flash_corrected/summary.json"
PROJECTS = {
    "python": ["darts", "dowhy", "jc", "plotly", "sktime", "textual", "scikit", "sqlglot"],
    "java": ["flink", "graphhopper", "leaf", "ofdrw", "parquet", "undertow", "TwelveMonkeys"],
    "js": ["CyberChef", "bitcoinjs-lib", "opentype.js", "pdf.js", "undici", "engine", "imba"],
}
PROJECT_OVERRIDES = {
    ("python", "sktime"): BASE / "deepseek_flash_optional_deps/python/sktime",
    ("js", "imba"): BASE / "deepseek_flash_discovery_fix/js/imba",
    ("js", "undici"): BASE / "deepseek_flash_discovery_fix/js/undici",
}
ENTRY_OVERRIDES = {
    ("python", "darts", 3): BASE / "deepseek_flash_optional_deps/python/darts",
    ("python", "darts", 6): BASE / "deepseek_flash_dependency_fix/python/darts",
    ("python", "dowhy", 2): BASE / "deepseek_flash_dependency_fix/python/dowhy",
}


def load_results(directory: Path) -> list[dict]:
    return json.loads((directory / "evaluated_results.json").read_text(encoding="utf-8"))


def summarize(entries: list[dict]) -> dict:
    rates = []
    passed = 0
    for item in entries:
        evaluation = item.get("evaluation") or {}
        passed += evaluation.get("test_pass") is True
        line = ((evaluation.get("coverage") or {}).get("target_function") or {}).get("line") or {}
        rate = line.get("rate")
        if isinstance(rate, (int, float)):
            rates.append(rate)
    return {
        "targets": len(entries),
        "test_passed": passed,
        "valid_coverage_reports": len(rates),
        "mean_task_line_coverage": statistics.mean(rates) if rates else None,
    }


def main() -> None:
    languages = {}
    all_entries = []
    projects = {}
    for language, names in PROJECTS.items():
        language_entries = []
        for name in names:
            raw = load_results(RAW / language / name)
            selected = load_results(PROJECT_OVERRIDES.get((language, name), RAW / language / name))
            overrides = {}
            for (override_language, override_project, raw_index), override_path in ENTRY_OVERRIDES.items():
                if (override_language, override_project) != (language, name):
                    continue
                source_item = raw[raw_index]
                identity = (source_item.get("name"), source_item.get("src_file"))
                overrides[identity] = load_results(override_path)[raw_index]
            selected = [
                overrides.get((item.get("name"), item.get("src_file")), item)
                for item in selected
                if not (
                    language == "js"
                    and name == "imba"
                    and item.get("name") == "inflate"
                    and item.get("src_file") == "packages/imba/polyfills/zlib/zlib-lib/inflate.js"
                )
            ]
            projects[f"{language}/{name}"] = summarize(selected)
            language_entries.extend(selected)
        languages[language] = summarize(language_entries)
        all_entries.extend(language_entries)

    report = {
        "raw": summarize(
            [item for language, names in PROJECTS.items() for name in names
             for item in load_results(RAW / language / name)
             if not (language == "js" and name == "imba" and item.get("name") == "inflate"
                     and item.get("src_file") == "packages/imba/polyfills/zlib/zlib-lib/inflate.js")]
        ),
        "corrected": summarize(all_entries),
        "languages": languages,
        "projects": projects,
        "project_overrides": {
            f"{language}/{name}": str(path.relative_to(ROOT))
            for (language, name), path in PROJECT_OVERRIDES.items()
        },
        "entry_overrides": {
            f"{language}/{name}[{index}]": str(path.relative_to(ROOT))
            for (language, name, index), path in ENTRY_OVERRIDES.items()
        },
        "note": "GraphHopper's two JUnit count corrections are in the raw evaluation directory.",
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUTPUT}")
    print(f"Raw: {report['raw']}")
    print(f"Corrected: {report['corrected']}")


if __name__ == "__main__":
    main()
