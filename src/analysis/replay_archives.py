#!/usr/bin/env python3
"""Zero-GPU offline replay of archived Dream extraction attempts.

Re-parses the stored `raw-response.json` of every archived attempt through the
new adapter chain (hydrate -> normalize -> _parse_extraction) and runs the
native Dream validation/commit path in a disposable SQLite bank, so the
old rejection reasons can be compared with the relaxed adapter.

Two groups are replayed (matching the previous CPU audit):
  * time  : failed attempts whose error is a timestamp/isoformat/validation issue
  * zero  : checkpointed batches that produced claims but committed none

Outputs go to a NEW run directory; the old run is never modified.
"""
import argparse
import collections
import json
import os
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "src/adapters", ROOT / "src/pipeline", ROOT / "src/retrieval",
          ROOT / "vendor/memorygraph/src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from offline_replay import Replay, challenge_policy, pv  # noqa: E402
from memorygraph import MemoryGraph  # noqa: E402
from memorygraph.dream import ChallengeResult, ProviderCallTrace, ProviderOperation  # noqa: E402


class ArchivedReplay(Replay):
    """Replay with empty-objection challenge (all archived challenges returned [])."""

    def challenge(self, request):
        return ChallengeResult(
            objections=(),
            trace=ProviderCallTrace(
                operation=ProviderOperation.CHALLENGE,
                provider_name="openai-compatible",
                model_name="Qwen/Qwen3-VL-8B-Instruct",
                provider_version="responses-v1",
                prompt_version="memorygraph-dream-v1",
                latency_ms=0, usage=None, metadata={"replayed": "empty-objections"},
            ),
        )


def _read(p):
    return json.loads(Path(p).read_text())


def replay_attempt(attempt_dir, out_dir):
    """Replay one attempt dir; returns a result row."""
    raw_response = _read(attempt_dir / "01-memorygraph_extract/raw-response.json")
    observations = _read(attempt_dir / "observations.json")
    record = {"response": raw_response,
              "request": {"input": json.dumps({"operation": "extract",
                          "payload": {"observations": []}})}}
    audit = {}
    with tempfile.TemporaryDirectory(dir=out_dir) as td:
        db = Path(td) / "memory.db"
        with MemoryGraph.open(db) as mg:
            bank = mg.create_bank("project:replay")
            ids = []
            for o in observations:
                role = o["original"]["role"]
                ob = mg.observe(o["original"]["content"], bank=bank.id,
                                source_key=o["source_key"],
                                actor_type="user" if role == "user" else "agent",
                                trust_class="owner_explicit" if role == "user" else "model_generated",
                                observed_at=o["observed_at"],
                                metadata={"dataset_role": role})
                ids.append(ob.id)
            pv.log_dir = Path(td)
            pv.context = dict(session_id=observations[0]["source_key"].split(":")[0])
            provider = ArchivedReplay(record, True, audit)
            report = mg.run_dream(bank=bank.id, provider=provider, observation_ids=tuple(ids))
            rows = mg.connection.execute(
                "select predicate, object_value_json, polarity, lifecycle from claims "
                "where lifecycle in ('active','contested')").fetchall()
            committed = [{"predicate": r[0], "value": r[1], "polarity": r[2], "lifecycle": r[3]}
                         for r in rows]
            return dict(status=report.status.value, error=report.error_message,
                        metrics=asdict(report.metrics), committed_claims=committed,
                        audit=audit)


