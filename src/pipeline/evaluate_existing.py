"""Score existing, checkpointed histories via isolated temporal index copies."""
import argparse, gzip, json, sqlite3, tempfile
from contextlib import closing
from pathlib import Path
from memorygraph.api import _canonical_timestamp
from runner import ROOT, PROFILE
from evaluate import evaluate
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--source-run',type=Path,required=True)
    parser.add_argument('--dsh',type=Path,required=True)
    args=parser.parse_args()
    source=args.source_run.resolve()
    if not PROFILE.get('reuse_baseline_graph') or source==ROOT:raise ValueError('Requires a separate source graph and evaluation run')
    PROFILE['dsh_binary']=str(args.dsh.resolve(strict=True))
    selected=set(PROFILE['persona_ids'])
    if len(selected)!=12:raise ValueError('Expected 12 instances')
    with gzip.open(source/'inputs/Step4_4.jsonl.gz','rt') as stream:
        for person in map(json.loads,stream):
            pid=person['ID']
            if pid not in selected:continue
            unit=source/'units'/('persona-'+pid)
            if not unit.exists():unit=source/'db'/('persona-'+pid)
            for session in person['Full_Session_Chain']:
                sid=session['Session_ID']
                if not session['Session_Questions'] or not (unit/'sessions'/f'session-{sid}.json').exists():continue
                with tempfile.TemporaryDirectory() as temp:
                    db=Path(temp)/'prefix.db'
                    with closing(sqlite3.connect((unit/'memory.db').as_uri()+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(db)) as dst:
                        src.backup(dst)
                        for table in ('embeddings','search_documents'):
                            dst.execute('delete from '+table+" where resource_type='claim' and resource_id in(select id from claims where system_from>?)",(_canonical_timestamp(session['Date']+'T23:59:59Z'),))
                        dst.commit()
                    for question in session['Session_Questions']:
                        key=f"formal12__p{pid}__s{sid}__{question['question_id']}"
                        evaluate(db,'project:memconflict-'+pid,session,question,ROOT/'db'/('persona-'+pid)/'questions'/key,key)
if __name__=='__main__':main()
