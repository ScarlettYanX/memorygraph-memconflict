import re

# Labels that look like example/citation handles and must never be silently
# downgraded to a literal string (they are rejected instead).
PROTECTED_HANDLE_PREFIXES = (
    "example_", "clm_", "claim_", "cand_ex", "obs_ex", "chunk_ex",
)


def match_leaks(v):
    if isinstance(v, str):
        return sorted(set(re.findall(r"\b(?:EXAMPLE_[A-Za-z0-9_]+|(?:cand_ex|obs_ex|chunk_ex)[A-Za-z0-9_]*)\b", v)))
    if isinstance(v, list):
        return sorted({s for x in v for s in match_leaks(x)})
    if isinstance(v, dict):
        return sorted({s for x in list(v.keys()) + list(v.values()) for s in match_leaks(x)})
    return []


def is_protected_handle(label):
    """True for EXAMPLE_* / clm_* / claim_* / *_ex* citation handles."""
    return isinstance(label, str) and label.lower().startswith(PROTECTED_HANDLE_PREFIXES)


def undeclared_references(c, names):
    missing = []
    if c["subject_local_id"] not in names:
        missing.append(dict(field="subject_local_id", id=c["subject_local_id"]))
    obj = c["object"]
    if obj["kind"] == "entity" and (not isinstance(obj["value"], str) or obj["value"] not in names):
        missing.append(dict(field="object.value", id=obj["value"]))
    return missing
