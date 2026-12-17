import json
import pytest

from scripts.resume_python_lloc50_adverbug import recover_checkpoint, TARGET_NAME
from scripts import run_python_lloc50_adverbug as batch


def test_saved_accepted_result_prevents_repeating_model_calls(tmp_path):
    (tmp_path / 'filter_stats.json').write_text(json.dumps([{'name': 'work', 'status': 'accepted'}]))
    (tmp_path / 'final_results.json').write_text(json.dumps([{'status': 'accepted'}]))
    state = {'name': 'work', 'state': 'error', 'error': 'Docker EOF'}
    assert recover_checkpoint(tmp_path, state)
    assert state['state'] == 'completed' and state['accepted'] == 1
    assert 'error' not in state


def test_partial_or_mismatched_output_cannot_be_recovered(tmp_path):
    state = {'name': 'work', 'state': 'error'}
    (tmp_path / 'filter_stats.json').write_text(json.dumps([{'name': 'work', 'status': 'accepted'}]))
    (tmp_path / 'final_results.json').write_text('[]')
    assert not recover_checkpoint(tmp_path, state)
    assert state['state'] == 'error'
    (tmp_path / 'filter_stats.json').write_text(json.dumps([{'name': 'other', 'status': 'rejected'}]))
    assert not recover_checkpoint(tmp_path, state)


def test_rejected_checkpoint_is_terminal_and_cleanup_scope_is_this_run(tmp_path):
    (tmp_path / 'filter_stats.json').write_text(json.dumps([{'name': 'work', 'status': 'rejected'}]))
    (tmp_path / 'final_results.json').write_text('[]')
    state = {'name': 'work', 'state': 'running_adverbug'}
    assert recover_checkpoint(tmp_path, state)
    assert state['outcome'] == 'rejected' and state['accepted'] == 0
    assert TARGET_NAME.fullmatch('adver-py-lloc50-20261213-sqlglot-0')
    assert not TARGET_NAME.fullmatch('adver-py-lloc50-20261214-sqlglot-0')
    assert not TARGET_NAME.fullmatch('unrelated-container')


def test_explicit_persistent_credentials_accept_export_and_quoted_values(tmp_path, monkeypatch):
    for name in ('GPT_API_KEY', 'OPENAI_API_KEY', 'LLM_API_KEY', 'GPT_API_ENDPOINT',
                 'LLM_API_ENDPOINT', 'OPENAI_BASE_URL'):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / 'credentials.env'
    path.write_text('export OPENAI_API_KEY="test-only-value"\nOPENAI_BASE_URL=https://example.invalid/v1\n')
    monkeypatch.setenv('ADVERBUG_GPT_ENV', str(path))
    assert batch.resolve_credentials() == ('test-only-value', 'https://example.invalid/v1')


def test_directory_in_place_of_credential_file_is_skipped(tmp_path, monkeypatch):
    for name in ('GPT_API_KEY', 'OPENAI_API_KEY', 'LLM_API_KEY'):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / 'credentials.env'
    path.mkdir()
    monkeypatch.setenv('ADVERBUG_GPT_ENV', str(path))
    monkeypatch.setattr(batch, 'ROOT', tmp_path)
    assert batch.resolve_credentials()[0] is None


@pytest.mark.parametrize('damaged', [b'', b'\0' * 100, b'{"name":'])
def test_damaged_input_restored_from_reviewed_entry_with_exact_backup(tmp_path, damaged):
    path = tmp_path / 'input.json'
    path.write_bytes(damaged)
    entry = {'name': 'work', 'code': 'def work(): return 1', 'specification': 'Return one.'}
    assert batch.cached_input(path, entry) == entry
    assert json.loads(path.read_text()) == [entry]
    backups = list(tmp_path.glob('input.corrupt-*.json'))
    assert len(backups) == 1 and backups[0].read_bytes() == damaged


def test_valid_but_mismatched_cache_is_preserved_and_rejected(tmp_path):
    path = tmp_path / 'input.json'
    original = b'[{"name":"other"}]'
    path.write_bytes(original)
    with pytest.raises(RuntimeError, match='differs'):
        batch.cached_input(path, {'name': 'work'})
    assert path.read_bytes() == original
    assert not list(tmp_path.glob('input.corrupt-*'))


def test_failed_flush_cannot_replace_good_json(tmp_path, monkeypatch):
    path = tmp_path / 'input.json'
    original = b'[{"name":"original"}]'
    path.write_bytes(original)

    def failed_flush(fd):
        raise OSError('simulated filesystem failure')

    monkeypatch.setattr(batch.os, 'fsync', failed_flush)
    with pytest.raises(OSError, match='filesystem failure'):
        batch.save(path, [{'name': 'new'}])
    assert path.read_bytes() == original
    assert not list(tmp_path.glob('*.tmp'))


def test_detailed_rejection_checkpoint_is_terminal(tmp_path):
    (tmp_path / 'filter_stats.json').write_text(json.dumps([{'name': 'work', 'status': 'detected_by_filter'}]))
    (tmp_path / 'final_results.json').write_text('[]')
    state = {'name': 'work', 'state': 'error'}
    assert recover_checkpoint(tmp_path, state)
    assert state['outcome'] == 'detected_by_filter' and state['accepted'] == 0
