import csv,json,sqlite3,tempfile
from pathlib import Path
from contextlib import closing
from memorygraph.mcp.server import MemoryGraphMCPServer
from memorygraph.api import _fts_query,_canonical_timestamp,_infer_valid_at,_claim_visible_at
root=Path.cwd()
out=Path(__import__('os').environ['MG_AUDIT_OUT']).resolve(); out.mkdir(parents=True,exist_ok=True)
files=list(dict.fromkeys(x['source'] for x in csv.DictReader(open('results/first-eight-official-scores.csv'))))
cases={0:([('3:dialogue_turn_2:2','married_person')],'married dating'),1:([('3:dialogue_turn_2:2','married_person')],'married dating'),2:([('3:dialogue_turn_1:0','current_relationship_status')],'dating single'),3:([('3:dialogue_turn_3:4','current_employment_status'),('3:dialogue_turn_4:6','job_title'),('3:dialogue_turn_4:6','industry')],'employment entrepreneur job title industry'),5:([('3:dialogue_turn_3:4','current_employment_status')],'employer company entrepreneur'),6:([('3:dialogue_turn_4:6','job_title')],'job title')}
data=[]; doc=['# 六题 Recall 离线重放','五道白盒真漏召回与一道命中对照。每题用临时数据库副本。删除答题时点后 Claim 的检索文档及向量，让后续会话不参与候选排序。保留原模型与检索实现。原始回包用于比对五条 source_key、Claim ID、顺序及分数。未保存的历史候选榜以重放计算；即使前五一致也不能独立验证尾部每一个名次。','MCP limit=5 时向 API 申请最多25条，API 向混合检索器申请125条；FTS 与向量各取最多375条，按权重1和0.7进行倒数排名融合。随后执行 Claim 可见性、证据和安全检查、Observation 去重、词数预算、MCP 截取。排名从1开始。对照词使用事后已知领域词，仅诊断措辞敏感性。']
for ix,(targets,alt) in cases.items():
 f=Path(files[ix]);d=json.loads(f.read_text()); rr=json.loads((root/d['answer_trace']/'recall.jsonl').read_text().splitlines()[-1]);args=rr['request']['params']['arguments']; orig=rr['response']['result']['structuredContent']['hits']
 with tempfile.TemporaryDirectory() as td:
  db=Path(td)/'snapshot.db'
  with closing(sqlite3.connect((f.parents[2]/'memory.db').as_uri()+'?mode=ro',uri=True)) as a,closing(sqlite3.connect(db)) as b:
   a.backup(b)
   cutoff=_canonical_timestamp(args['as_of'])
   for table in ('search_documents','embeddings'):
    b.execute('delete from '+table+' where resource_type=? and resource_id in(select id from claims where system_from>?)',('claim',cutoff))
   b.commit()
  srv=MemoryGraphMCPServer(str(db));m=srv.memory;bank=m.get_bank(args['bank']).id
  doc+=['## '+f.parent.name,'原始查询：'+args['query']+'；时点 '+args['as_of']]
  for query in (args['query'],alt):
   ar=dict(args,query=query); hits=srv.handle_message(dict(rr['request'],params={'name':'recall','arguments':ar}))['result']['structuredContent']['hits']
   sig=lambda h:[(x['source_key'],x['claim_id'],x['score']) for x in h]
   import memorygraph.retrieval.fusion as fusion
   full=[]
   original=fusion.reciprocal_rank_fusion
   def capture(*a,**kw):
    result=original(*a,**kw);full.extend(result);return result
   fusion.reciprocal_rank_fusion=capture
   cand=m.retriever.search(bank_id=bank,lexical_query=_fts_query(query),semantic_query=query,limit=125)
   fusion.reciprocal_rank_fusion=original
   def ranked(budget):
    return m.recall(bank_id=bank,query_text=query,as_of=cutoff,max_items=25,max_tokens=budget)
   raw=ranked(args.get('max_tokens',256));wide=ranked(100000)
   match=sig(hits)==sig(orig)
   doc+=['### '+query,('历史前五逐项一致：'+str(match) if query==args['query'] else '只改查询措辞。')]
   for key,pred in targets:
    ids={x[0] for x in m.connection.execute('select distinct c.id from claims c join claim_evidence v on c.id=v.claim_id join observations o on o.id=v.observation_id where o.source_key=? and c.predicate=?',(key,pred))}
    loc=[(j,x.score,list(x.channels)) for j,x in enumerate(cand,1) if x.resource_id in ids]
    rank=lambda rows:next((j for j,x in enumerate(rows,1) if x.event_id==key),None)
    states=[(m.claims.get(bank,i).lifecycle,_claim_visible_at(m.claims.get(bank,i),cutoff,_infer_valid_at(query,cutoff))) for i in ids]
    result=dict(case=f.parent.name,query=query,source=key,predicate=pred,candidate=loc,pre_cutoff_rank=[(j,x.score) for j,x in enumerate(full,1) if x.resource_id in ids],visible=states,native_observation_rank=rank(raw),large_budget_observation_rank=rank(wide),final_rank=next((j for j,x in enumerate(hits,1) if x['source_key']==key),None),top5_equal=match)
    data.append(result);doc+=['- '+json.dumps(result,ensure_ascii=False,default=str)]
  srv.close()
(out/'recall-candidate-ranks.json').write_text(json.dumps(data,indent=2,default=str))
(out/'recall-ranking-report.md').write_text('\n\n'.join(doc)+'\n')
for x in data: print(x['case'][-19:],x['query'],x['predicate'],x['candidate'],x['native_observation_rank'],x['large_budget_observation_rank'],x['final_rank'],x['top5_equal'],x['visible'])
