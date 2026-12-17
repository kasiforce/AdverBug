#!/usr/bin/env bash
set -uo pipefail

trap 'chmod -R a+rwX /results 2>/dev/null || true' EXIT

cd /testbed
JACOCO_VERSION="${JACOCO_VERSION:-0.8.14}"

if [[ ! -f /eval-input/test_file.txt || ! -d /eval-input/files ]]; then
    echo "Missing staged evaluation input" >&2
    exit 90
fi

# Remove original JVM test sources, while never deleting src/main production
# code. This mirrors testgen.py, where Java, Scala, Kotlin, and Groovy tests are
# removed before generation. The generated test and any allowed test
# configuration are copied in only after this cleanup.
while IFS= read -r -d '' source_file; do
    relative="${source_file#./}"
    lower="$(printf '%s' "/${relative}/" | tr '[:upper:]' '[:lower:]')"
    case "$lower" in
        */src/main/*) ;;
        */test/*|*/tests/*|*/__test__/*|*/__tests__/*|*/spec/*|*/specs/*|*/androidtest/*|*/testfixtures/*)
            rm -f -- "$source_file"
            ;;
    esac
done < <(
    find . -type f \
        \( -name '*.java' -o -name '*.scala' -o -name '*.kt' -o -name '*.groovy' \) \
        -print0
)

cp -a /eval-input/files/. /testbed/

if [[ -d /eval-input/bug_patch ]]; then
    BUG_SOURCE="$(tr -d '\r\n' < /eval-input/bug_patch/src_file.txt)"
    case "$BUG_SOURCE" in
        ""|/*|*../*|../*) PATCH_EXIT=3 ;;
        *)
            perl /eval/java_apply_bug.pl "/testbed/$BUG_SOURCE" \
                /eval-input/bug_patch/original_code.txt \
                /eval-input/bug_patch/buggy_code.txt \
                > /results/bug_patch.log 2>&1
            PATCH_EXIT=$?
            ;;
    esac
    printf '%s\n' "$PATCH_EXIT" > /results/bug_patch_exit_code.txt
    if [[ $PATCH_EXIT -ne 0 ]]; then
        exit 0
    fi
fi

TEST_FILE="$(tr -d '\r\n' < /eval-input/test_file.txt)"
TEST_CLASS="$(basename "$TEST_FILE" .java)"
MODULE_TESTS=0
if [[ -f /eval-input/test_files.txt ]]; then
    test_file_count="$(sed '/^$/d' /eval-input/test_files.txt | wc -l | tr -d ' ')"
    if [[ "$test_file_count" -gt 1 ]]; then
        MODULE_TESTS=1
    fi
fi
TEST_DIR="$(dirname "$TEST_FILE")"
MODULE_DIR="$TEST_DIR"
while [[ "$MODULE_DIR" != "." && "$MODULE_DIR" != "/" && ! -f "$MODULE_DIR/pom.xml" ]]; do
    MODULE_DIR="$(dirname "$MODULE_DIR")"
done
if [[ ! -f "$MODULE_DIR/pom.xml" ]]; then
    if [[ -f pom.xml ]]; then
        MODULE_DIR="."
    else
        echo "Cannot find pom.xml for $TEST_FILE" >&2
        exit 91
    fi
fi
printf '%s\n' "$MODULE_DIR" > /results/module_dir.txt

if [[ -x /testbed/mvnw ]]; then
    MVN=(/testbed/mvnw)
elif command -v mvn >/dev/null 2>&1; then
    MVN=(mvn)
else
    echo "Neither mvn nor /testbed/mvnw is available" >&2
    exit 92
fi

COMMON=(
    -B
    -ntp
    -DskipTests=false
    -Dmaven.test.skip=false
    -DfailIfNoTests=false
    -Drat.skip=true
    -Dcheckstyle.skip=true
    -Dspotless.check.skip=true
)
# Undertow's default category expression uses JUnit 4's OR/NOT syntax.
# Generated Jupiter tests select JUnit Platform, which cannot parse it.
# Clear that default filter: the evaluator already selects the target test.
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
cd "/testbed/$MODULE_DIR"

"${MVN[@]}" "${COMMON[@]}" clean test-compile > /results/compile.log 2>&1
COMPILE_EXIT=$?
printf '%s\n' "$COMPILE_EXIT" > /results/compile_exit_code.txt
if [[ $COMPILE_EXIT -ne 0 ]]; then
    exit 0
fi

# Undertow and a few other projects consume jacoco.agent.argLine instead of
# the default argLine.  Detect that convention from the effective project
# hierarchy and ask prepare-agent to populate the matching property.
PROPERTY_NAME="argLine"
scan_dir="/testbed/$MODULE_DIR"
while [[ "$scan_dir" == /testbed* ]]; do
    if [[ -f "$scan_dir/pom.xml" ]]; then
        configured_property="$(
            grep -E '<argLine>.*\$\{[^}]+\}' "$scan_dir/pom.xml" 2>/dev/null \
                | grep -o '\${[^}]*}' \
                | head -1 \
                | tr -d '${}' \
                || true
        )"
        if [[ -n "$configured_property" ]]; then
            PROPERTY_NAME="$configured_property"
            break
        fi
        if grep -q 'jacoco\.agent\.argLine' "$scan_dir/pom.xml"; then
            PROPERTY_NAME="jacoco.agent.argLine"
            break
        fi
    fi
    [[ "$scan_dir" == "/testbed" ]] && break
    scan_dir="$(dirname "$scan_dir")"
done

AGENT_JAR="/root/.m2/repository/org/jacoco/org.jacoco.agent/${JACOCO_VERSION}/org.jacoco.agent-${JACOCO_VERSION}-runtime.jar"
AGENT_ARGUMENT="-javaagent:${AGENT_JAR}=destfile=/results/jacoco.exec"

# A literal Surefire argLine overrides the property populated by JaCoCo's
# prepare-agent goal. Preserve the project's JVM options while allowing the
# agent property to be expanded by Surefire at test execution time.
if [[ "$PROPERTY_NAME" == "argLine" && -z "${TRACE_AGENT_ARGUMENT:-}" ]]; then
    scan_dir="/testbed/$MODULE_DIR"
    while [[ "$scan_dir" == /testbed* ]]; do
        pom="$scan_dir/pom.xml"
        if [[ -f "$pom" ]] && grep -Eq '<argLine>[^<]*</argLine>' "$pom" \
            && ! grep -E '<argLine>[^<]*</argLine>' "$pom" | grep -Eq '@\{argLine\}|\$\{argLine\}'; then
            sed -i -E 's#<argLine>([^<]*)</argLine>#<argLine>@{argLine} \1</argLine>#g' "$pom"
        fi
        [[ "$scan_dir" == "/testbed" ]] && break
        scan_dir="$(dirname "$scan_dir")"
    done
fi

TEST_ARGS=()
if [[ "$MODULE_TESTS" -eq 0 ]]; then
    TEST_ARGS=("-Dtest=${TEST_CLASS}" -Dsurefire.failIfNoSpecifiedTests=false)
fi
if [[ -n "${TRACE_AGENT_ARGUMENT:-}" ]]; then
    # JAVA_TOOL_OPTIONS reaches both Maven and any Surefire fork. JaCoCo must
    # transform classes first so execution-data IDs match the original classes
    # used by the report; prepare-agent would replace the trace argLine.
    "${MVN[@]}" "${COMMON[@]}" \
        "org.jacoco:jacoco-maven-plugin:${JACOCO_VERSION}:prepare-agent" \
        > /results/agent_prepare.log 2>&1
    JAVA_TOOL_OPTIONS="${JAVA_TOOL_OPTIONS:-} ${AGENT_ARGUMENT} ${TRACE_AGENT_ARGUMENT}" \
        "${MVN[@]}" "${COMMON[@]}" test \
        "${TEST_ARGS[@]}" \
        > /results/test.log 2>&1
else
    "${MVN[@]}" "${COMMON[@]}" \
        "org.jacoco:jacoco-maven-plugin:${JACOCO_VERSION}:prepare-agent" \
        test \
        "-Djacoco.destFile=/results/jacoco.exec" \
        "-Djacoco.propertyName=${PROPERTY_NAME}" \
        "-D${PROPERTY_NAME}=${AGENT_ARGUMENT}" \
        "${TEST_ARGS[@]}" \
        > /results/test.log 2>&1
fi
TEST_EXIT=$?
printf '%s\n' "$TEST_EXIT" > /results/test_exit_code.txt

mkdir -p /results/reports /results/jacoco-report
# Maven projects may override project.build.directory (for example,
# ResForge uses build-maven instead of target).  Collect Surefire reports from
# the effective module tree rather than assuming Maven's default directory.
find . -type f -path '*/surefire-reports/TEST-*.xml' \
    -exec cp {} /results/reports/ \; 2>/dev/null || true

if [[ -s /results/jacoco.exec ]]; then
    "${MVN[@]}" -B -ntp \
        "org.jacoco:jacoco-maven-plugin:${JACOCO_VERSION}:report" \
        "-Djacoco.dataFile=/results/jacoco.exec" \
        "-Djacoco.outputDirectory=/results/jacoco-report" \
        > /results/coverage.log 2>&1
    COVERAGE_EXIT=$?
    printf '%s\n' "$COVERAGE_EXIT" > /results/coverage_exit_code.txt
    if [[ -f /results/jacoco-report/jacoco.xml ]]; then
        cp /results/jacoco-report/jacoco.xml /results/jacoco.xml
    else
        fallback="$(find . -type f -path '*/site/jacoco/jacoco.xml' -print -quit 2>/dev/null || true)"
        [[ -n "$fallback" ]] && cp "$fallback" /results/jacoco.xml
    fi
fi

exit 0
