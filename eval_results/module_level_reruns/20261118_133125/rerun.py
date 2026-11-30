import concurrent.futures,json,subprocess,sys,time
from pathlib import Path
r=Path('/data/home/cjy/Adver_bug')
run=Path(Path('/tmp/adverbug_module_rerun_path').read_text())
jobs=json.loads((run/'jobs.json').read_text())
# Start with the small ESLint and jc projects, then process the remaining projects.
jobs.sort(key=lambda j:(j['project'] not in ['eslint','jc'],j['language'],j['project']))
(run/'logs').mkdir(exist_ok=True)
def execute(j):
 lang=j['language'];name=j['project'];script='eval_js.py' if lang=='js' else 'eval_py.py'
 cmd=[sys.executable,str(r/'eval'/script),'--data-file',j['input'],'--output-dir',j['output'],'--image',j['image'],'--workers','2','--timeout','1200','--merge-file-coverage','--keep-logs']
 if lang=='python':cmd+=['--keep-individual-json']
 log=run/'logs'/f'{lang}_{name}.log'
 print('START',lang,name,flush=True)
 with log.open('w') as f:
  result=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT)
 out={**j,'exit_code':result.returncode,'log':str(log)}
 p=Path(j['output'])/'summary.json'
 if p.exists():
  s=json.loads(p.read_text());out['summary']={k:s.get(k) for k in ['target_count','evaluated_count','compile_pass_count','test_pass_count']};out['merge']=s.get('merge')
 (run/'logs'/f'{lang}_{name}.status.json').write_text(json.dumps(out,indent=2))
 print('DONE',lang,name,result.returncode,out.get('summary'),flush=True)
 return out
with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
 results=list(ex.map(execute,jobs))
(run/'batch_status.json').write_text(json.dumps(results,indent=2))
print('FINISHED',run,flush=True)
