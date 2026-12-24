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
TEMPLATE = json.loads((ROOT / "config/frozen-request-template.json").read_text())
MODEL = PROFILE["served_model"]
API = PROFILE["upstream"]
PORT = PROFILE["gateway_port"]
SIZE = 12
DIGEST = "8ef9ec8589eccb86f63ab3a819a9180217405351a8d5846866721ea74babe092"
RECIPE_PATH = ROOT / "staging/frozen-recipe.py"
code = RECIPE_PATH.read_text().split("def schema_patch(node):", 1)[1].split("root=Path.cwd()", 1)[0]
scope = dict(copy=copy, json=json, re=__import__("re"), uuid5=uuid5,
             NAMESPACE_URL=NAMESPACE_URL, _structured_output=_structured_output)
exec(compile("def schema_patch(node):" + code, str(RECIPE_PATH), "exec"), scope)
schema_patch, enc, make_example, example, match_leaks, hydrate = (
    scope[name] for name in ("schema_patch", "enc", "make_example", "example", "match_leaks", "hydrate")
)
assert json.loads(TEMPLATE["input"][1]["content"]) == example
schema = _extraction_schema()
schema_patch(schema)
assert schema == TEMPLATE["text"]["format"]["schema"]

def utc():
    return datetime.now(timezone.utc).isoformat()

def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)

def load(path):
    return json.loads(path.read_text())

def attempt(path):
    path.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    seq = sum(1 for item in path.iterdir() if item.is_dir()) + 1
    while True:
        p = path / f"attempt-{seq:03d}__{stamp}"
        try:
            p.mkdir()
            return p
        except FileExistsError:
            seq += 1

class BatchProblem(Exception):
    def __init__(self, reason, splittable=True):
        super().__init__(reason)
        self.splittable = splittable

class Wire:
    def __init__(self, folder):
        self.folder = folder
        self.records = []

    def request(self, *, payload, headers):
        payload = copy.deepcopy(payload)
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
            with urllib.request.urlopen(req, timeout=1200) as res:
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
            (folder / "raw-http-error.txt").write_bytes(e.read())
            raise BatchProblem(f"{stage}: HTTP {e.code}", e.code in (400, 413, 422)) from e
        except (OSError, ValueError) as e:
            rec.update(error=repr(e))
            raise BatchProblem(f"{stage}: {e!r}", False) from e
        except BatchProblem as e:
            rec["error"] = str(e)
            raise
        finally:
            rec.update(ended=utc(), wall_s=round(time.monotonic()-t, 3))
            save(folder / "request-result.json", rec)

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
        body["input"] = [dict(role=role, content=enc(value)) for role, value in zip(
            ("user", "assistant", "user"), (make_example(short), example, short))]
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
            replay = Replay(dict(request={"input": enc(orig)}, response=hydrated), True, self.audit)
            return replay.extract(bundle)
        except BatchProblem as e:
            self.extract_problem = e
            raise
        except (ValueError, TypeError, KeyError) as e:
            self.extract_problem = BatchProblem(f"invalid_candidates: {e!r}")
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
            info.update(status=report.status.value, failure_stage=report.failure_stage,
                        native_error=report.error_message, metrics=dataclasses.asdict(report.metrics),
                        generated_claims=provider.audit.get("candidate_claims"),
                        empty_extraction=provider.audit.get("candidate_claims") == 0)
            if provider.extract_problem:
                raise provider.extract_problem
            if report.status.value != "completed":
                raise BatchProblem(f"native Dream {report.status.value}: {report.failure_stage} {report.error_message}")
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

