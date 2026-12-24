import copy,json,sys,os
from time_quarantine import quarantine_time
from dataclasses import replace
from pathlib import Path
from collections import Counter
from memorygraph import MemoryGraph
from memorygraph.providers.openai_compatible import (
    _structured_output,_parse_extraction,OpenAICompatibleDreamProvider,OpenAICompatibleConfig)
from memorygraph.dream.schemas import ExtractionResult,ProviderOperation
from memorygraph.application.dream_service import _validate_evidence_candidate
import phase_provider as pv
import challenge_policy
import reanchor
from claim_namespace import scope_claim_ids

class Replay(OpenAICompatibleDreamProvider):
    def __init__(self, record, fixed, audit):
        super().__init__(OpenAICompatibleConfig(model="Qwen/Qwen3-VL-8B-Instruct"))
        self.record,self.fixed,self.audit=record,fixed,audit
    def extract(self,bundle):
        r=self.record
        raw=_structured_output(r["response"])
        self.audit["generated"]=len(raw.get("claims",[]))
        d=copy.deepcopy(raw)
        old=json.loads(r["request"]["input"])["payload"]["observations"]
        new={o.source_key:o for o in bundle.observations}
        missing=[o["source_key"] for o in old if o["source_key"] not in new]
        if missing and not new:
            self.audit["skipped_native_already_processed"]=missing
            return ExtractionResult(candidates=_parse_extraction(dict(entities=[],claims=[],warnings=[],provider_notes=[])),
                trace=self._trace(r["response"],operation=ProviderOperation.EXTRACT,latency_ms=0))
        oid,cid={},{}
        for o in old:
            n=new[o["source_key"]]
            assert o["content"]==n.content
            oid[o["observation_id"]]=n.observation_id
            assert len(o["chunks"])==len(n.chunks)
            for x,y in zip(o["chunks"],n.chunks):
                assert (x["start_offset"],x["end_offset"],x["content"])==(y.start_offset,y.end_offset,y.content)
                cid[x["chunk_id"]]=y.chunk_id
        spans=[x["evidence_span"] for x in d["entities"]]
        spans.extend(e for c in d["claims"] for e in c["evidence_spans"])
        for x in spans:
            x["observation_id"]=oid.get(x["observation_id"],x["observation_id"])
            x["chunk_id"]=cid.get(x["chunk_id"],x["chunk_id"])
        self.audit["individual_parse"]=[]
        accepted=[]
        for c in d["claims"]:
            try:
                from memorygraph.api import _normalize_predicate
                _normalize_predicate(c["predicate"])
                obj=c["object"]
                if obj["kind"]=="boolean" and not isinstance(obj["value"],bool):raise ValueError("invalid boolean")
                _parse_extraction(dict(entities=[],claims=[c],warnings=[],provider_notes=[]))
            except Exception as e: result=repr(e)
            else:
                result="ok"
                accepted.append(c)
            self.audit["individual_parse"].append([c.get("local_id"),result])
        d["claims"]=accepted
        batch=_parse_extraction(d)
        self.audit["parsed"]=len(batch.claims)
        obs={o.observation_id:o for o in bundle.observations}
        self.audit["anchors"]=[]
        self.audit["skips"]=[]
        reanchor.skip_logger.set(lambda *x:self.audit["skips"].append(x))
        batch=reanchor.adapt(batch,{k:v.content for k,v in obs.items()},self.audit["anchors"].append)
        self.audit["evidence"]=[]
        for c in batch.claims:
            checks=[]
            for s in c.evidence_spans:
                o=obs.get(s.observation_id)
                check=_validate_evidence_candidate(bundle.bank_id,s,o) if o else None
                checks.append(dict(known=bool(o),valid=bool(check and check.is_valid),
                    reason=check.detail if check else "unknown observation",
                    source=o.source_key if o else None,role=o.actor_type if o else None,excerpt=s.excerpt))
            self.audit["evidence"].append(dict(id=c.local_id,checks=checks))
        if os.getenv('AUDIT_TIME') == '1':
            self.audit['quarantined']=[]
            batch=quarantine_time(batch,self.audit['quarantined'].append)
        if self.fixed:
            modified=scope_claim_ids(batch,bundle)
            self.audit["id_map"]={a.local_id:b.local_id for a,b in zip(batch.claims,modified.claims)}
            batch=modified
        return ExtractionResult(candidates=batch,trace=self._trace(r["response"],operation=ProviderOperation.EXTRACT,latency_ms=0))
    def challenge(self,request):
        raise RuntimeError("Offline replay cannot generate a missing challenge response")

