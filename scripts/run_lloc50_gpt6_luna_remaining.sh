#!/usr/bin/env bash
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
export PYTHONPATH=mini-swe-agent/src
export MSWEA_COST_TRACKING=ignore_errors

base=results/lloc50_cross_language/gpt_6_luna_src/_runs/gpt_6_luna_remaining
status_file="$base/status.tsv"
mkdir -p "$base"

run_one() {
    local language="$1" project="$2" image="$3"
    local dir="$base/$language" workers=2
    if [[ "$project" == graphhopper ]]; then workers=1; fi
    mkdir -p "$dir"
    printf '%s\t%s\tstarted\n' "$language" "$project" >> "$status_file"
    python mini-swe-agent/src/minisweagent/run/benchmarks/testgen.py \
        --dataset "dataset/lloc50_cross_language/$language/$project.json" \
        --image "$image" \
        --model gpt-6-luna \
        --input-scenario source-code-only \
        --workers "$workers" \
        --output-dataset "$dir/$project.json" \
        --output "$dir/${project}_run" \
        > "$dir/${project}_launcher.log" 2>&1
    local exit_code=$?
    printf '%s\t%s\t%s\n' "$language" "$project" "$exit_code" >> "$status_file"
}

projects=(
    'python darts adverbug-python-darts:loc100'
    'python dowhy adverbug-python-dowhy:loc100'
    'python jc adverbug-jc-check:latest'
    'python plotly adverbug-plotly-check:latest'
    'python sktime adverbug-sktime-check:latest'
    'python textual adverbug-textual-check:latest'
    'java flink adverbug-flink-check:latest'
    'java graphhopper adverbug-graphhopper:lloc50'
    'java leaf adverbug-leaf-check:latest'
    'java ofdrw adver-ofdrw:test'
    'java parquet adver-parquet:test'
    'js CyberChef adverbug-js-cyberchef:check'
    'js bitcoinjs-lib adverbug-js-bitcoinjs-lib:loc100'
    'js opentype.js adverbug-js-opentype:check'
    'js pdf.js adverbug-js-pdfjs:loc100'
    'js undici adverbug-js-undici:check'
)

pids=()
for spec in "${projects[@]}"; do
    read -r language project image <<< "$spec"
    run_one "$language" "$project" "$image" &
    pids+=("$!")
    if ((${#pids[@]} == 3)); then
        for pid in "${pids[@]}"; do wait "$pid"; done
        pids=()
    fi
done
for pid in "${pids[@]}"; do wait "$pid"; done
