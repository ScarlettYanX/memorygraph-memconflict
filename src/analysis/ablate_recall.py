import json,sqlite3,tempfile,os,collections
from pathlib import Path
from contextlib import closing
from memorygraph.api import _canonical_timestamp
from memorygraph.mcp.server import MemoryGraphMCPServer
from query_expansion import expand
def run(project,archive,out):
 rules=json.loads((project/'prompts/expansion/topic_synonyms_v1.json').read_text())
 results=[]
 for f in sorted((archive/'questions').glob('*.json')):
  x=json.loads(f.read_text());args=x['request'];p=Path(x['scored_path'])
  with tempfile.TemporaryDirectory() as td:
   db=Path(td)/'copy.db'
   with closing(sqlite3.connect((p.parents[2]/'memory.db').as_uri()+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(db)) as dst:
    src.backup(dst)
    for table in ('embeddings','search_documents'):
     dst.execute('delete from '+table+" where resource_type='claim' and resource_id in (select id from claims where system_from>?)",(_canonical_timestamp(args['as_of']),))
    dst.commit()
   srv=MemoryGraphMCPServer(str(db))
   try:
    for label,expand_on,budget,limit in [('baseline',0,256,5),('A',1,256,5),('budget',0,1024,5),('limit8',0,256,8),('limit10',0,256,10),('combined',1,1024,10)]:
     q=expand(x['question'],rules) if expand_on else args['query']
     req=dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name='recall',arguments=dict(args,query=q,max_tokens=budget,limit=limit)))
     hits=srv.handle_message(req)['result']['structuredContent']['hits']
     sig=lambda h:[(v['source_key'],v.get('claim_id'),v['score']) for v in h]
     if label=='baseline':assert sig(hits)==sig(x['original'])
     pairs={(v['claim']['id'],v['source']['source_key']) for v in x['targets']}
     seen={(h.get('claim_id'),h['source_key']) for h in hits}
     exact=len(pairs & seen);sources={k for _,k in seen}
     results.append(dict(case=x['case'],arm=label,query=q,exact_pairs=exact,supported_pairs=sum(k in sources for _,k in pairs),source_hit=any(k in sources for _,k in pairs),hits=sig(hits)))
   finally:srv.close()
 (out/'ablation.json').write_text(json.dumps(results))
 for arm in sorted({r['arm'] for r in results}):
  rows=[r for r in results if r['arm']==arm];print(arm,len(rows),sum(r['source_hit'] for r in rows),sum(r['supported_pairs'] for r in rows),sum(r['exact_pairs'] for r in rows))
if __name__=='__main__':run(*(Path(os.environ[k]) for k in ('P','AUD','OUT')))