def collect_old_run(old_root):
    """Find replay candidates and their old rejection reasons."""
    old_root = Path(old_root)
    cases = {}
    # time-blocked failed attempts
    for f in old_root.glob("units/*/traces/*/attempts/*/batch-attempt-result.json"):
        b = _read(f)
        if b.get("status") == "checkpointed":
            continue
        err = str(b.get("error") or b.get("native_error") or "")
        if any(v in err.lower() for v in ("timezone", "isoformat", "half-open",
                                          "timestamp", "predicate names", "boolean-valued",
                                          "example_id_leak")):
            cases[f.parent] = (b, "failed_validation")
    # non-empty zero-commit checkpointed batches
    for f in old_root.glob("units/*/traces/*/batch-result.json"):
        d = _read(f)
        if d.get("status") != "checkpointed" or not d.get("generated_claims"):
            continue
        if d.get("metrics", {}).get("committed"):
            continue
        trace = old_root / d["trace"]
        # batch-result.json stores the attempt folder (or its parent trace dir).
        if (trace / "attempts").exists():
            atts = sorted((trace / "attempts").glob("*"))
            ok = [a for a in atts if (a / "batch-attempt-result.json").exists()
                  and _read(a / "batch-attempt-result.json").get("status") == "checkpointed"]
            if ok:
                cases[ok[-1]] = (d, "nonempty_zero_commit")
        elif (trace / "batch-attempt-result.json").exists() and (trace / "01-memorygraph_extract/raw-response.json").exists():
            cases[trace] = (d, "nonempty_zero_commit")
    return cases


def old_rejection_reason(attempt_dir):
    """Summarise why the old run rejected this attempt."""
    reasons = collections.Counter()
    ca = attempt_dir / "candidate-audit.json"
    if ca.exists():
        a = _read(ca)
        if a.get("offset_rejects"):
            reasons["offset_rejects"] += a["offset_rejects"]
        if a.get("reference_rejects"):
            reasons["reference_rejects"] += a["reference_rejects"]
        for item in a.get("individual_parse", []):
            if item[1] != "ok":
                reasons["individual_parse_failure"] += 1
        for row in a.get("skips", []):
            reasons["skip_" + str(row[1])] += 1
    br = attempt_dir / "batch-attempt-result.json"
    if br.exists():
        b = _read(br)
        err = str(b.get("error") or b.get("native_error") or "")
        if err:
            reasons["error:" + err[:60]] += 1
    return reasons


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old-run", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    challenge_policy.install()
    cases = collect_old_run(args.old_run)
    items = sorted(cases.items(), key=lambda kv: (kv[1][1], str(kv[0])))
    if args.limit:
        items = items[:args.limit]
    summary = collections.Counter()
    warnings = collections.Counter()
    results = []
    with (out / "replay.jsonl").open("w") as stream:
        for attempt_dir, (meta, group) in items:
            old_reasons = old_rejection_reason(attempt_dir)
            try:
                res = replay_attempt(attempt_dir, out)
                status = res["status"]
                n_claims = len(res["committed_claims"])
                stats = next((a for a in res["audit"].get("offset_fill", [])
                              if isinstance(a, dict) and a.get("kind") == "stats"), {})
                for k, v in stats.items():
                    if isinstance(v, int) and v:
                        warnings[k] += v
            except Exception as e:  # noqa: BLE001
                res = {"status": "replay_error", "error": repr(e), "committed_claims": [],
                       "audit": {}, "metrics": {}}
                status = "replay_error"
                n_claims = 0
            summary["attempts"] += 1
            summary["group:" + group] += 1
            summary["status:" + status] += 1
            if status == "completed" and n_claims:
                summary["rescued_batches"] += 1
                summary["rescued_claims"] += n_claims
                if group == "failed_validation":
                    summary["rescued_failed_batches"] += 1
                    summary["rescued_failed_claims"] += n_claims
                else:
                    summary["rescued_zero_batches"] += 1
                    summary["rescued_zero_claims"] += n_claims
            row = dict(attempt=str(attempt_dir), group=group,
                       old_reasons=dict(old_reasons), new_status=status,
                       new_error=res.get("error"), committed=len(res.get("committed_claims", [])),
                       committed_claims=res.get("committed_claims", []),
                       metrics=res.get("metrics", {}),
                       warnings=stats)
            results.append(row)
            stream.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            stream.flush()
    report = dict(summary=dict(summary), warnings=dict(warnings),
                  attempts=len(results))
    (out / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