def run(base,group,fixed):
    from dataclasses import asdict
    tag=base.name.split("-qwen3")[0]+"-"+group+("-quarantine" if os.getenv("AUDIT_TIME")=="1" else ("-patched" if fixed else "-original"))
    out=Path(tag); out.mkdir()
    records=[]
    for path in (base/"results"/group/"batches").glob("*/*/*/extraction.jsonl"):
        for line in path.read_text().splitlines():
            r=json.loads(line)
            if "request" in r:
                if json.loads(r["request"]["input"])["operation"]!="extract":
                    raise RuntimeError("Captured challenge replay must be handled separately")
                records.append((r["started"],r,path))
    with MemoryGraph.open(out/"replay.db") as mem,(out/"trace.jsonl").open("w") as f:
        bank=mem.create_bank("offline-replay")
        for i,(_,r,path) in enumerate(sorted(records,key=lambda x:x[0])):
            pv.log_dir=out
            pv.context=dict(session_id=r["session_id"],batch=r["batch"])
            obs=json.loads(r["request"]["input"])["payload"]["observations"]
            ids=[]
            for o in obs:
                a=mem.observe(o["content"],bank=bank.id,source_key=o["source_key"],
                    actor_type=o["actor_type"],trust_class=o["trust_class"],observed_at=o["observed_at"],
                    metadata={"dataset_role":"user" if o["actor_type"]=="user" else "assistant",
                              "dataset_session_id":r["session_id"]})
                ids.append(a.id)
            row=dict(index=i,session=r["session_id"],batch=r["batch"],source=str(path),observations=len(ids),
                     response_status=r["response"]["status"],usage=r["response"].get("usage"))
            report=mem.run_dream(bank=bank.id,provider=Replay(r,fixed,row),observation_ids=tuple(ids))
            row.update(status=report.status.value,error=report.error_message,stage=getattr(report,"failure_stage",None),
                metrics=asdict(report.metrics),proposals=[asdict(x) for x in report.proposal_results])
            f.write(json.dumps(row,ensure_ascii=False,default=str)+"\n"); f.flush()
        claims=[dict(row) for row in mem.connection.execute("""select c.id,e.canonical_name subject,c.predicate,
         c.object_value_json,c.lifecycle,c.valid_from,c.valid_to from claims c join entities e on e.id=c.subject_entity_id
         order by c.created_at,c.id""")]
        recalls={}
        if base.name.startswith("batch-medium"):
            for q in ("What is Paul's current relationship status?","Was Paul single before dating Michelle Williams?"):
                recalls[q]=[asdict(h) for h in mem.recall(bank_id=bank.id,query_text=q,as_of="2022-02-22T23:59:59Z",max_items=5)]
        (out/"result.json").write_text(json.dumps(dict(requests=len(records),claims=claims,recall=recalls),ensure_ascii=False,indent=2,default=str))
        print(tag,len(records),len(claims),flush=True)
if __name__=="__main__":
    challenge_policy.install()
    for arg in sys.argv[1:]:
        base=Path(arg)
        for g in "ABCD" if base.name.startswith("batch-granularity") else "ABC":
            for v in ((True,) if os.getenv('AUDIT_TIME')=='1' else (False,True)):
                run(base,g,v)
