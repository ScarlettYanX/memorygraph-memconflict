import collections
import concurrent.futures
import contextlib
import copy
import dataclasses
import fcntl
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid5, NAMESPACE_URL

from offline_replay import Replay, MemoryGraph, challenge_policy, pv, _structured_output
from memorygraph.providers.openai_compatible import (
    OpenAICompatibleConfig, OpenAICompatibleDreamProvider, _extraction_schema,
    _source_bundle_payload,
)

ROOT = Path.cwd()
PROFILE = json.loads((ROOT / "config/profile.json").read_text())

PROMPT = json.loads((ROOT / "config.snapshot.yaml").read_text())["prompt"]
TEMPLATE = dict(model=PROFILE["served_model"], store=False, instructions=PROMPT.get("instructions","") if isinstance(PROMPT,dict) else "",
                text=PROMPT.get("text") if isinstance(PROMPT,dict) else None, temperature=PROFILE["temperature"], top_p=PROFILE["top_p"],
                max_output_tokens=PROFILE["output_limit"],
                chat_template_kwargs={"enable_thinking":PROFILE["enable_thinking"]})

MODEL = PROFILE["served_model"]
API = PROFILE["upstream"]
PORT = PROFILE["gateway_port"]
SIZE = PROFILE["dream_batch_size"]
DIGEST = "8ef9ec8589eccb86f63ab3a819a9180217405351a8d5846866721ea74babe092"
from prompt_bundle import enc, input_messages
from id_guard import match_leaks
from span_relocator import hydrate
from datetime_parser import normalize_candidates


def utc():
    return datetime.now(timezone.utc).isoformat()

def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)

def load(path):
    return json.loads(path.read_text())

def attempt(path, prefix=None):
    path.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    seq = sum(1 for item in path.iterdir() if item.is_dir()) + 1
    while True:
        p = path / (f"{prefix}__r{seq:03d}__{stamp}" if prefix else f"attempt-{seq:03d}__{stamp}")
        try:
            p.mkdir()
            return p
        except FileExistsError:
            seq += 1

from failure_policy import route

class BatchProblem(Exception):
    def __init__(self, reason, splittable=True):
        super().__init__(reason)
        self.splittable = splittable

def split_allowed(reason):
    return any(word in reason.lower() for word in (
        "max_output_tokens", "context length", "context_length", "maximum context",
    ))


class Wire:
    def __init__(self, folder):
        self.folder = folder
        self.records = []

    def request(self, *, payload, headers):
        payload = copy.deepcopy(payload)
        payload.update(temperature=PROFILE["temperature"], top_p=PROFILE["top_p"])
        payload.update({k: TEMPLATE[k] for k in ("max_output_tokens", "chat_template_kwargs")})
        stage = payload["text"]["format"]["name"]
        folder = self.folder / f"{len(self.records)+1:02d}-{stage}"
        folder.mkdir()
        save(folder / "request.json", payload)
        (folder / "request-input.txt").write_text(
            json.dumps(payload["input"], ensure_ascii=False, indent=2), encoding="utf-8")
        rec = dict(stage=stage, path=str(folder.relative_to(ROOT)), started=utc())
        self.records.append(rec)
        t = time.monotonic()
        try:
            req = urllib.request.Request(API + "/v1/responses",
                                         data=json.dumps(payload).encode(), headers=headers)
            with urllib.request.urlopen(req, timeout=PROFILE["wire_timeout"]) as res:
                data = res.read()
                rec["http_status"] = res.status
            (folder / "raw-response.json").write_bytes(data)
            obj = json.loads(data)
            rec.update(usage=obj.get("usage"), status=obj.get("status"),
                       incomplete_details=obj.get("incomplete_details"), response_id=obj.get("id"))
            if obj.get("status") != "completed":
                raise BatchProblem(f"{stage}: {obj.get('status')} {obj.get('incomplete_details')}")
            return obj
        except urllib.error.HTTPError as e:
            rec.update(http_status=e.code, error=repr(e))
            detail = e.read()
            (folder / "raw-http-error.txt").write_bytes(detail)
            raise BatchProblem(f"{stage}: HTTP {e.code} {detail[:512].decode(errors='replace')}", e.code == 413 or split_allowed(detail.decode(errors="replace"))) from e
        except OSError as e:
            rec.update(error=repr(e))
            raise BatchProblem(f"{stage}: transport_error {e!r}", False) from e
        except ValueError as e:
            rec.update(error=repr(e))
            raise BatchProblem(f"{stage}: {e!r}", False) from e
        except BatchProblem as e:
            rec["error"] = str(e)
            raise
        finally:
            rec.update(ended=utc(), wall_s=round(time.monotonic()-t, 3))
            save(folder / "request-result.json", rec)

