"""Deterministic alignment with Python Unicode character offsets."""
from dataclasses import replace

def align(text, quote, start, end):
    raw = [start, end]
    result = dict(raw_span=raw, raw_quote=quote, reanchored_span=raw,
                  reanchored_quote=quote, reanchor_status="unmatched")
    if text is None or not quote:
        return result
    first = text.find(quote)
    if first < 0:
        return result
    if text.find(quote, first + 1) >= 0:
        result["reanchor_status"] = "ambiguous"
        return result
    bounds = [first, first + len(quote)]
    result.update(reanchored_span=bounds, reanchored_quote=text[bounds[0]:bounds[1]],
                  reanchor_status="already_valid" if bounds == raw else "exact_reanchored")
    return result

def adapt(batch, observations, emit):
    def anchored(span, owner, local_id, index):
        row = align(observations.get(span.observation_id), span.excerpt,
                    span.start_offset, span.end_offset)
        emit(dict(owner=owner, local_id=local_id, span_index=index,
                  candidate_id=span.candidate_id, observation_id=span.observation_id,
                  chunk_id=span.chunk_id, **row))
        if row["reanchor_status"] != "exact_reanchored":
            return span
        start, end = row["reanchored_span"]
        return replace(span, start_offset=start, end_offset=end, excerpt=row["reanchored_quote"])

    entities = tuple(replace(e, evidence_span=anchored(e.evidence_span, "entity", e.local_id, 0))
                     for e in batch.entities)
    claims = tuple(replace(c, evidence_spans=tuple(anchored(s, "claim", c.local_id, i)
                   for i, s in enumerate(c.evidence_spans))) for c in batch.claims)
    return replace(batch, entities=entities, claims=claims)


from contextvars import ContextVar
skip_logger = ContextVar("skip_logger", default=None)

def trace_skip(index, field, value):
    logger = skip_logger.get()
    if logger is not None:
        logger(index, field, value)
