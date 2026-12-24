import json,glob,urllib.request,urllib.error,time
p=glob.glob('traces/wire/*/answer/*709f*/request.json')[0]
body=json.load(open(p))
t=next(t for t in body["tools"] if t["function"]["name"]=="mcp__memorygraph__recall")
body.update(tools=[t],tool_choice={"type":"function","function":{"name":t["function"]["name"]}},
            max_tokens=800,stream=False)
body.pop("stream_options",None)
req=urllib.request.Request("http://127.0.0.1:18468/v1/chat/completions",json.dumps(body).encode(),
                           {"Content-Type":"application/json"})
t0=time.monotonic()
try:
    with urllib.request.urlopen(req,timeout=240) as r:
        d=json.load(r)
except urllib.error.HTTPError as e:
    d={"status":e.code,"error":e.read().decode()}
print(json.dumps({"wall_s":time.monotonic()-t0,"response":d},ensure_ascii=False))
