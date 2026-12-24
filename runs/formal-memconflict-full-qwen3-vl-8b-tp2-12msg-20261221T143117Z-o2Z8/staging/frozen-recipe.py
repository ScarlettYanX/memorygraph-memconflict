import copy,hashlib,json,os,re,sys,time,urllib.error
from pathlib import Path
from uuid import uuid5,NAMESPACE_URL
from offline_replay import challenge_policy,_structured_output
prior,diag,previous=map(lambda x:Path(x).resolve(),sys.argv[1:4])
ns={"__name__":"probe_helpers"}
exec(compile((diag/"paired.py").read_text().split("\nchallenge_policy.install()")[0],str(diag/"paired.py"),"exec"),ns)
recorded,wire_for,save,assess,inference=[ns[k] for k in ("recorded","wire_for","save","assess","inference")]
challenge_policy.install()
old_file=sorted((previous/"traces").glob("*/request.json"))[0]
instructions=json.loads(old_file.read_text())["instructions"]
old_object_rule='For abstract concepts, frequencies, or plain descriptors, use object.kind "string" (or "number"/"boolean"/"datetime") instead of inventing an entity reference.'
assert instructions.count(old_object_rule)==1
instructions=instructions.replace(old_object_rule,'For events, groups, activities, plans, and topics, ALWAYS use object.kind="string" and keep the exact specific name/proper noun from the source text (e.g., "marathon finals watch party", not generic "watch party"). Use object.kind="entity" ONLY if that exact local_id is already explicitly written in entities[] above; never invent ent_2/ent_3 in claims without declaring them first.',1)
instructions=instructions[:instructions.index("4. Keep entities[]")]+'''4. Set entities[].description to null, or at most 10 words. Return empty warnings and provider_notes unless there is a genuine extraction issue.
5. When the source states a condition or exception such as unless, except when, only if, 除非, or 仅当, include the complete condition in claims[].object.value. Do not rely on the evidence excerpt alone to preserve the condition. Include BOTH the specific activity/plan/people it applies to AND the condition/exception inside claims[].object.value (do not drop the target scope or turn it into a vague phrase like "not to cut things short").
6. Each Claim evidence span must point to a message explicitly containing the specific value, state, or exception in that Claim, not a lead-in message that only mentions the topic. Copy a verbatim, non-empty excerpt uniquely locatable in that message. Use the real message's short observation_id. The backend fills in evidence IDs and offsets. Never copy any example identifier or facts into the actual response.'''
def schema_patch(node):
    if isinstance(node,dict):
        pp=node.get("properties",{})
        if {"excerpt","observation_id","candidate_id","chunk_id","start_offset","end_offset"}<=pp.keys():
            node["properties"]={"observation_id":{"type":"string","description":"Exact short ID of an actual input Observation."},
                 "excerpt":{"type":"string","description":"Verbatim non-empty excerpt unique within that observation."}}
            node["required"]=["observation_id","excerpt"]
        for v in node.values():schema_patch(v)
    elif isinstance(node,list):
        for v in node:schema_patch(v)
text="I used to run once a week, and since March 2026 I run three times a week. I also watched the marathon finals. I avoid canceling my weekend rest unless there is an urgent deadline."
def esc(q):
    assert text.count(q)==1
    return dict(observation_id="EXAMPLE_MSG_1",excerpt=q)
def ex_claim(i,p,k,v,q,fr=None,to=None):
    return dict(local_id=f"clm_{i}",subject_local_id="ent_1",predicate=p,object={"kind":k,"value":v},
        polarity="positive",explicitness="explicit",extraction_confidence=.95,valid_from=fr,valid_to=to,
        evidence_spans=[esc(q)])
example={"entities":[dict(local_id="ent_1",name="speaker",entity_type="person",description=None,evidence_span=esc("I used to run once a week"))],
   "claims":[ex_claim(1,"former_running_frequency","string","once a week","I used to run once a week",to="2026-03"),
   ex_claim(2,"current_running_frequency","string","three times a week","since March 2026 I run three times a week",fr="2026-03"),
   ex_claim(3,"watched_event","string","marathon finals","I also watched the marathon finals."),
   ex_claim(4,"weekend_rest_boundary","string","avoids canceling weekend rest plans with family unless there is an urgent deadline",
        "I avoid canceling my weekend rest unless there is an urgent deadline.")],"warnings":[],"provider_notes":[]}
