#!/usr/bin/env bash
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
export PYTHONPATH=mini-swe-agent/src
export MSWEA_COST_TRACKING=ignore_errors

base=results/lloc50_cross_language/deepseek_flash_src
status_file="$base/resume_status.tsv"
mkdir -p "$base"

run_one() {
    local language="$1" project="$2" image="$3"
    local dir="$base/$language" workers=2
    if [[ "$project" == graphhopper ]]; then
        workers=1
    fi
    mkdir -p "$dir"
    printf '%s\t%s\tstarted\n' "$language" "$project" >> "$status_file"
    python mini-swe-agent/src/minisweagent/run/benchmarks/testgen.py \
        --dataset "dataset/lloc50_cross_language/$language/$project.json" \
        --image "$image" \
        --model deepseek/deepseek-flash \
        --input-scenario source-code-only \
        --workers "$workers" \
        --output-dataset "$dir/$project.json" \
        --output "$dir/${project}_run" \
        > "$dir/${project}_launcher.log" 2>&1
    local exit_code=$?
    printf '%s\t%s\t%s\n' "$language" "$project" "$exit_code" >> "$status_file"
}

projects=(
    'java flink adverbug-flink-check:latest'
    'java graphhopper adverbug-graphhopper:lloc50'
    'python dowhy adverbug-python-dowhy:loc100'
    'python darts adverbug-python-darts:loc100'
    'js CyberChef adverbug-js-cyberchef:check'
    'java leaf adverbug-leaf-check:latest'
    'js bitcoinjs-lib adverbug-js-bitcoinjs-lib:loc100'
    'python jc adverbug-jc-check:latest'
    'java ofdrw adver-ofdrw:test'
    'js opentype.js adverbug-js-opentype:check'
    'python plotly adverbug-plotly-check:latest'
    'java parquet adver-parquet:test'
    'js pdf.js adverbug-js-pdfjs:loc100'
    'python sktime adverbug-sktime-check:latest'
    'python textual adverbug-textual-check:latest'
    'js undici adverbug-js-undici:check'
)

pids=()
for spec in "${projects[@]}"; do
    read -r language project image <<< "$spec"
    run_one "$language" "$project" "$image" &
    pids+=("$!")
    if ((${#pids[@]} == 3)); then
        for pid in "${pids[@]}"; do
            wait "$pid"
        done
        pids=()
    fi
done
for pid in "${pids[@]}"; do
    wait "$pid"
done
