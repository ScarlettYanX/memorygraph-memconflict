import re
STOP=set("a an the their his her user users s what how did do does has have had is are was were about of in on to for and or it they change changed changes recently".split())
def rewrite(question):
    terms=[t for t in re.findall(r"[a-z0-9]+",question.lower()) if t not in STOP]
    return " ".join(dict.fromkeys(terms)) or question
