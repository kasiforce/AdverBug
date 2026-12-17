#!/usr/bin/env bash
set -uo pipefail
trap 'chmod -R a+rwX /results 2>/dev/null || true' EXIT
cd /testbed

# Mirror the Java evaluator's isolated generated-test setup.
while IFS= read -r -d '' source_file; do
    relative="${source_file#./}"
    lower="$(printf '%s' "/${relative}/" | tr '[:upper:]' '[:lower:]')"
    case "$lower" in
        */src/main/*) ;;
        */test/*|*/tests/*|*/__test__/*|*/__tests__/*|*/spec/*|*/specs/*|*/androidtest/*|*/testfixtures/*)
            rm -f -- "$source_file" ;;
    esac
done < <(find . -type f \( -name '*.java' -o -name '*.scala' -o -name '*.kt' -o -name '*.groovy' \) -print0)
cp -a /eval-input/files/. /testbed/

BUG_SOURCE="$(tr -d '\r\n' < /eval-input/bug_patch/src_file.txt)"
case "$BUG_SOURCE" in
    ""|/*|*../*|../*) PATCH_EXIT=3 ;;
    *)
        perl /eval/java_apply_bug.pl "/testbed/$BUG_SOURCE" \
            /eval-input/bug_patch/original_code.txt \
            /eval-input/bug_patch/buggy_code.txt \
            > /results/bug_patch.log 2>&1
        PATCH_EXIT=$? ;;
esac
printf '%s\n' "$PATCH_EXIT" > /results/bug_patch_exit_code.txt
[[ "$PATCH_EXIT" -eq 0 ]] || exit 0

TEST_FILE="$(tr -d '\r\n' < /eval-input/test_file.txt)"
TEST_CLASS="$(basename "$TEST_FILE" .java)"
test_file_count="$(sed '/^$/d' /eval-input/test_files.txt | wc -l | tr -d ' ')"
MODULE_DIR="$(dirname "$TEST_FILE")"
while [[ "$MODULE_DIR" != "." && "$MODULE_DIR" != "/" && ! -f "$MODULE_DIR/pom.xml" ]]; do
    MODULE_DIR="$(dirname "$MODULE_DIR")"
done
if [[ ! -f "$MODULE_DIR/pom.xml" ]]; then
    [[ -f pom.xml ]] && MODULE_DIR="." || exit 91
fi
printf '%s\n' "$MODULE_DIR" > /results/module_dir.txt
if [[ -x /testbed/mvnw ]]; then MVN=(/testbed/mvnw)
elif command -v mvn >/dev/null 2>&1; then MVN=(mvn)
else exit 92; fi

COMMON=(-B -ntp -DskipTests=false -Dmaven.test.skip=false -DfailIfNoTests=false
        -Drat.skip=true -Dcheckstyle.skip=true -Dspotless.check.skip=true)
scan_dir="/testbed/$MODULE_DIR"
while [[ "$scan_dir" == /testbed* ]]; do
    if [[ -f "$scan_dir/pom.xml" ]] && grep -q \
        '<test.categories>.*UnitTest OR NOT .*UnitTest</test.categories>' "$scan_dir/pom.xml"; then
        COMMON+=("-Dtest.categories=")
        break
    fi
    [[ "$scan_dir" == "/testbed" ]] && break
    scan_dir="$(dirname "$scan_dir")"
done

TEST_ARGS=()
if [[ "$test_file_count" -eq 1 ]]; then
    TEST_ARGS=("-Dtest=${TEST_CLASS}" -Dsurefire.failIfNoSpecifiedTests=false)
fi
cd "/testbed/$MODULE_DIR"
"${MVN[@]}" "${COMMON[@]}" clean test "${TEST_ARGS[@]}" \
    > /results/test.log 2>&1
TEST_EXIT=$?
printf '%s\n' "$TEST_EXIT" > /results/test_exit_code.txt
mkdir -p /results/reports
find . -type f -path '*/surefire-reports/TEST-*.xml' \
    -exec cp {} /results/reports/ \; 2>/dev/null || true
exit 0
