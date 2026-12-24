import json
import re
import phase_provider as provider

CHANGE = re.compile(r"\b(no longer|used to|instead of|changed from|switched to|previously|never|not anymore|not|isn't|wasn't|divorced|remarried)\b", re.I)

def decide(components, task, bundle, proposal, native):
    m = components.materials[proposal.id]
    excerpt = " ".join(s.excerpt for s in m.evidence_by_id.values())
    reasons = []
    if native:
        if m.claim_candidate.polarity.value == "negative" or CHANGE.search(excerpt):
            reasons.append("explicit_negation_or_transition")
        session = str(provider.context["session_id"])
        single = proposal.action.predicate_definition.cardinality.value == "one"
        rows = components.memory.connection.execute("""
            SELECT c.polarity,c.object_value_json,v.canonical_name,o.metadata_json,e.stance
            FROM claims c JOIN entities s ON s.id=c.subject_entity_id
            JOIN claim_evidence e ON e.claim_id=c.id JOIN observations o ON o.id=e.observation_id
            LEFT JOIN entities v ON v.id=c.object_entity_id
            WHERE c.bank_id=? AND lower(s.canonical_name)=lower(?) AND c.predicate=?
              AND c.lifecycle IN ('active','contested')""",(task.bank_id,m.subject.name,m.claim_candidate.predicate))
        for polarity,raw,name,meta,stance in rows:
            if str(json.loads(meta or "{}").get("dataset_session_id")) == session: continue
            old=name if name is not None else json.loads(raw) if raw is not None else None
            if stance == "contradicts" or (old==m.object_value and polarity!=m.claim_candidate.polarity.value) or (single and old!=m.object_value):
                reasons.append("cross_session_conflicting_slot")
                break
    provider.log("challenge_decisions",dict(proposal_id=proposal.id,native_eligible=native,
                 trigger=bool(reasons),reasons=reasons or ["no_conflict_signal" if native else "native_ineligible"]))
    return bool(reasons)

def install():
    from memorygraph.application.dream_service import EmbeddedDreamComponents
    original=EmbeddedDreamComponents.should_challenge
    def restricted(self,task,source_bundle,proposal):
        return decide(self,task,source_bundle,proposal,original(self,task,source_bundle,proposal))
    EmbeddedDreamComponents.should_challenge=restricted

