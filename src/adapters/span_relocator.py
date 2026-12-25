"""Dream extraction output adapter: backfill, span relocation, targeted validation.

Runs before ``_parse_extraction``.  It accepts both native outputs and the
compressed arms:
  * A/B outputs omit the four dead/constant fields;
  * C outputs may omit the four optional claim fields (or set them to null);
  * excerpt matching falls back to punctuation/whitespace normalization only
    (quotes, dashes, whitespace), never to fuzzy/editing matching;
  * one bad span or one bad claim never drops the whole batch.
"""
import copy
import json
import re
from uuid import uuid5, NAMESPACE_URL

from memorygraph.providers.openai_compatible import _structured_output
from prompt_bundle import enc
from id_guard import is_protected_handle, undeclared_references

_QUOTE_TRANS = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
_DASH_TRANS = str.maketrans({"\u2014": "-", "\u2013": "-", "\u2212": "-"})
_WS = re.compile(r"\s+")
_PREDICATE = re.compile(r"[a-z][a-z0-9_.:-]*")


def _norm_char(ch):
    return _WS.sub(" ", ch.translate(_QUOTE_TRANS).translate(_DASH_TRANS))


def normalize_excerpt(text):
    """Normalize quotes/dashes/whitespace only; nothing else is changed."""
    return _WS.sub(" ", text.translate(_QUOTE_TRANS).translate(_DASH_TRANS)).strip()


def find_normalized(content, quote):
    """Locate quote in content after punctuation/whitespace normalization.

    Returns (start, end, excerpt) only when the normalized quote matches the
    normalized content at exactly one position; the returned offsets index the
    ORIGINAL content and the returned excerpt is the original slice.
    """
    q = normalize_excerpt(quote)
    if not q:
        return None
    chars = []
    index_map = []
    prev_space = False
    for i, ch in enumerate(content):
        n = _norm_char(ch)
        if n == " ":
            if prev_space:
                continue
            prev_space = True
        else:
            prev_space = False
        chars.append(n)
        index_map.append(i)
    norm = "".join(chars)
    if not norm:
        return None
    first = norm.find(q)
    if first < 0:
        return None
    if norm.find(q, first + 1) >= 0:
        return None
    last = first + len(q) - 1
    if last >= len(index_map):
        return None
    start = index_map[first]
    end = index_map[last] + 1
    return start, end, content[start:end]


def _snake_case_predicate(value):
    if not isinstance(value, str):
        return value
    return re.sub(r"[\s\-]+", "_", value.strip()).casefold()


def _predicate_valid(value):
    return isinstance(value, str) and bool(_PREDICATE.fullmatch(value))


def _coerce_object(obj):
    """Light, lossless value normalization for number/boolean kinds.

    Returns (obj, warning_or_None).  Never changes the literal content.
    """
    if not isinstance(obj, dict):
        return obj, None
    kind = obj.get("kind")
    value = obj.get("value")
    if kind == "number" and isinstance(value, str):
        s = value.strip()
        try:
            number = int(s) if re.fullmatch(r"[+-]?\d+", s) else float(s)
            return dict(obj, value=number), "number_string_coerced"
        except ValueError:
            return dict(obj, kind="string", value=value), "number_string_unparseable_downgraded"
    if kind == "boolean" and isinstance(value, str):
        low = value.strip().lower()
        if low == "true":
            return dict(obj, value=True), "boolean_string_coerced"
        if low == "false":
            return dict(obj, value=False), "boolean_string_coerced"
        return dict(obj, kind="string", value=value), "boolean_string_unparseable_downgraded"
    return obj, None


def backfill_defaults(d):
    """Fill omitted/null fields expected by ``_parse_extraction``.

    Handles both "key missing" and "value is null" for every backfilled field.
    Returns (new_dict, audit_rows).
    """
    d = copy.deepcopy(d)
    audit = []
    if d.get("warnings") is None:
        d["warnings"] = []
        audit.append(dict(kind="backfill", path="warnings", backfilled=[]))
    if d.get("provider_notes") is None:
        d["provider_notes"] = []
        audit.append(dict(kind="backfill", path="provider_notes", backfilled=[]))
    for e in d.get("entities", []):
        if not isinstance(e, dict):
            continue
        if e.get("description") is None:
            e["description"] = None
            audit.append(dict(kind="backfill", path=f"entities[{e.get('local_id')}].description", backfilled=None))
    for c in d.get("claims", []):
        if not isinstance(c, dict):
            continue
        lid = c.get("local_id")
        if c.get("explicitness") is None:
            c["explicitness"] = "explicit"
            audit.append(dict(kind="backfill", path=f"claims[{lid}].explicitness", backfilled="explicit"))
        pol = c.get("polarity")
        if pol is None or pol == "":
            c["polarity"] = "positive"
            audit.append(dict(kind="backfill", path=f"claims[{lid}].polarity", backfilled="positive"))
        if "valid_from" not in c:
            c["valid_from"] = None
            audit.append(dict(kind="backfill", path=f"claims[{lid}].valid_from", backfilled=None))
        if "valid_to" not in c:
            c["valid_to"] = None
            audit.append(dict(kind="backfill", path=f"claims[{lid}].valid_to", backfilled=None))
        if c.get("extraction_confidence") is None:
            c["extraction_confidence"] = 0.95
            audit.append(dict(kind="backfill", path=f"claims[{lid}].extraction_confidence", backfilled=0.95))
    return d, audit


