from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
import eval_js
import eval_py


class ModuleCoverageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.item = {
            "target_type": "module", "module": "pkg", "project_root": "/repo",
            "files": ["/repo/pkg/a.py", "./pkg/b.py", "./pkg/b.py", "pkg/missing.py"],
        }
        self.py_entry = {"summary": {
            "num_statements": 4, "covered_lines": 3,
            "num_branches": 2, "covered_branches": 1,
        }}
        self.js_entry = {
            "statementMap": {"0": {"start": {"line": 1}}, "1": {"start": {"line": 2}}},
            "s": {"0": 1, "1": 0}, "f": {}, "b": {"0": [1, 0]},
        }

    def test_module_parsing_aggregates_and_exposes_missing_reports(self):
        for evaluator, report in [
            (eval_py, {"files": {"/testbed/pkg/a.py": self.py_entry, "pkg/b.py": self.py_entry}}),
            (eval_js, {"/testbed/pkg/a.py": self.js_entry, "pkg/b.py": self.js_entry}),
        ]:
            with self.subTest(evaluator=evaluator.__name__):
                path = self.root / "coverage.json"
                path.write_text(json.dumps(report))
                module = evaluator.parse_instance_coverage(path, self.item)["target_module"]
                self.assertEqual(module["files_total"], 3)
                self.assertEqual(module["files_with_report"], 2)
                self.assertFalse(module["complete"])
                self.assertEqual(module["branch"], {"total": 4, "covered": 2, "rate": 0.5})
                self.assertFalse(module["files"]["pkg/missing.py"]["report_found"])
                expected = (8, 6) if evaluator is eval_py else (4, 2)
                self.assertEqual((module["line"]["total"], module["line"]["covered"]), expected)
                self.assertIsNone(evaluator.parse_instance_coverage(self.root / "absent", self.item)["target_module"])

    def test_file_and_function_targets_keep_their_output_fields(self):
        for evaluator, report in [
            (eval_py, {"files": {"pkg/a.py": self.py_entry}}),
            (eval_js, {"pkg/a.py": self.js_entry}),
        ]:
            path = self.root / "coverage.json"
            path.write_text(json.dumps(report))
            for target_type, field in [("source_file", "target_file"), ("function", "target_function")]:
                result = evaluator.parse_instance_coverage(path, {"target_type": target_type, "src_file": "pkg/a.py"})
                self.assertIn(field, result)
                self.assertNotIn("target_module", result)

    def test_python_manifests_preserve_module_groups_and_passing_filter(self):
        good = {**self.item, "evaluation": {"coverage_data": "exec/good.coverage", "test_pass": True}}
        bad = {"target_type": "module", "files": ["other.py"],
               "evaluation": {"coverage_data": "exec/bad.coverage", "test_pass": False}}
        paths, files = eval_py._write_merge_manifests(self.root, [good, bad], "passing")
        self.assertEqual(paths, ["exec/good.coverage"])
        self.assertIn("other.py", files)
        lines = (self.root / "passing_file_groups.tsv").read_text().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual({line.split("\t")[1] for line in lines}, set(eval_py._target_source_files(good)))
        self.assertTrue(all(line.endswith("\texec/good.coverage") for line in lines))
        out = self.root / "coverage/passing/files"
        out.mkdir(parents=True)
        (out / (eval_py._file_slug("pkg/a.py") + ".json")).write_text(
            json.dumps({"files": {"pkg/a.py": self.py_entry}}))
        coverage = eval_py.collect_merged_file_coverage(self.root, [good, bad], "passing")
        self.assertTrue(coverage["pkg/a.py"]["report_found"])
        self.assertFalse(coverage["other.py"]["report_found"])

    def test_module_staging_requests_coverage_for_every_source(self):
        for evaluator in (eval_js, eval_py):
            with self.subTest(evaluator=evaluator.__name__):
                stage = self.root / evaluator.__name__
                item = {
                    "target_type": "module", "files": ["pkg/a.py", "pkg/b.py"],
                    "generated_test_files": [{"path": "tests/test_pkg.py", "code": "pass"}],
                }
                evaluator._stage_item(item, stage)
                self.assertEqual(
                    (stage / "coverage_files.txt").read_text().splitlines(),
                    ["pkg/a.py", "pkg/b.py"],
                )
                with self.assertRaises(ValueError):
                    evaluator._stage_item({**item, "files": ["pkg/a.py", "../escape.py"]}, stage)

    def test_js_merge_extracts_module_files_from_existing_union(self):
        good = {**self.item, "evaluation": {"coverage_data": "exec/good.json", "test_pass": True}}
        bad = {"target_type": "module", "files": ["other.py"],
               "evaluation": {"coverage_data": "exec/bad.json", "test_pass": False}}
        merged_dir = self.root / "coverage/passing"
        merged_dir.mkdir(parents=True)
        (merged_dir / "coverage-final.json").write_text(json.dumps({"pkg/a.py": self.js_entry}))
        with patch.object(eval_js.subprocess, "run", return_value=SimpleNamespace(
            returncode=0, stdout="{}", stderr=""
        )):
            status, coverage = eval_js.merge_coverage("unused", self.root, [good, bad], "passing")
        self.assertTrue(status["success"])
        self.assertEqual(status["exec_count"], 1)
        self.assertEqual(status["file_group_count"], 3)
        self.assertEqual(len(coverage), 4)
        self.assertTrue(coverage["pkg/a.py"]["report_found"])
        self.assertFalse(coverage["other.py"]["report_found"])


if __name__ == "__main__":
    unittest.main()