def enc(x):return json.dumps(x,sort_keys=True,separators=(",",":"))
def make_example(target):
    ex=copy.deepcopy(target)
    o=ex["payload"]["observations"][0]
    o.update(observation_id="EXAMPLE_MSG_1",source_key="EXAMPLE_source",content=text,observed_at="2026-03-20T00:00:00Z",effective_at=None)
    o["chunks"]=[dict(chunk_id="EXAMPLE_CHUNK_1",ordinal=0,content=text,start_offset=0,end_offset=len(text))]
    ex["payload"].update(observations=[o],bundle_id="EXAMPLE_bundle",bank_id="EXAMPLE_bank",alias_hints=[],metadata={})
    return ex
def match_leaks(v):
    if isinstance(v,str):
        return sorted(set(re.findall(r"\b(?:EXAMPLE_[A-Za-z0-9_]+|(?:cand_ex|obs_ex|chunk_ex)[A-Za-z0-9_]*)\b",v)))
    if isinstance(v,list):return sorted({s for x in v for s in match_leaks(x)})
    if isinstance(v,dict):return sorted({s for x in list(v.keys())+list(v.values()) for s in match_leaks(x)})
    return []

def hydrate(raw,real):
    d=copy.deepcopy(_structured_output(raw))
    o_by_msg={f"M{int(o['source_key'].rsplit(':',1)[1])+1:02d}":o
              for o in real["payload"]["observations"]}
    audit=[]
    def fill(s,kind,owner,i):
        msg=s.get("observation_id")
        q=s.get("excerpt")
        o=o_by_msg.get(msg)
        row=dict(kind=kind,local_id=owner,index=i,message=msg,excerpt=q)
        if o is None:
            row.update(status="unknown_message")
        elif not isinstance(q,str) or not q:
            row.update(status="empty_excerpt")
        else:
            content=o["content"]
            start=content.find(q)
            end=start+len(q)
            chunks=[c for c in o["chunks"] if c["start_offset"]<=start and end<=c["end_offset"]
                    and content[start:end]==q]
            if start<0:row.update(status="not_verbatim")
            elif content.find(q,start+1)>=0:row.update(status="ambiguous_excerpt")
            elif len(chunks)!=1:row.update(status="chunk_not_unique_or_cross_boundary")
            else:
                stable=enc([o["source_key"],kind,owner,i,q,start,end])
                row.update(status="filled",span=dict(candidate_id=str(uuid5(NAMESPACE_URL,stable)),
                     observation_id=o["observation_id"],chunk_id=chunks[0]["chunk_id"],
                     start_offset=start,end_offset=end,excerpt=q))
        audit.append(row)
        if kind=="entity" and row["status"]=="ambiguous_excerpt":
            # Retain the same-batch entity handle with a deliberately non-evidentiary
            # zero-length sentinel. Native Claim evidence remains separately validated.
            row["entity_handle_only"]=True
            return dict(candidate_id=str(uuid5(NAMESPACE_URL,enc([o["source_key"],kind,owner,i,q]))),
                observation_id=o["observation_id"],chunk_id=None,start_offset=0,end_offset=0,excerpt=q)
        return row.get("span")
    entities=[]
    for e in d["entities"]:
        s=fill(e["evidence_span"],"entity",e["local_id"],0)
        if s is not None:
            e["evidence_span"]=s
            entities.append(e)
    claims=[]
    removed=[]
    undeclared=[]
    names={e["local_id"] for e in d["entities"]}
    for c in d["claims"]:
        ss=[fill(s,"claim",c["local_id"],i) for i,s in enumerate(c["evidence_spans"])]
        missing=[]
        if c["subject_local_id"] not in names:
            missing.append(dict(field="subject_local_id",id=c["subject_local_id"]))
        obj=c["object"]
        if obj["kind"]=="entity" and (not isinstance(obj["value"],str) or obj["value"] not in names):
            missing.append(dict(field="object.value",id=obj["value"]))
        if missing:
            undeclared.append(dict(claim=c["local_id"],missing=missing))
            continue
        if ss and all(s is not None for s in ss):
            c["evidence_spans"]=ss
            claims.append(c)
        else:
            removed.append(c["local_id"])
    d["entities"],d["claims"]=entities,claims
    out=copy.deepcopy(raw)
    out["output_text"]=json.dumps(d,ensure_ascii=False)
    return out,d,audit,removed,undeclared
