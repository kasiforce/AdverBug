"""Summarize matched source evaluations for both models."""

import json
import statistics
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "eval_results/lloc50_cross_language"
SOURCE = BASE / "deepseek_flash_src_src"
PROJECTS = {
    "python": ["darts", "dowhy", "jc", "plotly", "sktime", "textual", "scikit", "sqlglot"],
    "java": ["flink", "graphhopper", "leaf", "ofdrw", "parquet", "undertow", "TwelveMonkeys"],
    "js": ["CyberChef", "bitcoinjs-lib", "opentype.js", "pdf.js", "undici", "engine", "imba"],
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


def main(source=SOURCE) -> None:
    output = source / "summary.json"
    languages = {}
    all_entries = []
    projects = {}
    for language, names in PROJECTS.items():
        language_entries = []
        for name in names:
            selected = load_results(source / language / name)
            projects[f"{language}/{name}"] = summarize(selected)
            language_entries.extend(selected)
        languages[language] = summarize(language_entries)
        all_entries.extend(language_entries)

    report = {
        "missing_count": len(json.loads((source / "missing_targets.json").read_text()))
        if (source / "missing_targets.json").exists() else 0,
        "corrected": summarize(all_entries),
        "languages": languages,
        "projects": projects,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {output}")
    print(f"Corrected: {report['corrected']}")


if __name__ == "__main__":
    main()
    main(BASE / "gpt_6_luna_src_src")
