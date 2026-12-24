import argparse,hashlib,json,re,shutil
from datetime import datetime,timezone
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument("experiment")
p.add_argument("profile", choices=("dream_baseline","dream_1shot_fix","eval_expansion_a"))
p.add_argument("--dataset",type=Path)
p.add_argument("--dsh",type=Path)
p.add_argument("--probe", nargs=3,type=int,metavar=("SESSION","FIRST","LAST"))
args=p.parse_args()
if not re.fullmatch(r"[a-z0-9][a-z0-9-]*",args.experiment):
    p.error("use lowercase letters, numbers and hyphens for the experiment")
root=Path(__file__).resolve().parent.parent
read=lambda path:json.loads(path.read_text())
cfg=read(root/"configs/base_qwen3vl8b.yaml") | read(root/"configs"/(args.profile+".yaml"))
cfg.update(experiment=args.experiment,upstream="http://127.0.0.1:18668",gateway_port=18669)
if args.profile!="eval_expansion_a":
    if not args.dataset or not args.dataset.is_file() or not args.dsh or not args.dsh.is_file():
        p.error("Dream runs require --dataset and --dsh files")
    cfg["dsh_binary"]=str(args.dsh.resolve())
if args.probe:
    sid,lo,hi=args.probe
    if sid<0 or lo<1 or lo>hi:
        p.error("invalid probe range")
    cfg["probe"]=dict(session=sid,first=lo,last=hi)
prompt=read(root/"prompts"/cfg["prompt"])
run=root/"runs"/(args.experiment+"__"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
run.mkdir()
for d in ("config","db","traces","reports","logs","inputs"):
    (run/d).mkdir()
sources={str(f.relative_to(root)):hashlib.sha256(f.read_bytes()).hexdigest() for f in
         sorted([*root.glob("src/**/*.py"),*root.glob("vendor/official_scoring/*.py")])}
snapshot=dict(config=cfg,prompt=prompt,upstream_commit=(root/"vendor/memorygraph.commit").read_text().strip(),source_sha256=sources)
(run/"config.snapshot.yaml").write_text(json.dumps(snapshot,indent=2,ensure_ascii=False)+"\n")
(run/"config/profile.json").write_text(json.dumps(cfg,indent=2)+"\n")
(run/"progress.json").write_text('{"status":"created"}\n')
if args.dataset:
    shutil.copyfile(args.dataset,run/"inputs/Step4_4.jsonl.gz")
print(run)