class NativeProvider(OpenAICompatibleDreamProvider):
    pass


class FormalProvider(OpenAICompatibleDreamProvider):
    def __init__(self, folder):
        self.wire = Wire(folder)
        super().__init__(OpenAICompatibleConfig(model=MODEL, endpoint=API+"/v1/responses"), self.wire)
        self.folder = folder
        self.audit = {}
        self.extract_problem = None

    def extract(self, bundle):
        orig = {"operation": "extract", "payload": _source_bundle_payload(bundle)}
        short = copy.deepcopy(orig)
        for ob in short["payload"]["observations"]:
            msg = f"M{int(ob['source_key'].rsplit(':',1)[1])+1:02d}"
            ob["observation_id"] = msg
            for j, ch in enumerate(ob["chunks"], 1):
                ch["chunk_id"] = f"{msg}_chunk_{j}"
        body = copy.deepcopy(TEMPLATE)
        body["input"] = input_messages(short, PROMPT["example"])
        try:
            raw = self.wire.request(payload=body, headers={"Content-Type": "application/json"})
            candidates = _structured_output(raw)
            save(self.folder/"raw-candidates.json", candidates)
            self.audit.update(candidate_claims=len(candidates["claims"]),
                              candidate_entities=len(candidates["entities"]),
                              warnings=candidates.get("warnings"), provider_notes=candidates.get("provider_notes"))
            leaks = match_leaks(candidates)
            save(self.folder/"id-leak-check.json", {"leaks": leaks})
            if leaks:
                raise BatchProblem(f"example_id_leak: {leaks}")
            hydrated, parsed, spans, removed, undeclared = hydrate(raw, orig)
            save(self.folder/"hydrated-candidates.json", parsed)
            save(self.folder/"offset-fill-log.json", dict(spans=spans, claims_removed=removed,
                                                         undeclared_rejections=undeclared))
            self.audit.update(offset_rejects=len(removed), reference_rejects=len(undeclared))
            if PROFILE["normalize_time"]:
                parsed, date_audit = normalize_candidates(parsed)
                hydrated["output_text"] = json.dumps(parsed, ensure_ascii=False)
                save(self.folder/"time-normalization.json", date_audit)
            replay = Replay(dict(request={"input": enc(orig)}, response=hydrated), True, self.audit)
            return replay.extract(bundle)
        except BatchProblem as e:
            self.extract_problem = e
            raise
        except (ValueError, TypeError, KeyError) as e:
            self.extract_problem = BatchProblem(f"invalid_candidates: {e!r}", splittable=False)
            raise self.extract_problem from e

