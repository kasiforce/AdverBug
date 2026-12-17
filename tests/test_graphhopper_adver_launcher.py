import json

import pytest

from scripts import run_graphhopper_adverbug as launcher


def test_all_graphhopper_specs_match_review_and_original_data():
    entries, validation = launcher.reviewed_entries()
    assert len(entries) == 30 and validation['direct_source_reviewed'] == 30
    assert all(entry['specification_status'] == 'ok' for entry in entries)
    assert 'mini_swe_test_agent.py' not in launcher.RUNTIME


def test_modified_spec_cannot_start_a_run(tmp_path, monkeypatch):
    validation = json.loads((launcher.DATA / 'specification_validation.json').read_text())
    (tmp_path / 'specification_validation.json').write_text(json.dumps(validation))
    (tmp_path / 'graphhopper_specification.json').write_text('[]')
    monkeypatch.setattr(launcher, 'DATA', tmp_path)
    with pytest.raises(RuntimeError, match='checksum'):
        launcher.reviewed_entries()


def test_partial_checkpoint_cannot_skip_a_function(tmp_path):
    entry = {'name': 'run', 'src_file': 'module/Source.java'}
    (tmp_path / 'filter_stats.json').write_text('[]')
    (tmp_path / 'final_results.json').write_text('[]')
    assert launcher.completed_result(tmp_path, entry) is None


def test_accepted_checkpoint_requires_matching_source_and_bug(tmp_path):
    entry = {'name': 'run', 'src_file': 'module/Source.java'}
    (tmp_path / 'filter_stats.json').write_text(json.dumps([{'name': 'run', 'status': 'accepted'}]))
    result = entry | {'buggy_code': ['bug']}
    (tmp_path / 'final_results.json').write_text(json.dumps([result]))
    assert launcher.completed_result(tmp_path, entry) == {'accepted': 1, 'outcome': 'accepted'}
    result['src_file'] = 'other/Source.java'
    (tmp_path / 'final_results.json').write_text(json.dumps([result]))
    assert launcher.completed_result(tmp_path, entry) is None


def test_java_rejected_outcomes_are_terminal_checkpoints(tmp_path):
    entry = {'name': 'run', 'src_file': 'module/Source.java'}
    (tmp_path / 'filter_stats.json').write_text(json.dumps([{'name': 'run', 'status': 'detected_by_filter'}]))
    (tmp_path / 'final_results.json').write_text('[]')
    assert launcher.completed_result(tmp_path, entry) == {'accepted': 0, 'outcome': 'detected_by_filter'}
