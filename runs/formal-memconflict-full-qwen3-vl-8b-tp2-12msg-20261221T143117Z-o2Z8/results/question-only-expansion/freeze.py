import json,re
from pathlib import Path
o=Path(__file__).resolve().parent
rules=[
("marital|relationship","marital status married wedding spouse divorce divorced single dating relationship partner"),
("career|employment","career situation job title position role employer company industry career work entrepreneur startup business"),
("company|employer","company employer workplace organization business startup firm"),
("job title","job title position role promotion senior junior"),
("social","social status friends hangout meet event party frequency alone"),
("health","health status sick illness diagnosis symptom doctor medication recovery exercise sleep"),
("work status","work status working job employed unemployed stopped quit layoff break")]
def expand(question):
    hits=[(r,v) for r,v in rules if re.search(r'\b(?:'+r+r')\b',question.lower())]
    assert len(hits)==1
    return dict(question=question,rule=hits[0][0],expanded=" ".join(dict.fromkeys(hits[0][1].split())))
qs=[x["question"] for x in json.loads((o.parent/"question-only-rewrite/frozen-queries.json").read_text())]
(o/"frozen-expanded-queries.json").write_text(json.dumps(dict(rules=rules,queries=list(map(expand,qs)),rrf_weights=[1,1],rrf_k=60),indent=2))
