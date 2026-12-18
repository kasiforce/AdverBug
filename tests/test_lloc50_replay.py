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


def test_replay_uses_the_module_setup_that_was_executed(replay, monkeypatch):
    job = sample()
    prepared = "import { jest } from '@jest/globals';\n" + job['suites']['model_a']
    job['suites']['model_b'] = "test('b',()=>expect(f()).toBe(1))"
    record = dict(results=dict(model_a=dict(pair(), prepared_tests=prepared), model_b=pair()), digest='hash')

    def validate(entry, original, candidate, suites):
        assert suites == prepared + '\n\n' + job['suites']['model_b']
        return dict(is_valid_bug=True)

    monkeypatch.setattr(replay, 'agent', lambda *_: SimpleNamespace(validate=validate))
    result = replay.complete('prepared', job, record)
    assert result['suites']['model_a'] == prepared
    assert result['status'] == 'confirmed'


def test_empty_jest_suite_is_regenerated_on_both_versions(replay, monkeypatch):
    job = sample()
    job['js_setup'] = True
    empty = dict(total_cases=0, output='Your test suite must contain at least one test.')
    record = dict(results=dict(model_a=dict(pair('invalid_baseline'), original=empty, buggy=empty)),
                  digest='hash')
    generated = "test('new', () => expect(f()).toBe(1));"
    monkeypatch.setattr(replay, 'agent', lambda *_: SimpleNamespace(generate_tests=lambda *_: generated))
    monkeypatch.setattr(replay, 'execute', lambda payload, log: {'model_a': pair('detected')})
    result = replay.complete('empty', job, record)
    assert result['status'] == 'detected'
    assert result['actions'][0] == ['model_a', 'discard_invalid_saved_suite']
    assert result['actions'][1][1] == 'generate'
    assert result['suites']['model_a'] == generated


def test_js_setup_feedback_uses_executed_path(replay, monkeypatch):
    job = sample()
    job.update(js_setup=True, entry=dict(code='function f(){}', src_file='lib/f.js', test_file='test/a.test.js'))
    bad = dict(output='Cannot find module', total_cases=0)
    run = dict(pair('invalid_baseline'), original=bad, buggy=bad, test_file='test/sub/a.test.mjs')
    record = dict(results=dict(model_a=run), digest='hash')
    feedbacks = []

    def fix(old, feedback):
        feedbacks.append(feedback)
        return old

    monkeypatch.setattr(replay, 'agent', lambda *_: SimpleNamespace(fix_compile=fix))
    assert replay.complete('setup', job, record)['status'] == 'unresolved_suite'
    assert '../../lib/f.js' in feedbacks[0] and 'a.test.mjs' in feedbacks[0]


def test_runtime_repair_bypasses_stale_cache_and_preserves_assertion(replay, monkeypatch):
    job = sample()
    old = "test('bad', () => expect(() => f(1)).toThrowError(TypeError))"
    job['suites']['model_a'] = old
    error = dict(output='TypeError: expect(...).toThrowError is not a function')
    invalid = dict(pair('invalid_baseline'), original=error, buggy=error)
    record = dict(results=dict(model_a=invalid), digest='hash')
    replay.save(replay.OUT / 'test/incremental/model_a_0.json', old)
    fixed = old.replace('toThrowError', 'toThrow')
    monkeypatch.setattr(replay, 'agent', lambda *_: SimpleNamespace(repair_runtime=lambda *_: fixed))
    monkeypatch.setattr(replay, 'execute', lambda payload, log: {'model_a': pair('detected')})
    assert replay.complete('test', job, record)['status'] == 'detected'
    fixed = fixed.replace('f(1)', 'f(2)')
    assert replay.complete('other', job, record)['status'] == 'protected_test_change'


def test_runtime_retry_starts_from_last_executed_suite(replay):
    from repair_js_baselines import runtime_candidates

    job = sample()
    key = "javascript/example/entry_000/attempt_01"
    result = replay.OUT / key / "incremental/result.json"
    run = {"output": "TypeError: missing fixture"}
    saved = dict(status="protected_test_change", digest="abc", actions=[["model_a", "repair"]],
                 suites={"model_a": "last suite"}, results={"model_a": dict(original=run, buggy=run)})
    replay.save(result, saved)
    candidates = [(key, job, dict(digest="abc", results={}))]
    _, updated, record = next(runtime_candidates(replay.OUT, candidates))
    assert updated["suites"] == saved["suites"]
    assert record["results"] == saved["results"]
    saved["results"]["model_a"]["original"] = {"output": "Expected: 2"}
    replay.save(result, saved)
    assert not list(runtime_candidates(replay.OUT, candidates))


def test_offline_replay_only_executes_saved_allowed_variants(replay, monkeypatch, tmp_path):
    import replay_js_runtime_offline as offline

    monkeypatch.setattr(offline, 'BASE', tmp_path / 'base')
    monkeypatch.setattr(offline, 'OUT', tmp_path / 'previous')
    monkeypatch.setattr(offline, 'DEST', tmp_path / 'results')
    monkeypatch.setattr(replay, 'agent', lambda *_: pytest.fail('unexpected model request'))
    key = 'javascript/demo/entry_000/attempt_01'
    folder = offline.BASE / key / 'incremental'
    replay.save(folder / 'result.json', dict(actions=[['model_a', 'repair']]))
    job = sample()
    original = job['suites']['model_a']
    fixed = "jest.spyOn(dep, 'fetch'); " + original
    replay.save(folder / 'model_a_0.json', fixed)
    replay.save(folder / 'model_a_1.json', original.replace('toBe(1)', 'toBe(2)'))
    replay.save(folder / 'model_a_2.json', fixed)
    seen = []

    def execute(payload, log):
        seen.append(payload['suites']['model_a'])
        return {'model_a': pair()}

    monkeypatch.setattr(offline, 'execute', execute)
    for _ in range(2):
        _, outcomes = offline.run((key, job, {}))
        assert list(outcomes.values()) == ['missing_suite', 'missing_suite']
    assert seen == [original, fixed]


def test_second_suite_only_never_calls_judge_or_first_agent(replay, monkeypatch):
    job = sample()
    first = pair()
    record = dict(results={'model_a': first}, digest='hash')
    calls = []

    def agent(language, label):
        calls.append(label)
        assert label == 'model_b'
        return SimpleNamespace(generate_tests=lambda *_: "test('b', () => expect(f()).toBe(1))")

    def execute(payload, log):
        assert list(payload['suites']) == ['model_b']
        return {'model_b': pair()}

    monkeypatch.setattr(replay, 'agent', agent)
    monkeypatch.setattr(replay, 'execute', execute)
    result = replay.complete('second', job, record, tests_only=True)
    assert result['status'] == 'needs_judge'
    assert result['results']['model_a'] == first
    assert result['validation'] is None
    assert calls == ['model_b']
