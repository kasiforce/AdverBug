# Reviewed Java AdverBug run

Input: `dataset/lloc50_cross_language/missing_bug_code_java_20261212/*_specification.json` (73 targets, including direct source-review corrections).

Bug generation / equivalence judge: `gpt-5.6-luna`. Filters: `gpt-5-nano` and `gpt-5.6-luna`. Restricted test agent, 3 attempts per target, 2 isolated containers. Restart: `python -u scripts/run_missing_java_adverbug.py` with the local provider credential configuration available.

Each project has aggregated `final_results.json` and `filter_stats.json`; `entry_*/` contains input, status, command and runtime log. `manifest.json` records the exact input checksums and model parameters. `runtime/` is the frozen runtime script snapshot. A launcher restart adopts existing containers and finished single-target outputs.

Initial Flink runs failed before model calls because the selected base image lacked openai. Those logs are retained; the targets will be retried with `adverbug-flink-adver-runtime:20261212`, built from the base with python3-pip and openai==2.54.0. Other projects were prioritized while this image was repaired. Historical Flink build evidence is in `test_results/java/flink/remaining_luna_nano_serial_20261124/batch.log`; `/tmp/Dockerfile.flink-adver-runtime` documents the earlier runtime extension.

Build command used after the BuildKit client stalled:

```sh
DOCKER_BUILDKIT=0 docker build -t adverbug-flink-adver-runtime:20261212 -f test_results/java/lloc50_missing_nonoverlap_corrected_spec_20261212/Dockerfile.flink-adver-runtime test_results/java/lloc50_missing_nonoverlap_corrected_spec_20261212
```
