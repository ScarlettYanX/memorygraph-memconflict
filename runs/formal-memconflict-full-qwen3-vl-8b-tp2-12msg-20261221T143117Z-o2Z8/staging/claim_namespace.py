from dataclasses import replace
from hashlib import sha256
import json

def scope_claim_ids(candidates, bundle):
    """Scope provider-local Claim IDs to the stable ordered source revision."""
    if not candidates.claims:
        return candidates
    scope = [
        [o.source_key,o.content,o.observed_at.isoformat(),o.actor_type]
        for o in bundle.observations
    ]
    prefix = sha256(json.dumps(scope,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    seen = set()
    claims = []
    for claim in candidates.claims:
        if claim.local_id in seen:
            raise ValueError(f"Duplicate Claim local_id within extract response: {claim.local_id}")
        seen.add(claim.local_id)
        claims.append(replace(claim,local_id=f"batch-v1:{prefix}:{claim.local_id}"))
    # Entity links and evidence IDs remain local to the single extraction.
    # The extraction schema contains no fields that reference a Claim local_id.
    return replace(candidates,claims=tuple(claims))
