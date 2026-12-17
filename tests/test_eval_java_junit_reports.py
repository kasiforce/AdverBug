from pathlib import Path
import sys


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from eval_java import parse_junit_reports


def test_maven_summary_recovers_nested_suite_with_zero_xml_count(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "TEST-Nested.xml").write_text(
        '<testsuite tests="0" failures="0" errors="0" skipped="0" />',
        encoding="utf-8",
    )
    log = tmp_path / "test.log"
    log.write_text(
        "[INFO] Tests run: 8, Failures: 0, Errors: 0, Skipped: 0 -- in Nested\n"
        "[INFO] Tests run: 46, Failures: 0, Errors: 0, Skipped: 0\n",
        encoding="utf-8",
    )

    result = parse_junit_reports(reports, log)

    assert result["total"] == 46
    assert result["passed"] == 46
    assert result["count_source"] == "maven_log"


def test_xml_count_takes_precedence_over_maven_summary(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "TEST-Regular.xml").write_text(
        '<testsuite tests="3" failures="1" errors="0" skipped="0" />',
        encoding="utf-8",
    )
    log = tmp_path / "test.log"
    log.write_text("[INFO] Tests run: 46, Failures: 0, Errors: 0, Skipped: 0\n", encoding="utf-8")

    result = parse_junit_reports(reports, log)

    assert result["total"] == 3
    assert result["failures"] == 1
    assert result["count_source"] == "junit_xml"
