import copy,json
from uuid import uuid5, NAMESPACE_URL
from memorygraph.providers.openai_compatible import _structured_output
from prompt_bundle import enc
from id_guard import undeclared_references

def hydrate(raw,real):
    d=copy.deepcopy(_structured_output(raw))
    o_by_msg={f"M{int(o['source_key'].rsplit(':',1)[1])+1:02d}":o
              for o in real["payload"]["observations"]}
    audit=[]
    def fill(s,kind,owner,i,speaker=False):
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
        if kind=="entity" and (row["status"]=="ambiguous_excerpt" or (speaker and row["status"]=="not_verbatim")):
            # Retain the same-batch entity handle with a deliberately non-evidentiary
            # zero-length sentinel. Native Claim evidence remains separately validated.
            row["entity_handle_only"]=True
            row["warning"]="entity_handle_without_evidence"
            return dict(candidate_id=str(uuid5(NAMESPACE_URL,enc([o["source_key"],kind,owner,i,q]))),
                observation_id=o["observation_id"],chunk_id=None,start_offset=0,end_offset=0,excerpt=q)
        return row.get("span")
    entities=[]
    for e in d["entities"]:
        s=fill(e["evidence_span"],"entity",e["local_id"],0, str(e.get("name","")).lower() in {"speaker","user","the user"} and o_by_msg.get(e["evidence_span"].get("observation_id"),{}).get("actor_type")=="user")
        if s is not None:
            e["evidence_span"]=s
            entities.append(e)
    claims=[]
    removed=[]
    undeclared=[]
    names={e["local_id"] for e in entities}
    declared={e["local_id"] for e in d["entities"]}
    for c in d["claims"]:
        ss=[fill(s,"claim",c["local_id"],i) for i,s in enumerate(c["evidence_spans"])]
        obj=c["object"]
        label=obj.get("value")
        if obj["kind"]=="entity" and isinstance(label,str) and label not in declared and not label.lower().startswith(("example_","clm_","claim_","cand_ex","obs_ex","chunk_ex")):
            obj["kind"]="string"
            audit.append(dict(local_id=c["local_id"],warning="undeclared_object_as_string",value=label))
        missing=undeclared_references(c,names)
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
