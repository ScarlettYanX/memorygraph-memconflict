"""Replay individual archived extraction attempts in disposable banks. Never call an LLM."""
import collections,json,os,tempfile
from pathlib import Path
from dataclasses import asdict
from memorygraph.providers.openai_compatible import _source_bundle_payload,_structured_output
from offline_replay import Replay,MemoryGraph,pv,challenge_policy
from span_relocator import hydrate
from id_guard import match_leaks
from datetime_parser import normalize_candidates
def read(p):return json.loads(p.read_text())
class Archived(Replay):
 def __init__(self,raw):
  super().__init__({},True,{})
  self.raw=raw
 def extract(self,bundle):
  if match_leaks(_structured_output(self.raw)):raise ValueError('example_id_leak')
  orig={'payload':_source_bundle_payload(bundle)}
  hydrated,parsed,spans,removed,missing=hydrate(self.raw,orig)
  parsed,times=normalize_candidates(parsed)
  hydrated['output_text']=json.dumps(parsed)
  self.audit.update(spans=spans,removed=removed,missing=missing,time=times)
  self.record=dict(request=dict(input=json.dumps(orig)),response=hydrated)
  return super().extract(bundle)
def replay(path,d,out):
 provider=Archived(read(path/'01-memorygraph_extract/raw-response.json'))
 with tempfile.TemporaryDirectory(dir=out) as td,MemoryGraph.open(Path(td)/'memory.db') as mg:
  bank=mg.create_bank('project:memconflict-'+d['persona'])
  pv.log_dir=Path(td);pv.context=dict(session_id=d['session'])
  ids=[]
  for o in read(path/'observations.json'):
   role=o['original']['role']
   ob=mg.observe(o['original']['content'],bank=bank.id,source_key=o['source_key'],actor_type='user' if role=='user' else 'agent',trust_class='owner_explicit' if role=='user' else 'model_generated',observed_at=o['observed_at'],metadata={'dataset_session_id':d['session'],'dataset_role':role})
   ids.append(ob.id)
  report=mg.run_dream(bank=bank.id,provider=provider,observation_ids=tuple(ids))
  committed=[dict(id=r[0],predicate=r[1],value=r[2]) for r in mg.connection.execute('select id,predicate,object_value_json from claims')]
  return dict(status=report.status.value,error=report.error_message,claims=committed,audit=provider.audit)
def main():
 r=Path(os.environ['R']);out=Path(os.environ['OUT']);cases={};challenge_policy.install()
 for f in r.glob('units/*/traces/*/batch-result.json'):
  d=read(f)
  if d['generated_claims'] and not d['metrics']['committed']:cases[r/d['trace']]=(d,'zero')
 for f in r.glob('units/*/traces/*/attempts/*/batch-attempt-result.json'):
  d=read(f);err=str(d.get('native_error',''))+' '+str(d.get('error',''))
  if d['status']=='failed' and any(v in err.lower() for v in ('timezone','isoformat','half-open','timestamp')):cases[f.parent]=(d,'time')
 with (out/'archive-replay.jsonl').open('w') as stream:
  for folder,(d,group) in sorted(cases.items()):
   a=read(folder/'candidate-audit.json')
   skips=collections.Counter(str(v[1]) for v in a.get('skips',[]))
   issues=collections.Counter()
   native=folder/'native-dream-report.json'
   if native.exists():
    for pr in read(native).get('proposal_results',[]):issues.update(i['code'] for i in pr['validation']['issues'])
   try:result=replay(folder,d,out)
   except Exception as e:result=dict(status='failed',error=repr(e),claims=[])
   row=dict(path=str(folder),key=[d['persona'],d['key']],group=group,old=dict(offset=a.get('offset_rejects',0),reference=a.get('reference_rejects',0),skips=skips,issues=issues),**result)
   stream.write(json.dumps(row,default=str)+'\n');stream.flush()
if __name__=='__main__':main()
