import collections
import json
import sqlite3
from pathlib import Path

run = Path.cwd()
by_persona = {}
totals = collections.Counter()
for path in sorted((run/"units").glob("persona-*/memory.db")):
    with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5) as connection:
        qc = connection.execute("PRAGMA quick_check").fetchone()[0]
        ledger = [json.loads(row[0]) for row in connection.execute("SELECT record FROM formal_batches")]
        claims = connection.execute("SELECT count(*) FROM claims").fetchone()[0]
    current = dict(quick_check=qc, batches=len(ledger), messages=sum(x["count"] for x in ledger), current_claim_rows=claims)
    by_persona[path.parent.name] = current
    totals.update(batches=current["batches"], messages=current["messages"], committed_claims=sum(x["metrics"]["committed"] for x in ledger),
                  graph_claim_rows=claims, empty_extractions=sum(bool(x["empty_extraction"]) for x in ledger))
print(json.dumps(dict(totals=totals, sqlite=by_persona), indent=2))
