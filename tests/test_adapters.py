import json,unittest
from pathlib import Path
from datetime_parser import parse, normalize_candidates
from id_guard import match_leaks, undeclared_references
from span_relocator import hydrate
from query_expansion import expand

FIX=Path(__file__).parent/"fixtures"
class Tests(unittest.TestCase):
    def test_dates(self):
        for name,expected in [("f398","2018-01-01"),("8518","2022-02-04")]:
            x=json.loads((FIX/(name+".json")).read_text())
            self.assertEqual(parse(x["valid_from"]).isoformat(),expected+"T00:00:00+00:00")
        self.assertEqual(parse("2018-06").day,1)
        self.assertEqual(parse("2022-02-04T12:00:00+02:00").hour,10)
        for bad in ("tonight","2024-02-31"):
            c=dict(local_id="c",valid_from=bad,object={"kind":"string","value":"test"})
            d,audit=normalize_candidates({"claims":[c]})
            self.assertEqual(d["claims"],[])
            self.assertEqual(audit[-1]["status"],"quarantined")
    def test_ids(self):
        self.assertEqual(match_leaks({"id":"EXAMPLE_MSG_1"}),["EXAMPLE_MSG_1"])
        self.assertEqual(match_leaks({"id":"ex_person"}),[])
        self.assertTrue(undeclared_references(dict(subject_local_id="x",object=dict(kind="entity",value="y")),{"x"}))
    def test_m31_shape(self):
        x=json.loads((FIX/"m31-shape.json").read_text())
        t=x["source"]
        ob=dict(source_key="4:t:30",observation_id="real",content=t,chunks=[dict(chunk_id="c",start_offset=0,end_offset=len(t))])
        item=dict(observation_id="M31",excerpt=x["excerpt"])
        d=dict(entities=[dict(local_id="e",evidence_span=item)],claims=[dict(local_id="claim",subject_local_id="e",object={"kind":"string","value":"plans"},evidence_spans=[dict(observation_id="M31",excerpt=t)])])
        _,p,a,_,_=hydrate(dict(output_text=json.dumps(d)),{"payload":{"observations":[ob]}})
        self.assertTrue(a[0]["entity_handle_only"])
        self.assertEqual(len(p["claims"]),1)
        self.assertEqual(p["claims"][0]["evidence_spans"][0]["end_offset"],len(t))
    def test_expansion(self):
        self.assertEqual(expand("How did their career change?",[("career","job work")]),"job work")
