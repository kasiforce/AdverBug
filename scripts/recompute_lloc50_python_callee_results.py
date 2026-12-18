"""Refresh saved Python callee coverage after function-identity matching fixes."""

import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
from eval_python_dynamic_calls import _coverage_for_candidates  # noqa: E402


BASE = ROOT / "eval_results/lloc50_cross_language/deepseek_flash_src_src/callee/python"


def main():
    updated = 0
    for path in BASE.glob("*/runs/*/result.json"):
        result = json.loads(path.read_text())
        called = result.get("called_function_coverage") or {}
        if not called:
            continue
        candidates = {
            (entry["file"], entry["qualname"], entry["first_line"])
            for field in ("static_called_functions", "executed_called_functions")
            for entry in result.get(field, [])
        }
        fresh = _coverage_for_candidates(path.parent / "coverage_all.json", candidates)
        for key in ("line", "branch", "matched_function_count", "unmatched_function_count"):
            called[key] = fresh[key]
        result["called_function_coverage"] = called
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        updated += 1
    print(f"Updated {updated} Python callee results")


if __name__ == "__main__":
    main()
