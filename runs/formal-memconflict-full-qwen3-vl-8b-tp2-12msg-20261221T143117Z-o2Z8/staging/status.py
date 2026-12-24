import collections
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from question import official
from runner import ROOT, load, save, utc

def all_rows(pattern):
    for path in ROOT.glob(pattern):
        try:
            yield load(path)
        except FileNotFoundError:
            continue

def status():
    batches = list(all_rows("units/persona-*/traces/*/batch-result.json"))
    requests = collections.defaultdict(collections.Counter)
    paths = ("units/persona-*/traces/*/attempts/*/*/request-result.json",
             "traces/wire/*/*/*/summary.json")
    for pattern in paths:
        for row in all_rows(pattern):
            count = requests[row["stage"]]
            usage = row.get("usage") or {}
            count["requests_with_results"] += 1
            count["requests_with_usage"] += bool(usage)
            count["input_tokens"] += usage.get("input_tokens", usage.get("prompt_tokens", 0)) or 0
            count["output_tokens"] += usage.get("output_tokens", usage.get("completion_tokens", 0)) or 0
            count["request_wall_s"] += row.get("wall_s", row.get("elapsed_s", 0))
    scores = list(all_rows("units/persona-*/questions/*/scored.json"))
    progress = list(all_rows("units/persona-*/progress.json"))
    result = dict(at=utc(), batches=len(batches), empty=sum(x["empty_extraction"] for x in batches),
                  splits=sum(1 for _ in ROOT.glob("units/persona-*/traces/*/split.json")),
                  failed_attempts=sum(x["status"]=="failed" for x in all_rows("units/persona-*/traces/*/attempts/*/batch-attempt-result.json")),
                  messages=sum(x["count"] for x in batches), claims=sum(x["metrics"]["committed"] for x in batches),
                  scored=len(scores), progress=progress, request_costs=requests)
    if scores:
        save(ROOT/"results/official-summary.json", dict(at=utc(), expected_questions=3750,
             all_questions_scored=len(scores)==3750,
             official=official.build_session_evaluation_summary(scores),
             white_box_by_k=official.build_white_box_summary_by_k(scores)))
    try:
        with urlopen("http://127.0.0.1:18468/metrics", timeout=4) as res:
            result["vllm"] = [line for line in res.read().decode().splitlines()
                              if line.startswith(("vllm:num_requests_running{","vllm:num_requests_waiting{",
                                                  "vllm:generation_tokens_total{"))]
        result["gpu_csv"] = subprocess.check_output(["nvidia-smi","--query-gpu=index,utilization.gpu,memory.used",
                                     "--format=csv,noheader","-i","5,6"],text=True,timeout=5).splitlines()
    except Exception as e:
        result["telemetry_error"] = repr(e)
    save(ROOT/"results/live-status.json", result)
    print(json.dumps({k:v for k,v in result.items() if k!="progress"}, ensure_ascii=False),flush=True)

def inventory():
    dest = ROOT/"results/server-file-inventory.txt"
    paths = sorted({str(p) for p in ROOT.rglob("*") if p.is_symlink() or (p.is_file() and not p.name.endswith(".tmp"))} | {str(dest)})
    tmp = dest.with_suffix(".tmp")
    tmp.write_text("\n".join(paths)+"\n")
    tmp.replace(dest)

def alive(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False

if __name__ == "__main__":
    if "--watch" not in sys.argv:
        status()
        inventory()
    else:
        pid = int((ROOT/"logs/formal.pid").read_text())
        while alive(pid):
            status()
            inventory()
            time.sleep(60)
        status()
        inventory()