root=Path.cwd()
traces=root/"traces"
traces.mkdir(exist_ok=True)
import collections,hashlib,sqlite3
from contextlib import closing
from dataclasses import asdict
from offline_replay import Replay,MemoryGraph,pv
results=root/"results"
groups={"A":6,"B":12,"C":24}
sample=results/"sample.json"
ref=results/"reference.json"
assert hashlib.sha256(sample.read_bytes()).hexdigest()=="9ff5d91196656499844048f0f77edd0c19297f2059305729787893e1e93b2e42"
assert hashlib.sha256(ref.read_bytes()).hexdigest()=="8e146aed5a20e59a77f05db7d0dc63543e2df483c2317364190b720fe81b3d3d"
frozen=json.loads(sample.read_text())
assert frozen["persona"]=="40f2307d-0db0-8a7b-8187-c4162af0dad9" and frozen["session"]==4
assert len(frozen["rows"])==48 and len(json.loads(ref.read_text()))==21
def graph_dump(m):
    rows=[dict(r) for r in m.connection.execute("""select c.id,e.canonical_name subject,c.predicate,c.object_kind,
      coalesce(oe.canonical_name,c.object_value_json) object,c.polarity,c.lifecycle,c.valid_from,c.valid_to
      from claims c join entities e on e.id=c.subject_entity_id left join entities oe on oe.id=c.object_entity_id""")]
    for r in rows:
        r["evidence"]=[dict(e) for e in m.connection.execute("""select o.source_key,o.actor_type,e.excerpt,e.start_offset,e.end_offset,e.stance
            from claim_evidence e join observations o on o.id=e.observation_id where e.claim_id=?""",(r["id"],))]
    return rows
def prepare(g,b,lo,hi):
    base=wire_for(recorded(g,b))
    orig=json.loads(base["input"])
    short=copy.deepcopy(orig)
    inputs=short["payload"]["observations"]
    assert [int(o["source_key"].rsplit(":",1)[1])+1 for o in inputs]==list(range(lo,hi+1))
    for i,o in enumerate(inputs,lo):
        assert o["content"]==frozen["rows"][i-1][1]["content"]
        assert o["observed_at"].replace("Z","+00:00")==frozen["rows"][i-1][2]
        msg=f"M{i:02d}"
        o["observation_id"]=msg
        for j,c in enumerate(o["chunks"],1):c["chunk_id"]=f"{msg}_chunk_{j}"
    body=copy.deepcopy(base)
    body.update(instructions=instructions,temperature=.7,top_p=.8)
    schema_patch(body["text"]["format"]["schema"])
    assert body["text"]["format"]["strict"] is True
    body["input"]=[dict(role=r,content=v) for r,v in zip(("user","assistant","user"),(enc(make_example(short)),enc(example),enc(short)))]
    return base,orig,body
def request(folder,body):
    reqfile=folder/"request.json"
    if reqfile.exists():assert body==json.loads(reqfile.read_text())
    save(reqfile,body)
    (folder/"request-input.txt").write_text(json.dumps(body["input"],ensure_ascii=False,indent=2))
    rawfile=folder/"raw-response.json"
    timefile=folder/"request-timing.json"
    if rawfile.exists():return json.loads(rawfile.read_text()),json.loads(timefile.read_text())
    try:raw,t0,t1=inference(body)
    except urllib.error.HTTPError as e:
        save(folder/"request-error.json",dict(status=e.code,body=e.read().decode(errors="replace")))
        raise
    timing=dict(started=t0,ended=t1,wall_s=t1-t0)
    save(timefile,timing)
    save(rawfile,raw)
    return raw,timing

