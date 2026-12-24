import hashlib,json,sqlite3,tempfile
from contextlib import closing,ExitStack
from pathlib import Path
import memorygraph.retrieval.fusion as fu
from memorygraph.mcp.server import MemoryGraphMCPServer
from memorygraph.api import _fts_query,_canonical_timestamp
o=Path(__file__).resolve().parent
prev=o.parent/'question-only-rewrite'
load=lambda p:json.loads(p.read_text())
frozen=load(o/'frozen-expanded-queries.json')['queries']
def sig(h):return [(v['source_key'],v['claim_id'],v['score']) for v in h]
def call(server,rr):
    return server.handle_message(rr)['result']['structuredContent']['hits']
rows=[]
with ExitStack() as stack:
    contexts=[]
    for p,q,prior in zip(load(prev/'frozen-queries.json'),frozen,load(prev/'paired-ranks.json')):
        assert p['question']==q['question']==prior['question']
        path=Path(p['path']);d=load(path)
        rr=json.loads((Path(d['answer_trace'])/'recall.jsonl').read_text().splitlines()[-1])
        args=rr['request']['params']['arguments'];cutoff=_canonical_timestamp(args['as_of'])
        db=Path(stack.enter_context(tempfile.TemporaryDirectory()))/'prefix.db'
        with closing(sqlite3.connect((path.parents[2]/'memory.db').as_uri()+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(db)) as dst:
            src.backup(dst)
            for t in ('search_documents','embeddings'):
                dst.execute('delete from '+t+' where resource_type=? and resource_id in(select id from claims where system_from>?)',('claim',cutoff))
            dst.commit()
        srv=MemoryGraphMCPServer(str(db));stack.callback(srv.close)
        assert sig(call(srv,rr['request']))==sig(rr['response']['result']['structuredContent']['hits'])
        contexts.append((srv,rr['request'],args,q,prior))
    assert len(contexts)==12
    print('Baseline verified 12/12',flush=True)
    for srv,req,args,q,prior in contexts:
        m=srv.memory; bank=m.get_bank(args['bank']).id; ret=m.retriever
        original_search=ret.search
        def route(query):
            all_hits=[];old=fu.reciprocal_rank_fusion
            def capture(*a,**kw):
                ranked=old(*a,**kw);all_hits.extend(ranked);return ranked
            fu.reciprocal_rank_fusion=capture
            try:original_search(bank_id=bank,lexical_query=_fts_query(query),semantic_query=query,limit=125)
            finally:fu.reciprocal_rank_fusion=old
            return all_hits
        source=route(args['query']);exp=route(q['expanded'])
        lists={k:[(x.resource_type,x.resource_id) for x in v[:125]] for k,v in [('original',source),('expanded',exp)]}
        fused=fu.reciprocal_rank_fusion(lists,rank_constant=60)
        row=dict(case=prior['case'],group=prior['group'],question=q['question'],expanded=q['expanded'],targets=prior['evidence'],original=prior['arms'][0],stop=prior['arms'][1])
        for arm,ranking in [('A',exp),('B',fused)]:
            ret.search=lambda **kw:ranking[:125]
            try:
                hits=call(srv,req)
                base=dict(bank_id=bank,query_text=args['query'],as_of=args['as_of'])
                narrow=m.recall(**base,max_items=25,max_tokens=args.get('max_tokens',256))
                wide=m.recall(**base,max_items=125,max_tokens=100000)
                results=[]
                for key in prior['evidence']:
                    ids={v[0] for v in m.connection.execute("select claim_id from claim_evidence v join observations s on s.id=v.observation_id where s.source_key=? and stance='supports'",(key,))}
                    rank=next((j for j,x in enumerate(ranking,1) if x.resource_id in ids),None)
                    loc=lambda arr:next((j for j,x in enumerate(arr,1) if x.event_id==key),None)
                    widepos=loc(wide);rawpos=loc(narrow);pos=next((j for j,x in enumerate(hits,1) if x['source_key']==key),None)
                    reason='命中' if pos else '候选之外' if rank is None or rank>125 else '前五之外' if rawpos or (widepos and widepos>5) else '词数预算/条数限制' if widepos else '资格过滤'
                    results.append(dict(source=key,fusion=rank,top5=pos,native=rawpos,wide=widepos,reason=reason))
                row[arm]=dict(ranks=results,hits=sig(hits))
            finally:ret.search=original_search
        rows.append(row)
(o/'paired-ranks.json').write_text(json.dumps(rows,indent=2,ensure_ascii=False))
doc=['# 通用主题词扩展：十二题配对重放','12/12 原始前五的来源、Claim、顺序、分数完全一致。扩展器只接收题面，使用预定义生活主题词表。A 使用一条扩展查询。B 对原查询与 A 的各前125条 Claim 序列做等权 RRF（k=60），再取125条。两组沿用原始题面的时点、可见性、去重和词数预算。按相同指定原文判定命中。每项为最佳支持 Claim 的融合排名/原文最终名次；横线表示无对应名次。多条原文以分号分隔。']
for group in ('diagnosis','holdout'):
    sub=[r for r in rows if r['group']==group];doc+=['## '+group,'|题目|原查询|去停用词|A|B|A/B 未命中位置|','|---|---|---|---|---|---|']
    for r in sub:
        fmt=lambda arm:'; '.join(f"{x['fusion'] or '-'}/{x['top5'] or '-'}" for x in r[arm]['ranks'])
        why=lambda arm:','.join(x['reason'] for x in r[arm]['ranks'])
        doc+=['|'+r['case']+'|'+'|'.join(fmt(k) for k in ('original','stop','A','B'))+'|'+why('A')+' / '+why('B')+'|']
    doc+=['命中题数（原始、去停用词、A、B）：'+str([sum(any(x['top5'] for x in r[k]['ranks']) for r in sub) for k in ('original','stop','A','B')])]
(o/'report.md').write_text('\n'.join(doc)+'\n')
print('\n'.join(doc[2:]))
