import argparse,json,sqlite3,tempfile
from pathlib import Path
from contextlib import closing
from memorygraph.mcp.server import MemoryGraphMCPServer
from memorygraph.api import _canonical_timestamp
from query_expansion import expand

p=argparse.ArgumentParser()
p.add_argument("db",type=Path)
p.add_argument("bank")
p.add_argument("as_of")
p.add_argument("question")
p.add_argument("--run",type=Path,required=True)
a=p.parse_args()
snapshot=json.loads((a.run/"config.snapshot.yaml").read_text())
assert snapshot["config"]["query_expansion"]=="A"
rules=snapshot["prompt"]
with tempfile.TemporaryDirectory() as tmp:
    db=Path(tmp)/"graph.db"
    with closing(sqlite3.connect(a.db.resolve().as_uri()+"?mode=ro",uri=True)) as src,closing(sqlite3.connect(db)) as dst:
        src.backup(dst)
        for table in ("search_documents","embeddings"):
            dst.execute("delete from "+table+" where resource_type='claim' and resource_id in (select id from claims where system_from>?)",(_canonical_timestamp(a.as_of),))
        dst.commit()
    s=MemoryGraphMCPServer(str(db))
    result={}
    try:
        for label,q in (("original",a.question),("expanded",expand(a.question,rules))):
            req=dict(jsonrpc="2.0",id=1,method="tools/call",params=dict(name="recall",arguments=dict(bank=a.bank,query=q,as_of=a.as_of,limit=5)))
            result[label]=dict(query=q,response=s.handle_message(req))
    finally:
        s.close()
    output=a.run/"reports/recall-comparison.json"
    with output.open("x") as f:
        json.dump(result,f,indent=2,ensure_ascii=False)
