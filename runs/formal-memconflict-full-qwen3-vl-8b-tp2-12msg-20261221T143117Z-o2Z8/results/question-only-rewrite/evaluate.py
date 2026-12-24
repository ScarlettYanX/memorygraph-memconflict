import json,sqlite3,tempfile
from pathlib import Path
from contextlib import closing
from memorygraph.mcp.server import MemoryGraphMCPServer
from memorygraph.api import _fts_query,_canonical_timestamp
import memorygraph.retrieval.fusion as fusion
o=Path(__file__).resolve().parent
qs=json.loads((o/'frozen-queries.json').read_text())
k=lambda s,i:f'{s}:dialogue_turn_{i}:{2*(i-1)}'
targets=[[k(3,2)],[k(3,2)],[k(3,1)],[k(3,3),k(3,4)],[k(3,3)],[k(3,4)]]+[[k(4,1),k(4,2)]]*2+[[k(4,1)]]*4
rows=[]
for idx,(q,keys) in enumerate(zip(qs,targets)):
 f=Path(q['path']);d=json.loads(f.read_text());rr=json.loads((Path(d['answer_trace'])/'recall.jsonl').read_text().splitlines()[-1]);args=rr['request']['params']['arguments'];orig=rr['response']['result']['structuredContent']['hits']
 row=dict(case=f.parent.name,group='diagnosis' if idx<6 else 'holdout',question=q['question'],evidence=keys,arms=[])
 with tempfile.TemporaryDirectory() as td:
  db=Path(td)/'copy.db'
  with closing(sqlite3.connect((f.parents[2]/'memory.db').as_uri()+'?mode=ro',uri=True)) as a,closing(sqlite3.connect(db)) as b:
   a.backup(b)
   for t in ('embeddings','search_documents'):
    b.execute('delete from '+t+' where resource_type=? and resource_id in(select id from claims where system_from>?)',('claim',_canonical_timestamp(args['as_of'])))
   b.commit()
  srv=MemoryGraphMCPServer(str(db));m=srv.memory;bank=m.get_bank(args['bank']).id
  for query in (args['query'],q['rewrite']):
   ar=dict(args,query=query);hits=srv.handle_message(dict(rr['request'],params={'name':'recall','arguments':ar}))['result']['structuredContent']['hits']
   sig=lambda h:[(x['source_key'],x['claim_id'],x['score']) for x in h]
   full=[];old=fusion.reciprocal_rank_fusion
   def capture(*a,**kw):
    result=old(*a,**kw);full.extend(result);return result
   fusion.reciprocal_rank_fusion=capture
   try:m.retriever.search(bank_id=bank,lexical_query=_fts_query(query),semantic_query=query,limit=125)
   finally:fusion.reciprocal_rank_fusion=old
   ranks=[]
   for key in keys:
    ids={r[0] for r in m.connection.execute("select v.claim_id from claim_evidence v join observations obs on obs.id=v.observation_id where v.stance='supports' and obs.source_key=?",(key,))}
    ranks.append(dict(source=key,fusion=next((i for i,x in enumerate(full,1) if x.resource_id in ids),None),top5=next((i for i,x in enumerate(hits,1) if x['source_key']==key),None)))
   row['arms'].append(dict(query=query,ranks=ranks,matches_archive=sig(hits)==sig(orig),hits=sig(hits)))
  srv.close()
 rows.append(row)
(o/'paired-ranks.json').write_text(json.dumps(rows,indent=2))
doc=['# 仅用原题面的关键词改写','固定停用词过滤、保留词序、去重。查询文件在核验复核题证据前冻结。复核集按评分落盘顺序取先前首八题之外的前六题。两组均在相同临时数据库前缀上重放原生 MCP；时间点、五条上限和词数预算不变。命中按指定直接更新原文的 source_key 判定，不等同于 Judge 打分。融合名次取能返回该原文的支持 Claim 的最佳名次；125 名之后未进候选。多条原文按表中顺序一一对应。','|样本|原查询 → 改写|更新原文|融合排名 原 → 新|最终前五位置 原 → 新|复现原前五|','|---|---|---|---|---|---|']
for r in rows:
 a,b=r['arms']
 def vals(arm,k):return '/'.join(str(x[k] or '—') for x in arm['ranks'])
 line='| '+' | '.join([r['case'],a['query']+' → '+b['query'],', '.join(r['evidence']),vals(a,'fusion')+' → '+vals(b,'fusion'),vals(a,'top5')+' → '+vals(b,'top5'),str(a['matches_archive'])])+' |';doc.append(line);print(line)
(o/'question-only-rewrite-report.md').write_text('\n\n'.join(doc[:2])+'\n\n'+'\n'.join(doc[2:])+'\n')
