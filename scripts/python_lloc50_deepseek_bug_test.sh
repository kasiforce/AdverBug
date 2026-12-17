#!/usr/bin/env bash
set -uo pipefail
trap 'chmod -R a+rwX /results 2>/dev/null || true' EXIT
cd /testbed
python /eval/patch_bug.py > /results/patch.log 2>&1 || exit 91
cp -a /eval-input/files/. /testbed/
mapfile -t TEST_FILES < <(tr -d '\r' < /eval-input/test_files.txt | sed '/^$/d')
ADVER_TRACE_DISABLED=1 python -m pytest "${TEST_FILES[@]}" \
    -o addopts= --import-mode=importlib --timeout=120 \
    -q --disable-warnings --tb=short \
    --json-report --json-report-file=/results/report.json \
    > /results/test.log 2>&1
result=$?
printf '%s\n' "$result" > /results/test_exit_code.txt
exit 0
