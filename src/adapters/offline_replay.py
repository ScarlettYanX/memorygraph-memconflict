import copy
import json
from memorygraph import MemoryGraph
from memorygraph.providers.openai_compatible import (
    _structured_output, _parse_extraction, OpenAICompatibleDreamProvider,
    OpenAICompatibleConfig, _source_bundle_payload)
from memorygraph.dream.schemas import ExtractionResult, ProviderOperation
from memorygraph.application.dream_service import _validate_evidence_candidate
import reanchor
import challenge_policy
import phase_provider as pv
from memorygraph import MemoryGraph
from claim_namespace import scope_claim_ids
from span_relocator import hydrate
from datetime_parser import normalize_candidates
from id_guard import match_leaks


def _short_bundle(orig):
    """Rebuild the model-facing short bundle (M01 ids) from a real bundle."""
    short = copy.deepcopy(orig)
    for ob in short["payload"]["observations"]:
        msg = f"M{int(ob['source_key'].rsplit(':', 1)[1]) + 1:02d}"
        ob["observation_id"] = msg
        for j, ch in enumerate(ob["chunks"], 1):
            ch["chunk_id"] = f"{msg}_chunk_{j}"
    return short


def _remap_spans(parsed, bundle, short):
    """Translate Mxx observation/chunk ids back to the live bundle ids."""
    by_source = {o.source_key: o for o in bundle.observations}
    old = short["payload"]["observations"]
    obs_map, chunk_map = {}, {}
    for o in old:
        live = by_source.get(o["source_key"])
        if live is None:
            continue
        obs_map[o["observation_id"]] = live.observation_id
        for x, y in zip(o["chunks"], live.chunks):
            chunk_map[x["chunk_id"]] = y.chunk_id

    def fix(span):
        if not isinstance(span, dict):
            return span
        span["observation_id"] = obs_map.get(span.get("observation_id"), span.get("observation_id"))
        if span.get("chunk_id") is not None:
            span["chunk_id"] = chunk_map.get(span["chunk_id"], span["chunk_id"])
        return span

    for e in parsed.get("entities", []):
        fix(e.get("evidence_span"))
    for c in parsed.get("claims", []):
        for s in c.get("evidence_spans", []):
            fix(s)
    return parsed


class Replay(OpenAICompatibleDreamProvider):
    """Offline replay provider: feed a stored model response through the
    production adapter chain (hydrate -> normalize -> _parse_extraction)."""

    def __init__(self, record, fixed, audit):
        super().__init__(OpenAICompatibleConfig(model="Qwen/Qwen3-VL-8B-Instruct"))
        self.record, self.fixed, self.audit = record, fixed, audit

    def extract(self, bundle):
        r = self.record
        raw = _structured_output(r["response"])
        self.audit["generated"] = len(raw.get("claims", []))
        leaks = match_leaks(raw)
        if leaks:
            raise ValueError(f"example_id_leak: {leaks}")
        orig = {"operation": "extract", "payload": _source_bundle_payload(bundle)}
        short = _short_bundle(orig)
        hydrated, parsed, spans, removed, undeclared = hydrate(
            dict(output_text=json.dumps(raw, ensure_ascii=False)), short)
        parsed = _remap_spans(parsed, bundle, short)
        parsed, time_audit = normalize_candidates(parsed)
        hydrated["output_text"] = json.dumps(parsed, ensure_ascii=False)
        self.audit["offset_fill"] = spans
        self.audit["removed"] = removed
        self.audit["undeclared"] = undeclared
        self.audit["time_normalization"] = time_audit
        batch = _parse_extraction(parsed)
        self.audit["parsed"] = len(batch.claims)
        obs = {o.observation_id: o for o in bundle.observations}
        self.audit["anchors"] = []
        self.audit["skips"] = []
        reanchor.skip_logger.set(lambda *x: self.audit["skips"].append(x))
        batch = reanchor.adapt(batch, {k: v.content for k, v in obs.items()}, self.audit["anchors"].append)
        self.audit["evidence"] = []
        for c in batch.claims:
            checks = []
            for s in c.evidence_spans:
                o = obs.get(s.observation_id)
                check = _validate_evidence_candidate(bundle.bank_id, s, o) if o else None
                checks.append(dict(known=bool(o), valid=bool(check and check.is_valid),
                                   reason=check.detail if check else "unknown observation",
                                   source=o.source_key if o else None, role=o.actor_type if o else None,
                                   excerpt=s.excerpt))
            self.audit["evidence"].append(dict(id=c.local_id, checks=checks))
        if self.fixed:
            modified = scope_claim_ids(batch, bundle)
            self.audit["id_map"] = {a.local_id: b.local_id for a, b in zip(batch.claims, modified.claims)}
            batch = modified
        return ExtractionResult(
            candidates=batch,
            trace=self._trace(r["response"], operation=ProviderOperation.EXTRACT, latency_ms=0))

    def challenge(self, request):
        raise RuntimeError("Offline replay cannot generate a missing challenge response")
