import os,subprocess,sys,time,json,re
from pathlib import Path
from statistics import median
from xml.etree import ElementTree as ET
t=Path(__file__).parent
venv=t/'venv'
cases={
 'ruff':('scripts/check_changed_python.py','ruff.diff',['tests.test_changed_python']),
 'graph':('src/theseus_repo_search/local_graph_cache.py','graph.diff',['tests.test_local_graph_cache','tests.test_graph_csv_values']),
}
def run(case,i,negative=False):
 file,diff,tests=cases[case]
 out=t/f'{case}-{i}';out.mkdir()
 env={**os.environ,'PYTHONPATH':'src:.','COVERAGE_FILE':str(out/'.coverage'),'PATH':str(venv/'bin')+':'+('/usr/bin:/bin' if negative else os.environ['PATH'])}
 if negative:tests=['tests.test_graph_csv_values']
 commands=[
 [str(venv/'bin/python'),'-m','coverage','run','--branch','--include='+file,'-m','unittest','-v',*tests],
 [str(venv/'bin/python'),'-m','coverage','xml','-o',str(out/'python.xml')],
 [str(venv/'bin/diff-cover'),str(out/'python.xml'),'--diff-file',str(t/diff),'--branch-coverage','--fail-under','80','--total-percent-float','--format','json:'+str(out/'diff.json')]]
 timings=[]
 for n,args in enumerate(commands):
  start=time.perf_counter_ns()
  r=subprocess.run(args,env=env,capture_output=True,text=True,timeout=30)
  timings.append((time.perf_counter_ns()-start)/1e6)
  (out/f'{n}.log').write_text(r.stdout+r.stderr)
  if n==0:
   assert r.returncode==0,r.stderr[-2500:]
   m=re.search(r'Ran (\d+) tests?',r.stderr);assert m
   ran=int(m.group(1));skip=re.search(r'skipped=(\d+)',r.stderr);skipped=int(skip.group(1)) if skip else 0
  elif n==1 and r.returncode:
   assert negative and skipped==ran
   return {'ran':ran,'skipped':skipped,'status':'UNAVAILABLE_ALL_SKIPPED','phases_ms':timings,'xml_exit':r.returncode}
  elif n==2:
   assert r.returncode in (0,1),r.stderr
  else:assert r.returncode==0
 d=json.loads((out/'diff.json').read_text())
 assert file in d['src_stats'] and d['total_num_lines']>0
 return {'ran':ran,'skipped':skipped,'status':'PASS' if not skipped and not r.returncode else 'NOT_QUALIFIED','diff_exit':r.returncode,'phases_ms':timings,'total_ms':sum(timings),'diff':d}
result={}
for case in ('ruff','graph'):
 samples=[run(case,i) for i in range(3)]
 assert all(s['status']=='PASS' for s in samples)
 result[case]={'samples':samples,'median_ms':median(s['total_ms'] for s in samples)}
 print(case,result[case]['median_ms'],samples[0]['ran'],samples[0]['diff']['total_percent_covered'],flush=True)
result['all_skipped_control']=run('graph','no-native',True)
assert result['all_skipped_control']['skipped']==8
(t/'coverage-result.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
print(result['all_skipped_control'],flush=True)
