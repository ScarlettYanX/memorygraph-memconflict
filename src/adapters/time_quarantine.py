from dataclasses import replace
from datetime import datetime
from memorygraph.models.core import HalfOpenInterval

def quarantine_time(candidates, emit):
    keep = []
    for c in candidates.claims:
        reason = None
        try:
            HalfOpenInterval(c.valid_from,c.valid_to)
        except (TypeError, ValueError) as e:
            reason = str(e)
        if reason is None and c.object_candidate.kind.value == "datetime":
            value = c.object_candidate.value
            try:
                stamp = datetime.fromisoformat(value)
                if stamp.utcoffset() is None:
                    reason = "datetime object lacks offset"
            except (TypeError, ValueError):
                reason = "datetime object is not ISO datetime"
        if reason:
            emit(dict(local_id=c.local_id,reason=reason))
        else:
            keep.append(c)
    return replace(candidates,claims=tuple(keep))
