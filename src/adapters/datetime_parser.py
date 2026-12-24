import copy
import re
from datetime import datetime, timezone

def parse(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be text")
    value = value.strip()
    if re.fullmatch(r"\d{4}", value):
        value += "-01-01"
    elif re.fullmatch(r"\d{4}-\d{2}", value):
        value += "-01"
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)

def normalize_candidates(batch):
    batch = copy.deepcopy(batch)
    accepted, audit = [], []
    for claim in batch["claims"]:
        fields = [(claim, field) for field in ("valid_from", "valid_to") if claim.get(field) is not None]
        if claim["object"]["kind"] == "datetime":
            fields.append((claim["object"], "value"))
        try:
            for holder, key in fields:
                original = holder[key]
                raw=str(original).strip()
                precision={4:"year",7:"month",10:"day"}.get(len(raw),"timestamp")
                fixed = parse(original).isoformat()
                holder[key] = fixed
                audit.append(dict(claim=claim["local_id"],field=key,original=original,precision=precision,normalized=fixed))
            start, end = (claim.get(key) for key in ("valid_from", "valid_to"))
            if start and end and parse(start) >= parse(end):
                raise ValueError("invalid half-open interval")
        except (ValueError, TypeError) as error:
            audit.append(dict(claim=claim["local_id"], status="quarantined", original=claim, reason=str(error)))
        else:
            accepted.append(claim)
    batch["claims"] = accepted
    return batch, audit
