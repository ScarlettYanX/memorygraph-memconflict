import fcntl
import gzip
import json
import os
import sys
from pathlib import Path

import question

root = Path.cwd()
pid = sys.argv[1]
sid = int(sys.argv[2])
qid = sys.argv[3]
question.PORT = int(sys.argv[4])
src = root / "inputs/Step4_4.jsonl.gz"
with gzip.open(src, "rt") as stream:
    person = next(p for p in map(json.loads, stream) if p["ID"] == pid)
session = next(s for s in person["Full_Session_Chain"] if s["Session_ID"] == sid)
q = next(v for v in session["Session_Questions"] if v["question_id"] == qid)
unit = root / "units" / f"persona-{pid}"
key = f"formal12__p{pid}__s{sid}__{qid}"
with (unit / "writer.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    db = unit/"memory.db"
    import sqlite3
    with sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True) as conn:
        checkpoints = [json.loads(s[0]) for s in conn.execute("SELECT record FROM formal_batches")]
    assert checkpoints and max(row["session"] for row in checkpoints) == sid
    state = question.evaluate(db,"project:memconflict-"+pid,session,q,unit/"questions"/key,key)
    print(json.dumps({"question":key,"judge":state["Evaluation_Result"]["Judge_Method"],
                      "metrics":state["Evaluation_Result"]["Metrics"]}))
