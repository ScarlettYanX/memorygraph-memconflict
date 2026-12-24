import json,sys
from pathlib import Path
root=Path(__file__).resolve().parent
db,bank,trace,output,*extra=sys.argv[1:]
patch=[
 {"id":"agent-default-model","config":{"provider":"qwen-local","model":"Qwen/Qwen3.8-27B-FP8"}},
 {"id":"llm-pi-ai","config":{"providers":{"qwen-local":{"apiKeyEnv":"PILOT_LOCAL_API_KEY","api":"openai-completions","baseURL":"http://127.0.0.1:18369/v1","models":[{"id":"Qwen/Qwen3.8-27B-FP8","contextWindow":16384,"maxTokens":8192}],"compat":{"maxTokensField":"max_tokens"}}}}},
 {"id":"mcp-memorygraph","name":"@deepseek-ai/dsh-mcp-client","config":{"serverName":"memorygraph","transport":"stdio","command":str(Path.home()/"miniforge3/envs/VLM/bin/python"),"args":["-B",str(root/"recall_probe_mcp.py"),db,bank,trace,*extra],"env":{"PYTHONPATH":str(root.parents[1]/"vendor/memorygraph/src")+":"+str(root.parent/"retrieval")},"failOnStartupError":True,"toolCallTimeoutMs":30000}},
]
patch[2] = {"insert": [patch[2]]}
patch.append({"id":"session-title-llm","disabled":True})
for entry in ("tool-bash","tool-pwsh","tool-fs","tool-fs-search","tool-web","tool-jobs","tool-agent-team","tool-subagent-control","tool-subagent","tool-subagent-fork","tool-workflow","tool-goal","tool-todo","tool-skill"):
    patch.append({"id":entry,"disabled":True})
Path(output).write_text(json.dumps(patch,indent=2),encoding="utf-8")
