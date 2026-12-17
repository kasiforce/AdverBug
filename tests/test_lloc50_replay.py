from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def replay(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'scripts'))
    import complete_lloc50_replay as batch
    monkeypatch.setattr(batch, 'OUT', tmp_path)
    return batch


def pair(status='survived'):
    return dict(status=status, covered=True)


def sample():
    return dict(language='javascript', entry=dict(code='function f(){return 1}'),
                code='function f(){return 2}', suites={'model_a': "test('a',()=>expect(f()).toBe(1))"},
                validation=None)


def test_reuse_and_skip_detection(replay, monkeypatch):
    job = sample()
    job['validation'] = dict(is_valid_bug=True)
    job['suites']['model_b'] = "test('b',()=>expect(f()).toBe(1))"
    monkeypatch.setattr(replay, 'agent', lambda *_: pytest.fail('unexpected model request'))
    for status, outcome in [('survived', 'confirmed'), ('detected', 'detected')]:
        results = dict(model_a=pair(status), model_b=pair())
        result = replay.complete(status, job, dict(results=results, digest='hash'))
        assert result['status'] == outcome
        assert not result['actions']


def test_supplement_only_missing_suite_then_judge(replay, monkeypatch):
    job = sample()
    record = dict(results=dict(model_a=pair()), digest='hash')
    generated = "test('b',()=>expect(f()).toBeGreaterThan(0))"
    actions = []

    def agent(lang, label):
        actions.append(label)
        return SimpleNamespace(generate_tests=lambda *_: generated, validate=lambda *_: dict(is_valid_bug=True))

    def execute(payload, log):
        assert payload['suites'] == {'model_b': generated}
        assert payload['code'] == job['code']
        return {'model_b': pair()}

    monkeypatch.setattr(replay, 'agent', agent)
    monkeypatch.setattr(replay, 'execute', execute)
    result = replay.complete('test', job, record)
    assert actions == ['model_b', 'judge']
    assert result['status'] == 'confirmed'
    assert result['suites']['model_a'] == job['suites']['model_a']


def test_do_not_change_assertions(replay, monkeypatch):
    job = sample()
    record = dict(results=dict(model_a=pair('invalid_baseline')), digest='hash')
    monkeypatch.setattr(replay, 'agent', lambda *_: SimpleNamespace(
        repair_false_positive=lambda old, feedback: old.replace('toBe(1)', 'toBe(2)')))
    record['results']['model_a'].update(original=dict(output='mismatch'), buggy={})
    assert replay.complete('test', job, record)['status'] == 'protected_test_change'


def test_cached_setup_repair_runs_offline(replay, monkeypatch):
    job = sample()
    old = "jest.mock('../lib');" + job['suites']['model_a']
    job['suites']['model_a'] = old
    folder = replay.OUT / 'test/incremental'
    folder.mkdir(parents=True)
    fixed = old.replace('../lib', '../../lib')
    replay.save(folder / 'model_a_0.json', fixed)
    bad = {'load_error': True, 'output': 'Cannot find module'}
    record = dict(results=dict(model_a=dict(pair('invalid_baseline'), original=bad, buggy=bad)), digest='hash')
    monkeypatch.setattr(replay, 'agent', lambda *_: SimpleNamespace())
    def run(payload, log):
        assert payload['suites'] == {'model_a': fixed}
        return {'model_a': pair('detected')}
    monkeypatch.setattr(replay, 'execute', run)
    assert replay.complete('test', job, record)['status'] == 'detected'


@pytest.mark.parametrize('both_load_errors', [True, False])
def test_setup_repair_routing(replay, monkeypatch, both_load_errors):
    job = sample()
    source = "jest.mock('../lib');" + job['suites']['model_a']
    job['suites']['model_a'] = source
    pair_result = dict(pair('invalid_baseline'), original={'output': 'Cannot find module'},
                       buggy={'output': 'Cannot find module' if both_load_errors else 'Expected: 4'})
    record = dict(results=dict(model_a=pair_result), digest='hash')
    methods = []

    def fix(kind):
        def request(old, feedback):
            methods.append(kind)
            return old.replace('toBe(1)', 'toBe(2)')
        return request

    monkeypatch.setattr(replay, 'agent', lambda *_: SimpleNamespace(
        fix_compile=fix('setup'), repair_false_positive=fix('runtime')))
    monkeypatch.setattr(replay, 'execute', lambda payload, log: {'model_a': pair('detected')})
    result = replay.complete('test', job, record)
    assert result['status'] == ('detected' if both_load_errors else 'protected_test_change')
    assert methods == (['setup'] if both_load_errors else ['runtime'])
