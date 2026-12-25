import copy
import re
from datetime import datetime, timezone

_YEAR = re.compile(r"^\d{4}$")
_MONTH = re.compile(r"^\d{4}-\d{2}$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def precision_of(value):
    """Explicit precision of a model-emitted date/timestamp string."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if _YEAR.match(raw):
        return "year"
    if _MONTH.match(raw):
        return "month"
    if _DAY.match(raw):
        return "day"
    return "timestamp"


def parse(value):
    """Parse YYYY / YYYY-MM / YYYY-MM-DD / ISO datetime.

    Partial dates and timezone-less timestamps are interpreted as the first
    UTC instant of the stated calendar period (or the stated wall clock in
    UTC). The precision is recorded separately by ``normalize_candidates``;
    the normalization never pretends to be more precise than the source.
    """
    if not isinstance(value, str):
        raise ValueError("timestamp must be text")
    value = value.strip()
    if _YEAR.match(value):
        value += "-01-01"
    elif _MONTH.match(value):
        value += "-01"
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def normalize_candidates(batch):
    """Normalize claim timestamps; quarantine only the offending candidate.

    A field that cannot be parsed never becomes ``None`` (which would silently
    turn a bounded claim into an unbounded one); the whole candidate is
    quarantined with an audit record instead. One bad field never aborts the
    batch.
    """
    batch = copy.deepcopy(batch)
    accepted, audit = [], []
    for claim in batch.get("claims", []):
        lid = claim.get("local_id")
        fields = [(claim, field) for field in ("valid_from", "valid_to")
                  if claim.get(field) is not None]
        obj = claim.get("object")
        if isinstance(obj, dict) and obj.get("kind") == "datetime":
            fields.append((obj, "value"))
        try:
            for holder, key in fields:
                original = holder[key]
                if not isinstance(original, str):
                    raise ValueError(f"{key} must be text")
                raw = original.strip()
                precision = precision_of(raw)
                fixed = parse(raw).isoformat()
                holder[key] = fixed
                audit.append(dict(kind="time", claim=lid, field=key,
                                  original=original, precision=precision,
                                  normalized=fixed, status="normalized"))
            start, end = claim.get("valid_from"), claim.get("valid_to")
            if start and end and parse(start) >= parse(end):
                raise ValueError("invalid half-open interval")
        except (ValueError, TypeError) as error:
            original = fields[0][0][fields[0][1]] if fields else None
            audit.append(dict(kind="time", claim=lid, status="warning",
                              warning="invalid_timestamp", reason=str(error),
                              original=original))
            audit.append(dict(kind="time", claim=lid, status="quarantined",
                              original=claim, reason=str(error)))
        else:
            accepted.append(claim)
    batch["claims"] = accepted
    return batch, audit
