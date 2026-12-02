import json,csv,statistics,math
from pathlib import Path
root=Path('/data/home/cjy/Adver_bug');out=root/'eval_results/benchmark_difficulty_analysis'
runs={'python':{'luna':'agicto_gpt-6-luna_source_only_original','qwen':'qwen3_8_flash_source_only_20261130','deepseek':'deepseek_v4_1_flash_source_only_20261130'},'java':{'luna':'agicto_gpt-6-luna_source_only_original','qwen':'qwen3_8_flash_source_only_20261125'},'js':{'luna':'agicto_gpt-6-luna_source_only_original','qwen':'qwen3_8_flash_source_only_20261201'}}
groups={};records=[]
for lang,models in runs.items():
 for model,run in models.items():
  base=root/'eval_results'/lang/run
  for p in sorted((base/'original').glob('*/evaluated_results.json')):
   project=p.parent.name.replace('sktime_serial','sktime').replace('llmgen_java_netbeans_claude_code_gui','netbeans').replace('llmgen_java_resforge','resforge')
   for r in json.loads(p.read_text()):
    e=r['evaluation']; evidence_parent=p.parent; key=(lang,project,r['src_file'],r['name'],r.get('start_line'))
    if lang=='js' and model=='luna' and project=='pdf.js':
     for rep in json.loads((base/'agent_config_replay/results.json').read_text()):
      if rep['item']['name']==r['name']:
       # replay stores the updated record under item
       e=rep['evaluation']; evidence_parent=base/'agent_config_replay/pdf.js'
    cov=e.get('coverage',{}).get('target_function') or {}
    v={k:r.get(k) for k in ['loc','complexity','loose_project_outgoing_degree','param_count']}
    v.update(lang=lang,model=model,project=project,name=r['name'],src=r['src_file'],start=r.get('start_line'),instance=e['instance_id'],path=str(p.relative_to(root)),log=str((evidence_parent/e.get('log','')).relative_to(root)),compile=e.get('compile_pass'),passed=e.get('test_pass'),tests=(e.get('test_summary') or {}).get('total',0),stage=e.get('failure_stage'))
    for m in ['line','branch']:
     c=cov.get(m) or {};v[m+'_total']=c.get('total');v[m+'_covered']=c.get('covered');v[m+'_rate']=c.get('covered',0)/c['total'] if c.get('total') else None
    v['usable']=bool(v['compile'] and v['tests']>0 and v['line_rate'] is not None)
    groups.setdefault(key,{})[model]=v;records.append(v)
with (out/'function_results.csv').open('w') as f:
 w=csv.DictWriter(f,fieldnames=list(records[0]));w.writeheader();w.writerows(records)
summary=[]
for key,ms in groups.items():
 if len(ms)!=len(runs[key[0]]):continue
 vs=list(ms.values());valid=[v for v in vs if v['usable']];ls=[v['line_rate'] for v in valid];bs=[v['branch_rate'] for v in valid if v['branch_rate'] is not None]
 v=vs[0];s={k:v[k] for k in ['lang','project','name','src','start','loc','complexity','loose_project_outgoing_degree','param_count']};s.update(models=len(ms),usable=len(valid),mean_line=statistics.mean(ls) if ls else None,min_line=min(ls) if ls else None,max_line=max(ls) if ls else None,spread_line=max(ls)-min(ls) if ls else None,mean_branch=statistics.mean(bs) if bs else None)
 for model,x in ms.items():s[model]=x['line_rate'];s[model+'_usable']=x['usable']
 summary.append(s)
(out/'analysis.json').write_text(json.dumps({'runs':runs,'matched_functions':summary},ensure_ascii=False,indent=2))
for lang,models in runs.items():
 print('\nLANG',lang,'matched',sum(s['lang']==lang for s in summary))
 for model in models:
  vs=[v for v in records if v['lang']==lang and v['model']==model];valid=[v for v in vs if v['usable']]; print(model,'n',len(vs),'usable',len(valid),'macro',round(statistics.mean(v['line_rate'] for v in valid)*100,1),'ceiling>=95',sum(v['line_rate']>=.95 for v in valid),'low<70',sum(v['line_rate']<.7 for v in valid))
 valid=[s for s in summary if s['lang']==lang and s['usable']==s['models']]
 print('COMMON VALID',len(valid),'all>=95',sum(s['min_line']>=.95 for s in valid),'all<70',sum(s['max_line']<.7 for s in valid),'spread>=20',sum(s['spread_line']>=.2 for s in valid))
 print('LOW')
 for s in sorted(valid,key=lambda s:s['mean_line'])[:12]: print({k:v for k,v in s.items() if k not in ['src','start','param_count']})
 print('SPREAD')
 for s in sorted(valid,key=lambda s:-s['spread_line'])[:5]:print(s['project'],s['name'],s['start'],[(m,round(s[m]*100,1)) for m in models])
