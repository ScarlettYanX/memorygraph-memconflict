import csv,json,os,re,time,sys
from pathlib import Path
root=Path.cwd()
out=root/"sample-records"
exp="dream-eval-b12"
def link(dest,source):
    dest.parent.mkdir(parents=True,exist_ok=True)
    if not dest.is_symlink():
        dest.symlink_to(os.path.relpath(source,dest.parent),target_is_directory=source.is_dir())
def archive(branch,p,s,t,stage,n):
    return out/branch/f"p{p[:8]}__s{int(s):02d}__{t}__{stage}__r{n:02d}__{exp}"
def timestamp(p):
    m=re.search(r"(\d{8})[T-](\d{6})",p.name)
    return "".join(m.groups())
def sync():
    for batch in root.glob("units/*/traces/formal12*"):
        p,s,a,b=re.fullmatch(r"formal12__p(.+)__s(\d+)__m(\d+)-m(\d+)",batch.name).groups()
        counts={}
        for trial in sorted((batch/"attempts").glob("*"),key=timestamp):
            for req in sorted(trial.glob("*-memorygraph_*")):
                stage=req.name.split("_")[-1]
                counts[stage]=counts.get(stage,0)+1
                dest=archive("extraction",p,s,f"m{int(a):02d}-m{int(b):02d}",stage,counts[stage])
                link(dest/"model-request",req)
                link(dest/"batch-audit",trial)
    for case in (root/"traces/wire").glob("formal12*"):
        p,s,q=re.fullmatch(r"formal12__p(.+)__s(\d+)__Q_(\d+)",case.name).groups()
        sample=root/"units"/("persona-"+p)/"questions"/case.name
        for mode,stage in [("answer","dsh-answer"),("judge","judge")]:
            trials=sorted((sample/(mode+"-attempts")).glob("*"),key=timestamp)
            for n,req in enumerate(sorted((case/mode).glob("*"),key=lambda x:(timestamp(x),x.name)),1):
                dest=archive("answer-and-evaluation",p,s,f"q{int(q):03d}",stage,n)
                link(dest/"model-request",req)
                link(dest/"question.json",sample/"sample.json")
                matches=[x for x in trials if timestamp(x)<=timestamp(req)]
                if matches:
                    link(dest/"attempt-records",matches[-1])
                scored=sample/"scored.json"
                if mode=="judge" and matches and scored.exists() and root/json.loads(scored.read_text())["judge_trace"]==matches[-1]:
                    link(dest/"official-score.json",scored)
    scores=sorted(root.glob("units/*/questions/*/scored.json"),key=lambda x:x.stat().st_mtime)[:8]
    dest=root/"results/first-eight-official-scores.csv"
    if len(scores)==8 and not dest.exists():
        with dest.open("w",newline="") as f:
            w=csv.writer(f); w.writerow(["case","judge","metric","score","source"])
            for score in scores:
                e=json.loads(score.read_text())["Evaluation_Result"]
                for k,v in e["Metrics"].items():w.writerow([score.parent.name,e["Judge_Method"],k,v,str(score)])
if __name__=="__main__":
    while True:
        sync()
        if "--watch" not in sys.argv or (root/"results/run-result.json").exists():break
        time.sleep(60)
