#!/usr/bin/env bash
source "$(dirname "$0")/env.sh"
run="$(realpath "$1")"
case "$run" in "$PROJECT"/runs/*) ;; *) exit 2;; esac
cd "$run"
: "${VLLM_BIN:=vllm}"
"$MG_PYTHON" -B - "$VLLM_BIN" <<'PY'
import json,os,subprocess,sys
from pathlib import Path
from urllib.parse import urlparse
cfg=json.loads(Path("config.snapshot.yaml").read_text())["config"]
gpu=",".join(map(str,cfg["gpus"]))
rows=subprocess.check_output(["nvidia-smi","-i",gpu,"--query-gpu=uuid,memory.used","--format=csv,noheader,nounits"],text=True).splitlines()
pairs=[r.split(", ") for r in rows]
if len(pairs)!=cfg["tp"] or any(int(p[1]) for p in pairs):
    raise SystemExit("Configured GPUs are occupied or unavailable")
api=urlparse(cfg["upstream"])
cmd=[sys.argv[1],"serve",cfg["weights"],"--host",api.hostname,"--port",str(api.port),"--served-model-name",cfg["served_model"],"--dtype","bfloat16","--tensor-parallel-size",str(cfg["tp"]),"--max-model-len",str(cfg["context"]),"--max-num-seqs",str(cfg["engine_max_num_seqs"]),"--gpu-memory-utilization","0.55","--kv-cache-memory-bytes","4294967296","--max-num-batched-tokens","1024","--enforce-eager","--disable-custom-all-reduce","--attention-backend","TRITON_ATTN","--language-model-only"]
if cfg["enable_prefix_caching"]:
    cmd.append("--enable-prefix-caching")
env=dict(os.environ,CUDA_VISIBLE_DEVICES=",".join(p[0] for p in pairs),
    TRITON_PTXAS_PATH="/usr/local/cuda/bin/ptxas",TRITON_PTXAS_BLACKWELL_PATH="/usr/local/cuda/bin/ptxas",
    TRITON_CACHE_DIR=str(Path("logs/triton-cache").resolve()))
os.execvpe(cmd[0],cmd,env)
PY
