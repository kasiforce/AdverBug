"""Replay only agent-authored Jest options against unchanged generated tests."""
import concurrent.futures
import hashlib
import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent
TRAJECTORY = ROOT / 'results/agicto_gpt-6-luna_js_source_only/pdf.js_run/trajectories.json'
GENERATED = ROOT / 'results/agicto_gpt-6-luna_js_source_only/pdf.js.json'
spec = importlib.util.spec_from_file_location('eval_js', ROOT / 'eval/eval_js.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def digest(item):
    return {f['path']: hashlib.sha256(f['code'].encode()).hexdigest() for f in item['generated_test_files']}


def main():
    trajectories = json.loads(TRAJECTORY.read_text())
    entries = json.loads(GENERATED.read_text())
    selections = [(24, 'pdf.js__getDocument__229__24', 40, 'config'), (30, 'pdf.js__setHash__358__30', 48, 'moduleNameMapper')]
    jobs = []
    for index, key, message_index, option in selections:
        message = trajectories[key]['messages'][message_index]
        command = json.loads(message['tool_calls'][0]['function']['arguments'])['command']
        match = re.search(r"--" + option + r"='([^']+)'", command)
        assert match
        value = json.loads(match[1])
        item = entries[index]
        assert item['mini_swe_agent']['instance_id'] == key
        original = json.loads((OUT.parent / 'original/pdf.js/evaluated_results.json').read_text())[index]
        for field in ('generated_tests', 'generated_test_files', 'generated_config_files'):
            assert item.get(field) == original.get(field)
        jobs.append({'index': index, 'item': item, 'trajectory_key': key, 'message_index_zero_based': message_index, 'original_command': command, 'option': option, 'value': value, 'test_sha256_before': digest(item)})
    (OUT / 'inputs.json').write_text(json.dumps(jobs, ensure_ascii=False, indent=2) + '\n')
    shell = (ROOT / 'eval/js_eval_container.sh').read_text()
    block = 'agent_args=(--no-cache)\ncase "$test_file" in\n'
    for job in jobs:
        raw = json.dumps(job['value'], separators=(',', ':'))
        assert "'" not in raw
        block += '  ' + job['item']['test_file'] + ') agent_args+=(--' + job['option'] + " '" + raw + "') ;;\n"
    block += 'esac\n'
    shell = shell.replace('set +e\nADVER_TRACE_DISABLED', block + 'set +e\nADVER_TRACE_DISABLED')
    shell = shell.replace('--runTestsByPath "${test_files[@]}" \\', '--runTestsByPath "${test_files[@]}" "${agent_args[@]}" \\')
    script = OUT / 'container.sh'
    script.write_text(shell)
    mod.INSTANCE_SCRIPT = script

    def run(job):
        folder = OUT / 'pdf.js'
        folder.mkdir(exist_ok=True)
        result = mod.evaluate_instance(image='adverbug-js-pdfjs:loc100', item=job['item'], index=job['index'], output_dir=folder, timeout=1200, test_timeout=60, coverage_provider='babel', keep_logs=True, install_eval_deps=False)
        job['test_sha256_after'] = digest(job['item'])
        assert job['test_sha256_before'] == job['test_sha256_after']
        job['evaluation'] = result
        (folder / (result['instance_id'] + '.json')).write_text(json.dumps(job, ensure_ascii=False, indent=2) + '\n')
        print(job['trajectory_key'], json.dumps(result, ensure_ascii=False), flush=True)
        return job

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, jobs))
    (OUT / 'results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