def hydrate(raw, real):
    """Backfill + relocate + validate Dream extraction output.

    Signature/return are compatible with the previous adapter:
    (out, d, audit, removed, undeclared).
    """
    d, backfill_audit = backfill_defaults(_structured_output(raw))
    o_by_msg = {f"M{int(o['source_key'].rsplit(':', 1)[1]) + 1:02d}": o
                for o in real["payload"]["observations"]}
    audit = []
    stats = dict(agent_span_dropped=0, excerpt_normalized_match=0,
                 entity_downgraded_to_string=0, entity_handle_without_evidence=0,
                 multi_span_partial_dropped=0, agent_cited_claims_count=0,
                 predicate_invalid_quarantined=0, predicate_normalized=0,
                 object_coerced=0, object_unparseable_downgraded=0,
                 undeclared_subject_claims=0, claims_without_valid_user_span=0)

    def role_of(msg):
        o = o_by_msg.get(msg)
        if not o:
            return None
        # Bundles built by MemoryGraph always carry actor_type; synthetic
        # fixtures without it are treated as user text.
        return o.get("actor_type") or "user"

    def fill(s, kind, owner, i, speaker=False):
        if not isinstance(s, dict):
            s = {}
        msg = s.get("observation_id")
        q = s.get("excerpt")
        o = o_by_msg.get(msg)
        row = dict(kind=kind, local_id=owner, index=i, message=msg, excerpt=q)
        span = None
        if o is None:
            row.update(status="unknown_message")
        elif not isinstance(q, str) or not q:
            row.update(status="empty_excerpt")
        else:
            content = o["content"]
            start = content.find(q)
            end = start + len(q)
            chunks = [c for c in o["chunks"] if c["start_offset"] <= start and end <= c["end_offset"]
                      and content[start:end] == q] if start >= 0 else []
            status = None
            if start < 0:
                matched = find_normalized(content, q)
                if matched is not None:
                    start, end, excerpt = matched
                    chunks = [c for c in o["chunks"]
                              if c["start_offset"] <= start and end <= c["end_offset"]
                              and content[start:end] == excerpt]
                    if len(chunks) == 1:
                        status = "filled"
                        row["warning"] = "excerpt_normalized_match"
                        row["normalized_excerpt"] = excerpt
                        stats["excerpt_normalized_match"] += 1
                if status is None:
                    row.update(status="not_verbatim")
            elif content.find(q, start + 1) >= 0:
                row.update(status="ambiguous_excerpt")
            elif len(chunks) != 1:
                row.update(status="chunk_not_unique_or_cross_boundary")
            else:
                status = "filled"
            if status == "filled":
                excerpt = content[start:end]
                stable = enc([o["source_key"], kind, owner, i, excerpt, start, end])
                span = dict(candidate_id=str(uuid5(NAMESPACE_URL, stable)),
                            observation_id=o["observation_id"],
                            chunk_id=chunks[0]["chunk_id"],
                            start_offset=start, end_offset=end, excerpt=excerpt)
                row.update(status="filled", span=span)
        audit.append(row)
        if kind == "entity" and row["status"] in ("ambiguous_excerpt", "not_verbatim") and o is not None:
            # Keep the entity handle with a deliberately non-evidentiary sentinel;
            # claims referencing it are validated on their own spans.
            row["entity_handle_only"] = True
            row["warning"] = "entity_handle_without_evidence"
            stats["entity_handle_without_evidence"] += 1
            return dict(candidate_id=str(uuid5(NAMESPACE_URL, enc([o["source_key"], kind, owner, i, q]))),
                        observation_id=o["observation_id"], chunk_id=None,
                        start_offset=0, end_offset=0, excerpt=q)
        return span

    entities = []
    for e in d.get("entities", []):
        if not isinstance(e, dict):
            continue
        es = e.get("evidence_span")
        speaker = (str(e.get("name", "")).lower() in {"speaker", "user", "the user"}
                   and isinstance(es, dict) and role_of(es.get("observation_id")) == "user")
        s = fill(es, "entity", e.get("local_id"), 0, speaker=speaker)
        if s is not None:
            e["evidence_span"] = s
            entities.append(e)

    claims = []
    removed = []
    undeclared = []
    declared = {e.get("local_id") for e in d.get("entities", []) if isinstance(e, dict)}
    names = {e.get("local_id") for e in entities}

    for c in d.get("claims", []):
        if not isinstance(c, dict):
            continue
        lid = c.get("local_id")
        raw_spans = c.get("evidence_spans")
        if not isinstance(raw_spans, list):
            raw_spans = []
        # 1) relocate every span, tracking user/agent role and validity
        filled = []
        for i, sp in enumerate(raw_spans):
            role = role_of(sp.get("observation_id")) if isinstance(sp, dict) else None
            res = fill(sp, "claim", lid, i)
            if res is not None:
                filled.append(dict(span=res, role=role, index=i))
        # 2) keep only valid user spans; drop agent/invalid ones individually
        user_spans = [x for x in filled if x["role"] == "user"]
        kept_idx = {x["index"] for x in user_spans}
        dropped_idx = [i for i in range(len(raw_spans)) if i not in kept_idx]
        if dropped_idx:
            stats["agent_span_dropped"] += len(dropped_idx)
            stats["agent_cited_claims_count"] += 1
            if len(raw_spans) > 1 and user_spans:
                stats["multi_span_partial_dropped"] += 1
            audit.append(dict(kind="claim_span_audit", local_id=lid,
                              warning="agent_span_dropped",
                              kept=sorted(kept_idx), dropped=dropped_idx))
        if not user_spans:
            stats["claims_without_valid_user_span"] += 1
            removed.append(lid)
            continue
        # 3) undeclared object entity -> literal string (unless protected handle)
        obj = c.get("object")
        if isinstance(obj, dict) and obj.get("kind") == "entity":
            label = obj.get("value")
            if (isinstance(label, str) and label not in declared
                    and not is_protected_handle(label)):
                c["object"] = dict(obj, kind="string", value=label)
                stats["entity_downgraded_to_string"] += 1
                audit.append(dict(kind="claim_object_audit", local_id=lid,
                                  warning="entity_downgraded_to_string", value=label))
        # 4) light normalization of predicate and object kind
        pred = c.get("predicate")
        if isinstance(pred, str):
            normalized = _snake_case_predicate(pred)
            if normalized != pred:
                c["predicate"] = normalized
                stats["predicate_normalized"] += 1
                audit.append(dict(kind="claim_normalization", local_id=lid,
                                  field="predicate", original=pred, normalized=normalized,
                                  warning="predicate_normalized"))
            if not _predicate_valid(c["predicate"]):
                stats["predicate_invalid_quarantined"] += 1
                audit.append(dict(kind="claim_rejected", local_id=lid,
                                  warning="predicate_invalid_quarantined",
                                  predicate=c["predicate"]))
                removed.append(lid)
                continue
        if isinstance(c.get("object"), dict):
            new_obj, warning = _coerce_object(c["object"])
            if warning:
                c["object"] = new_obj
                if "unparseable" in warning:
                    stats["object_unparseable_downgraded"] += 1
                else:
                    stats["object_coerced"] += 1
                audit.append(dict(kind="claim_normalization", local_id=lid,
                                  field="object", warning=warning,
                                  value=new_obj.get("value")))
        # 5) subject/object references must resolve; drop only this claim
        missing = undeclared_references(c, names)
        if missing:
            subject_missing = [m for m in missing if m["field"] == "subject_local_id"]
            if subject_missing:
                stats["undeclared_subject_claims"] += 1
            undeclared.append(dict(claim=lid, missing=missing))
            audit.append(dict(kind="claim_rejected", local_id=lid,
                              warning="undeclared_reference", missing=missing))
            continue
        c["evidence_spans"] = [x["span"] for x in user_spans]
        claims.append(c)

    d["entities"], d["claims"] = entities, claims
    out = copy.deepcopy(raw)
    out["output_text"] = json.dumps(d, ensure_ascii=False)
    audit.extend(backfill_audit)
    audit.append(dict(kind="stats", **stats))
    return out, d, audit, removed, undeclared
