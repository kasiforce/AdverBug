"""Reevaluate zero-coverage Luna targets; instrument IndexImage child JVMs."""
import concurrent.futures
import copy
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent
ORIGINAL = OUT.parent / 'original'
IMAGES = {'ofdrw': 'java-repo-ofdrw:latest', 'flink': 'adverbug-flink-check:latest', 'TwelveMonkeys': 'java-repo-twelvemonkeys:latest', 'undertow': 'java-repo-undertow:latest'}
spec = importlib.util.spec_from_file_location('eval_java', ROOT / 'eval/eval_java.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

def run(project, index, original):
    item = copy.deepcopy(original)
    item.pop('evaluation', None)
    child_agent = project == 'TwelveMonkeys' and item['full_class_name'] == 'com.twelvemonkeys.image.IndexImage'
    if child_agent:
        marker = 'command.add("-Djava.awt.headless=true");'
        agent = 'command.add("-javaagent:/root/.m2/repository/org/jacoco/org.jacoco.agent/0.8.14/org.jacoco.agent-0.8.14-runtime.jar=destfile=/results/jacoco.exec,append=true");\n        '
        files = item['generated_test_files']
        assert len(files) == 1 and files[0]['code'].count(marker) == 1
        files[0]['code'] = files[0]['code'].replace(marker, agent + marker)
        assert len(item['generated_tests']) == 1 and item['generated_tests'][0].count(marker) == 1
        item['generated_tests'][0] = item['generated_tests'][0].replace(marker, agent + marker)
    folder = OUT / project
    folder.mkdir(parents=True, exist_ok=True)
    result = mod.evaluate_instance(image=IMAGES[project], item=item, index=index, output_dir=folder, jacoco_version='0.8.14', timeout=1200, keep_logs=True, keep_individual_xml=True)
    record = {'project':project,'original_index':index,'child_jvm_instrumented':child_agent,'input':item,'evaluation':result}
    path=folder / (result['instance_id'] + '.json')
    path.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
    print('DONE',project,result['instance_id'],result.get('failure_stage'),(result.get('coverage') or {}).get('target_function'),flush=True)
    return {'project':project,'instance_id':result['instance_id'],'file':str(path.relative_to(OUT)), 'evaluation':result}

jobs=[]
for project in IMAGES:
    for index,item in enumerate(json.loads((ORIGINAL/project/'evaluated_results.json').read_text())):
        line=(((item.get('evaluation') or {}).get('coverage') or {}).get('target_function') or {}).get('line') or {}
        if not line.get('covered',0):
            jobs.append((project,index,item))
print('Selected',len(jobs),'targets',flush=True)
results=[]
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    futures=[pool.submit(run,*job) for job in jobs]
    for future in concurrent.futures.as_completed(futures):
        results.append(future.result())
(OUT/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