def apply(g,b,base,orig,raw,folder,db,row):
    tmp=db.with_name(f"pending-{b:02d}-{os.getpid()}.db")
    if db.exists():
        with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro",uri=True)) as src,closing(sqlite3.connect(tmp)) as dst:src.backup(dst)
    started=time.monotonic()
    with MemoryGraph.open(tmp) as mem:
        bank=mem.create_bank("stage3-frozen")
        ids=[]
        for o in orig["payload"]["observations"]:
            ob=mem.observe(o["content"],bank=bank.id,source_key=o["source_key"],actor_type=o["actor_type"],
                trust_class=o["trust_class"],observed_at=o["observed_at"],metadata={"dataset_session_id":4})
            ids.append(ob.id)
        row["candidate_claims"]=None
        row["committed"]=0
        audit={}
        try:d=_structured_output(raw)
        except Exception as e:row.update(failure="invalid_structured_output",error=repr(e))
        else:
            save(folder/"raw-candidates.json",d)
            row.update(candidate_claims=len(d["claims"]),candidate_entities=len(d["entities"]))
            leaks=match_leaks(d)
            save(folder/"id-leak-check.json",{"leaks":leaks})
            if leaks:row.update(failure="example_id_leak",leaks=leaks)
            else:
                hydrated,parsed,fill,removed,undeclared=hydrate(raw,orig)
                save(folder/"hydrated-candidates.json",parsed)
                save(folder/"offset-fill-log.json",dict(spans=fill,claims_removed=removed,undeclared_rejections=undeclared))
                pv.log_dir=folder; pv.context=dict(session_id=4,batch=b)
                provider=Replay(dict(request=base,response=hydrated,batch=b),True,audit)
                report=mem.run_dream(bank=bank.id,provider=provider,observation_ids=tuple(ids))
                row.update(committed=report.metrics.committed,failed_stage=report.failure_stage,error=report.error_message,
                    offset_rejects=len(removed),reference_rejects=len(undeclared),
                    issues=dict(collections.Counter(i.code.value for p in report.proposal_results for i in p.validation.issues)),
                    skips=audit.get("skips",[]))
                if report.status.value=="failed":row["failure"]="native_dream_failed"
                audit.update(metrics=asdict(report.metrics),proposals=[asdict(p) for p in report.proposal_results])
        save(folder/"audit.json",audit)
        save(folder/"graph-after-batch.json",graph_dump(mem))
        row["graph_apply_s"]=time.monotonic()-started
        row["wall_s"]=row["pre_request_s"]+row["request_s"]+row["graph_apply_s"]
        mem.connection.execute("create table if not exists stage3_checkpoints(batch integer primary key, body text not null)")
        mem.connection.execute("insert into stage3_checkpoints values(?,?)",(b,json.dumps(row)))
        mem.connection.commit()
    with closing(sqlite3.connect(tmp)) as conn:
        assert conn.execute("pragma quick_check").fetchone()==("ok",)
        assert conn.execute("pragma journal_mode=delete").fetchone()[0]=="delete"
    tmp.replace(db)

def run_batch(g,b,lo,hi,db,prepared):
    folder=traces/f"dream-stage3-frozen-string__p40f2307d__s04__{g}-{groups[g]:02d}msg-b{b+1:02d}__m{lo:02d}-m{hi:02d}"
    folder.mkdir(exist_ok=True)
    if db.exists():
        with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro",uri=True)) as conn:
            item=conn.execute("select body from stage3_checkpoints where batch=?",(b,)).fetchone()
        if item:
            save(folder/"batch-result.json",json.loads(item[0]))
            return
    started=time.monotonic()
    base,orig,body=prepared
    print("START",folder.name,flush=True)
    pre=time.monotonic()-started
    raw,timing=request(folder,body)
    row=dict(group=g,batch=b,messages=list(range(lo,hi+1)),response_status=raw.get("status"),
        usage=raw.get("usage"),incomplete_details=raw.get("incomplete_details"),request_s=timing["wall_s"],pre_request_s=pre)
    apply(g,b,base,orig,raw,folder,db,row)
    save(folder/"batch-result.json",row)
    print("DONE",folder.name,row["candidate_claims"],row["committed"],row.get("failure"),round(row["wall_s"],2),flush=True)
import fcntl
with (root/"run.lock").open("a") as lock:
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    plans={}
    for g,size in groups.items():
        plans[g]=[(b,lo,min(lo+size-1,48),prepare(g,b,lo,min(lo+size-1,48))) for b,lo in enumerate(range(1,49,size))]
    for g,size in groups.items():
        dest=results/g; dest.mkdir(exist_ok=True)
        db=dest/"memory.db"
        for b,lo,hi,p in plans[g]:
            run_batch(g,b,lo,hi,db,p)
        with MemoryGraph.open(db) as m:
            save(dest/"graph-final.json",graph_dump(m))
            assert m.connection.execute("select count(*) from observations").fetchone()[0]==48
            assert m.connection.execute("select count(*) from stage3_checkpoints").fetchone()[0]==48//size
    print("FROZEN STAGE 3 COMPLETE",flush=True)
