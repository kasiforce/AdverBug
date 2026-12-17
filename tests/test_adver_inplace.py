"""Differential execution on a disposable source tree, without model calls."""
import os
import py_compile
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from AdverBug import adver_dual_js as js
from AdverBug import adver_dual_py as py
from AdverBug.py_runner import run_pytest


def test_inplace_python_restore_and_trace(tmp_path):
    pytest.importorskip("pytest_jsonreport")
    pytest.importorskip("pytest_timeout")
    source = tmp_path / "value.py"
    original = "def value():\n    return 1\n"
    candidate = original.replace("1", "2")
    source.write_text(original)
    entry = dict(name="value", src_file=source.name, code=original)
    test = py.generated_test_path(tmp_path, entry, "model_a", 0)
    test.parent.mkdir(parents=True)
    test.write_text("# existing")
    options = py.Options(tmp_path, tmp_path / "work", "bug", "judge", "a", "b",
                         in_place=True, python_executable=sys.executable)
    result = py.run_filter(entry, original, candidate, tmp_path, "model_a",
                           SimpleNamespace(model="a"), options, options.work_dir,
                           initial_tests="from value import value\ndef test_value(): assert value() == 1")
    assert source.read_text() == original and test.read_text() == "# existing"
    assert result["detected"]
    for key in ["buggy_run", "original_run"]:
        trace = result[key]["process"]["target_execution"]
        assert trace["loaded"] and trace["source"] == str(source) and trace["calls"] == 1


def test_pytest_ignores_stale_bytecode(tmp_path):
    pytest.importorskip("pytest_jsonreport")
    pytest.importorskip("pytest_timeout")
    source = tmp_path / "sample_cached.py"
    source.write_text("x = 1")
    stamp = source.stat().st_mtime
    py_compile.compile(str(source))
    source.write_text("x = 2")
    os.utime(source, (stamp, stamp))
    test = tmp_path / "test_cache.py"
    test.write_text("import sample_cached\ndef test_cache(): assert sample_cached.x == 2")
    result = run_pytest(tmp_path, test, tmp_path / "report.json", python_executable=sys.executable)
    assert result.returncode == 0, result.stdout + result.stderr


def test_inplace_jest_restore_and_trace(tmp_path, monkeypatch):
    binary = Path("projects/undici/node_modules/.bin/jest").absolute()
    if not binary.exists() or not shutil.which("node"):
        pytest.skip("Local Jest unavailable")
    monkeypatch.setattr(js, "ensure_jest", lambda *_: (True, str(binary), ""))
    (tmp_path / "package.json").write_text("{}")
    source = tmp_path / "value.cjs"
    original = "module.exports = function value() { return 1; };"
    source.write_text(original)
    entry = dict(src_file=source.name, test_file="value.test.cjs", start_line=1, end_line=1, code=original)
    agent = SimpleNamespace(model="a", generate_tests=lambda *_:
                            "test('value', () => expect(require('./value.cjs')()).toBe(1))")
    opts = SimpleNamespace(in_place=True, repair_rounds=0, suite_retries=1, jest_timeout=30, jest_install_timeout=10)
    result = js.evaluate_filter_model(entry, original, original.replace("1", "2"), tmp_path,
                                      source, agent, opts, tmp_path, "a")
    assert source.read_text() == original and not (tmp_path / entry["test_file"]).exists()
    assert result["detected"], result
    for key in ["buggy_run", "original_run"]:
        assert result[key]["target_execution"]["calls"] == 1


def test_copy_keeps_nested_dependency_builds(tmp_path):
    root = tmp_path / "project"
    dep = root / "node_modules/jest-cli/build/index.js"
    dep.parent.mkdir(parents=True)
    dep.write_text("module.exports = {}")
    js.copy_project(root, tmp_path / "copy")
    assert (tmp_path / "copy" / dep.relative_to(root)).read_bytes() == dep.read_bytes()
