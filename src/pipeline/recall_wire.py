import json
import re
import time
from pathlib import Path

RECALL = "mcp__memorygraph__recall"

def trace_folder(root, case, stage):
    parent = root / case / stage
    label = {"answer": "dsh-answer", "judge": "official-llm-judge"}[stage]
    parent.mkdir(parents=True, exist_ok=True)
    seq = sum(1 for p in parent.iterdir() if p.is_dir()) + 1
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    while True:
        pid, session, question = re.fullmatch(r"formal12__p(.+)__s(\d+)__Q_(\d+)", case).groups()
        experiment = Path.cwd().name.split("__", 1)[0]
        dest = parent / f"{experiment}__p{pid}__s{int(session):02d}__q{int(question):03d}__{label}__r{seq:03d}__{stamp}"
        try:
            dest.mkdir()
            return dest
        except FileExistsError:
            seq += 1

def recall_request(body, stage):
    if stage != "answer" or not body.get("tools"):
        return None
    tool = next((item for item in body.pop("tools") if item["function"]["name"] == RECALL), None)
    body.pop("tool_choice", None)
    body.pop("parallel_tool_calls", None)
    if any(item["role"] == "tool" for item in body["messages"]) or tool is None:
        return None
    params = dict(tool["function"]["parameters"])
    params["required"] = list(dict.fromkeys([*params["required"], "as_of", "limit"]))
    body["messages"].append(dict(role="user", content=(
        "For the required MemoryGraph Recall call, return only its JSON arguments. "
        "Use the exact bank, as_of and limit requested above. Set query to the question or its relevant search terms."
    )))
    body.update(response_format={"type":"json_schema","json_schema":{
        "name":"memorygraph_recall_arguments","strict":True,"schema":params}},
        stream=False,max_tokens=1024)
    body.pop("stream_options",None)
    return tool

def recall_sse(raw, tool, request_number):
    answer = json.loads(raw)
    choice = answer["choices"][0]
    if choice.get("finish_reason") != "stop":
        raise ValueError(f"Recall arguments generation stopped with {choice.get('finish_reason')}")
    provided = json.loads(choice["message"]["content"])
    arguments = json.dumps(provided, ensure_ascii=False)
    call = dict(index=0, id=f"call_memorygraph_recall_{request_number}", type="function",
                function=dict(name=tool["function"]["name"], arguments=arguments))
    envelope = dict(id=answer["id"], object="chat.completion.chunk",
                    created=answer["created"], model=answer["model"])
    chunks = [
        dict(envelope, choices=[dict(index=0, delta=dict(role="assistant", tool_calls=[call]), finish_reason=None)]),
        dict(envelope, choices=[dict(index=0, delta={}, finish_reason="tool_calls")]),
        dict(envelope, choices=[], usage=answer.get("usage")),
    ]
    return ("".join("data: "+ json.dumps(chunk, ensure_ascii=False) + "\n\n" for chunk in chunks)
            + "data: [DONE]\n\n").encode()