def checkpoint(db, key):
    if not db.exists():
        return None
    with contextlib.closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as c:
        row = c.execute("SELECT record FROM formal_batches WHERE batch_key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

def apply_batch(db, bank, pid, session, offset, items, key, folder):
    t = time.monotonic()
    tmp = db.with_name("pending.db")
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(str(tmp) + suffix).unlink(missing_ok=True)
    if db.exists():
        with contextlib.closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as src, \
             contextlib.closing(sqlite3.connect(tmp)) as dst:
            src.backup(dst)
    sid = session["Session_ID"]
    provider = FormalProvider(folder)
    if PROFILE["profile"] == "baseline":
        provider = NativeProvider(
            OpenAICompatibleConfig(model=MODEL, endpoint=API+"/v1/responses"), provider.wire)
        provider.audit = {}
        provider.extract_problem = None
    pv.log_dir = folder
    pv.context = dict(persona_id=pid, session_id=sid, batch=key)
    info = dict(persona=pid, session=sid, key=key, count=len(items),
                message_first=offset+1, message_last=offset+len(items), started=utc(),
                trace=str(folder.relative_to(ROOT)))
    try:
        with MemoryGraph.open(tmp) as mg:
            b = mg.create_bank(bank)
            ids = []
            inputs = []
            for ix, (turn, msg) in enumerate(items, offset):
                role = msg["role"]
                source_key = f"{sid}:{turn}:{ix}"
                at = pv.stamp(session["Date"], msg, ix)
                ob = mg.observe(msg["content"], bank=b.id, source_key=source_key,
                                actor_type="user" if role == "user" else "agent",
                                trust_class="owner_explicit" if role == "user" else "model_generated",
                                observed_at=at, metadata={"dataset_role":role, "dataset_session_id":sid})
                ids.append(ob.id)
                inputs.append(dict(message_index=ix+1, turn=turn, original=msg,
                                   observation_id=ob.id, source_key=source_key, observed_at=at))
            save(folder/"observations.json", inputs)
            report = mg.run_dream(bank=b.id, provider=provider, observation_ids=tuple(ids))
            save(folder/"native-dream-report.json", dataclasses.asdict(report))
            if PROFILE["profile"] == "baseline":
                provider.audit["candidate_claims"] = report.metrics.extracted_claims
            info.update(status=report.status.value, failure_stage=report.failure_stage,
                        native_error=report.error_message, metrics=dataclasses.asdict(report.metrics),
                        generated_claims=provider.audit.get("candidate_claims"),
                        empty_extraction=provider.audit.get("candidate_claims") == 0)
            if provider.extract_problem:
                raise provider.extract_problem
            if report.status.value != "completed":
                problem = f"native Dream {report.status.value}: {report.failure_stage} {report.error_message}"
                raise BatchProblem(problem, splittable=split_allowed(problem))
            info.update(status="checkpointed", ended=utc(), wall_s=round(time.monotonic()-t, 3))
            mg.connection.execute("CREATE TABLE IF NOT EXISTS formal_batches(batch_key TEXT PRIMARY KEY, record TEXT NOT NULL)")
            mg.connection.execute("INSERT INTO formal_batches VALUES (?, ?)", (key, json.dumps(info, default=str)))
            mg.connection.commit()
        with contextlib.closing(sqlite3.connect(tmp)) as c:
            assert c.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
        tmp.replace(db)
        return info
    except Exception as e:
        info.update(status="failed", error=repr(e), ended=utc(), wall_s=round(time.monotonic()-t, 3))
        raise
    finally:
        save(folder/"candidate-audit.json", provider.audit)
        save(folder/"batch-attempt-result.json", dict(info, requests=provider.wire.records))

def build(db, bank, pid, sess, offset, items, out, depth=0):
    sid = sess["Session_ID"]
    key = f"s{sid}__m{offset+1:04d}-m{offset+len(items):04d}"
    trace = ROOT / "traces" / f"{PROFILE['experiment']}__p{pid}__{key}"
    marker = trace / "batch-result.json"
    if marker.exists() and load(marker).get("status")=="skipped_error":
        return [load(marker)]
    existing = checkpoint(db, key)
    if existing:
        if not marker.exists():
            save(marker, existing)
        return [existing]
    split = trace / "split.json"
    if not split.exists():
        # Deterministic validation errors: 0 retries, 0 splits.
        # Truncation/context errors: 0 retries, split in half (max depth 2).
        # Network/5xx/timeout: up to 2 unchanged retries with backoff.
        for retry in range(3):
            folder = attempt(trace/"attempts", f"{PROFILE['experiment']}__p{pid}__s{int(sid):02d}__m{offset+1:02d}-m{offset+len(items):02d}__extract")
            try:
                done = apply_batch(db, bank, pid, sess, offset, items, key, folder)
            except BatchProblem as e:
                action = route(e)
                if action == "retry" and retry < 2:
                    time.sleep(2**retry)
                    continue
                if action == "split" and depth < 2 and len(items) >= 4:
                    save(split, dict(reason=str(e), size=len(items), midpoint=len(items)//2, at=utc()))
                    break
                failure = dict(status="skipped_error",error_type=action,error=str(e),persona=pid,session=sid,key=key,
                               message_first=offset+1,message_last=offset+len(items),count=len(items),trace=str(folder.relative_to(ROOT)))
                save(marker,failure)
                return [failure]
            else:
                save(marker, done)
                print("BATCH", key, pid, done["generated_claims"], done["metrics"]["committed"], done["wall_s"], flush=True)
                return [done]
    middle = load(split)["midpoint"]
    return (build(db, bank, pid, sess, offset, items[:middle], out, depth+1)
            + build(db, bank, pid, sess, offset+middle, items[middle:], out, depth+1))

def load_data():
    raw = gzip.open(ROOT/"inputs/Step4_4.jsonl.gz","rb").read()
    assert hashlib.sha256(raw).hexdigest() == DIGEST
    people = [json.loads(line) for line in raw.splitlines() if line.strip()]
    assert len(people) == 30 and len({p["ID"] for p in people}) == 30
    ids=PROFILE["persona_ids"]
    if len(set(ids))!=12 or len(ids)!=12:raise ValueError("Expected exactly 12 distinct personas")
    lookup={p["ID"]:p for p in people}
    people=[lookup[pid] for pid in ids]
    sessions = [s for p in people for s in p["Full_Session_Chain"]]
    assert sum(len(s["Session_Questions"]) for s in sessions) == 3750
    index = []
    for p in people:
        ss = p["Full_Session_Chain"]
        assert list(ss) == sorted(ss, key=lambda s:(s["Date"], s["Session_ID"]))
        for s in ss:
            ids = [q["question_id"] for q in s["Session_Questions"]]
            assert len(ids) == len(set(ids))
            index.extend(dict(persona=p["ID"], session=s["Session_ID"], date=s["Date"],
                              question=q["question_id"], conflict_type=q["conflict_type"]) for q in s["Session_Questions"])
    metadata = dict(personas=len(people), sessions=len(sessions), questions=len(index),
                    messages=sum(len(list(pv.messages(s))) for s in sessions),
                    planned_batches=sum((len(list(pv.messages(s)))+SIZE-1)//SIZE for s in sessions),
                    uncompressed_sha256=DIGEST)
    return people, index, metadata

def run_person(person):
    from evaluate import evaluate
    pid = person["ID"]
    unit = ROOT/"db"/f"persona-{pid}"
    unit.mkdir(parents=True, exist_ok=True)
    bank = "project:memconflict-"+pid
    db = unit/"memory.db"
    progress = unit/"progress.json"
    last = dict(persona=pid, questions=0, batches=0, messages=0, claims=0, empty=0)
    with (unit/"writer.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            for sess in person["Full_Session_Chain"]:
                sid = sess["Session_ID"]
                probe = PROFILE.get("probe")
                if probe and sid != probe["session"]:
                    continue
                rows = list(pv.messages(sess))
                if probe:
                    rows = rows[probe["first"]-1:probe["last"]]
                for i in range(0, len(rows), SIZE):
                    for b in build(db, bank, pid, sess, i+(probe["first"]-1 if probe else 0), rows[i:i+SIZE], unit):
                        if b["status"]=="skipped_error":
                            last["skipped_error"]=last.get("skipped_error",0)+1
                            continue
                        last["batches"] += 1
                        last["messages"] += b["count"]
                        last["claims"] += b["metrics"]["committed"]
                        last["empty"] += int(b["empty_extraction"])
                    save(progress, dict(last, status="dream", session=sid, at=utc()))
                for q in ([] if probe else sess["Session_Questions"]):
                    key = f"formal12__p{pid}__s{sid}__{q['question_id']}"
                    mark = evaluate(db, bank, sess, q, unit/"questions"/key, key)
                    last["questions"] += 1
                    save(progress, dict(last, status="scoring", session=sid, at=utc(),
                                        question=q["question_id"], judge=mark["Evaluation_Result"]["Judge_Method"]))
                save(unit/"sessions"/f"session-{sid}.json", dict(last, session=sid, date=sess["Date"], at=utc()))
            final_status="completed_with_skips" if last.get("skipped_error") else "completed"
            save(progress, dict(last, status=final_status, at=utc()))
            return dict(last, status=final_status)
        except Exception as e:
            save(progress, dict(last, status="blocked", at=utc(), error=repr(e), traceback=traceback.format_exc()))
            print("PERSONA BLOCKED", pid, repr(e), flush=True)
            return dict(last, status="blocked", error=repr(e))

def main(personas=None):
    from evaluate import official
    if official.project_llm_request is None:
        raise RuntimeError("Official LLM judge import unavailable")
    if PROFILE.get("reuse_baseline_graph"):raise ValueError("Use evaluate_existing for a saved graph")
    people, index, meta = load_data()
    if not set(row["conflict_type"] for row in index) <= official.METRIC_SCHEMAS.keys():
        raise RuntimeError("Official scorer does not cover dataset question types")
    save(ROOT/"config/dataset.json", meta)
    save(ROOT/"config/question-index.json", index)
    print("PREFLIGHT", meta, flush=True)
    if "--preflight" in sys.argv:
        return
    if personas is not None:
        selected = set(personas)
        unknown = selected - {person["ID"] for person in people}
        if unknown:
            raise ValueError(f"Unknown Persona IDs: {sorted(unknown)}")
        people = [person for person in people if person["ID"] in selected]
    expected = sum(len(s["Session_Questions"]) for p in people for s in p["Full_Session_Chain"])
    if PROFILE.get("probe"):
        expected = 0
    with (ROOT/"logs/runner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        os.environ["OPENAI_API_KEY"] = "local-only"
        if PROFILE["profile"] != "baseline":
            challenge_policy.install()
        with concurrent.futures.ProcessPoolExecutor(max_workers=PROFILE["persona_concurrency"]) as pool:
            futures = [pool.submit(run_person, person) for person in people]
            results = []
            for job in concurrent.futures.as_completed(futures):
                results.append(job.result())
                save(ROOT/"progress.json", dict(meta, finished_workers=len(results),
                                                       personas=results, at=utc()))
        ok = all(r["status"] in ("completed","completed_with_skips") for r in results) and sum(r["questions"] for r in results) == expected
        save(ROOT/"reports/run-result.json", dict(meta, status=("completed_with_skips" if any(r.get("skipped_error") for r in results) else "completed") if ok else "blocked",
                                                 personas=results, at=utc()))
        from summarize import write_report
        write_report(ROOT, results, expected)
        if not ok:
            sys.exit(2)

if __name__ == "__main__":
    main()
