import json
import os
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results/qwen38_flash_source_only_js/eslint_object_method_rerun"
SOURCE = ROOT / "dataset/loc_ge_100_out_3_loose/js/eslint_specification.json"
NAMES = {"execute", "isDefaultThisBinding", "canTokensBeAdjacent"}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = json.loads(SOURCE.read_text())
    selected = [row for row in rows if row.get("name") in NAMES and row.get("type") == "method"]
    if {row["name"] for row in selected} != NAMES or len(selected) != 3:
        raise RuntimeError(f"Expected exactly the 3 normalized method targets; found {[r.get('name') for r in selected]}")
    dataset = OUT / "eslint_three_methods_dataset.json"
    dataset.write_text(json.dumps(selected, indent=2, ensure_ascii=False) + "\n")

    load_dotenv(ROOT / ".env.qwen")
    if not os.getenv("QWEN_API_KEY"):
        raise RuntimeError("QWEN_API_KEY is missing from .env.qwen")
    os.environ["OPENAI_API_KEY"] = os.environ["QWEN_API_KEY"]
    os.environ["MSWEA_GLOBAL_CONFIG_DIR"] = "/tmp/adver-qwen-config"
    os.environ["MSWEA_COST_TRACKING"] = "ignore_errors"
    os.environ["PYTHONPATH"] = str(ROOT / "mini-swe-agent/src")
    api_base = os.getenv("QWEN_API_BASE") or os.getenv("QWEN_BASE_URL") or "https://dashscope.aliyuncs.com/compatible-mode/v1"
    command = [
        sys.executable, "-m", "minisweagent.run.benchmarks.testgen",
        "--dataset", str(dataset), "--image", "adverbug-js-eslint:check",
        "--model", "openai/qwen3.8-flash", "--input-scenario", "source-code-only",
        "--workers", "1", "--output-dataset", str(OUT / "eslint_three_methods_with_tests.json"),
        "--output", str(OUT / "run"), "-c",
        str(ROOT / "mini-swe-agent/src/minisweagent/config/benchmarks/testgen_target_scoped.yaml"),
        "-c", f"model.model_kwargs.api_base={api_base}",
    ]
    return subprocess.call(command)


if __name__ == "__main__":
    raise SystemExit(main())