def build(db, bank, pid, sess, offset, items, out):
    sid = sess["Session_ID"]
    key = f"s{sid}__m{offset+1:04d}-m{offset+len(items):04d}"
    trace = out / "traces" / f"formal12__p{pid}__{key}"
    marker = trace / "batch-result.json"
    existing = checkpoint(db, key)
    if existing:
        if not marker.exists():
            save(marker, existing)
        return [existing]
    split = trace / "split.json"
    if not split.exists():
        for retry in range(2):
            folder = attempt(trace/"attempts")
            try:
                done = apply_batch(db, bank, pid, sess, offset, items, key, folder)
            except BatchProblem as e:
                if retry == 0:
                    time.sleep(2)
                    continue
                if len(items) == 1 or not e.splittable:
                    raise
                save(split, dict(reason=str(e), size=len(items), midpoint=len(items)//2, at=utc()))
            else:
                save(marker, done)
                print("BATCH", key, pid, done["generated_claims"], done["metrics"]["committed"], done["wall_s"], flush=True)
                return [done]
    middle = load(split)["midpoint"]
    return (build(db, bank, pid, sess, offset, items[:middle], out)
            + build(db, bank, pid, sess, offset+middle, items[middle:], out))

def load_data():
    raw = gzip.open(ROOT/"inputs/Step4_4.jsonl.gz","rb").read()
    assert hashlib.sha256(raw).hexdigest() == DIGEST
    people = [json.loads(line) for line in raw.splitlines() if line.strip()]
    assert len(people) == 30 and len({p["ID"] for p in people}) == 30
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
    from question import evaluate
    pid = person["ID"]
    unit = ROOT/"units"/f"persona-{pid}"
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
                rows = list(pv.messages(sess))
                for i in range(0, len(rows), SIZE):
                    for b in build(db, bank, pid, sess, i, rows[i:i+SIZE], unit):
                        last["batches"] += 1
                        last["messages"] += b["count"]
                        last["claims"] += b["metrics"]["committed"]
                        last["empty"] += int(b["empty_extraction"])
                    save(progress, dict(last, status="dream", session=sid, at=utc()))
                for q in sess["Session_Questions"]:
                    key = f"formal12__p{pid}__s{sid}__{q['question_id']}"
                    mark = evaluate(db, bank, sess, q, unit/"questions"/key, key)
                    last["questions"] += 1
                    save(progress, dict(last, status="scoring", session=sid, at=utc(),
                                        question=q["question_id"], judge=mark["Evaluation_Result"]["Judge_Method"]))
                save(unit/"sessions"/f"session-{sid}.json", dict(last, session=sid, date=sess["Date"], at=utc()))
            save(progress, dict(last, status="completed", at=utc()))
            return dict(last, status="completed")
        except Exception as e:
            save(progress, dict(last, status="blocked", at=utc(), error=repr(e), traceback=traceback.format_exc()))
            print("PERSONA BLOCKED", pid, repr(e), flush=True)
            return dict(last, status="blocked", error=repr(e))

def main():
    from question import official
    if official.project_llm_request is None:
        raise RuntimeError("Official LLM judge import unavailable")
    people, index, meta = load_data()
    if not set(row["conflict_type"] for row in index) <= official.METRIC_SCHEMAS.keys():
        raise RuntimeError("Official scorer does not cover dataset question types")
    save(ROOT/"config/dataset.json", meta)
    save(ROOT/"config/question-index.json", index)
    print("PREFLIGHT", meta, flush=True)
    if "--preflight" in sys.argv:
        return
    with (ROOT/"logs/runner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        os.environ["OPENAI_API_KEY"] = "local-only"
        challenge_policy.install()
        with concurrent.futures.ProcessPoolExecutor(max_workers=PROFILE["persona_concurrency"]) as pool:
            futures = [pool.submit(run_person, person) for person in people]
            results = []
            for job in concurrent.futures.as_completed(futures):
                results.append(job.result())
                save(ROOT/"results/progress.json", dict(meta, finished_workers=len(results),
                                                       personas=results, at=utc()))
        ok = all(r["status"] == "completed" for r in results) and sum(r["questions"] for r in results) == 3750
        save(ROOT/"results/run-result.json", dict(meta, status="completed" if ok else "blocked",
                                                 personas=results, at=utc()))
        if not ok:
            sys.exit(2)

if __name__ == "__main__":
    main()
