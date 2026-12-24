import asyncio,json,os,time,uuid
from contextlib import asynccontextmanager
from pathlib import Path
from recall_wire import trace_folder, recall_request, recall_sse
from aiohttp import web,ClientSession,ClientTimeout,ClientConnectorError

cfg=json.loads(Path("config/profile.json").read_text())
logroot=Path("traces/wire")
logroot.mkdir(parents=True,exist_ok=True)
class Scheduler:
    def __init__(self):
        self.changed=asyncio.Condition()
        self.used=0
        self.waiting_qa=0
    @asynccontextmanager
    async def slot(self,qa):
        async with self.changed:
            self.waiting_qa+=int(qa)
            try:
                await asyncio.wait_for(self.changed.wait_for(lambda:self.used<cfg["gateway_concurrency"] and (qa or not self.waiting_qa)),cfg["queue_timeout_s"])
                self.used+=1
            finally:
                self.waiting_qa-=int(qa)
                self.changed.notify_all()
        try:yield
        finally:
            async with self.changed:
                self.used-=1
                self.changed.notify_all()
slots=Scheduler()
def save(folder,name,obj):
    (folder/name).write_text(json.dumps(obj,ensure_ascii=False))
async def forward(req):
    body=await req.json()
    chat=req.path.endswith("chat/completions")
    op="judge" if "/judge/" in req.path else "answer" if chat else json.loads(body["input"])["operation"]
    folder=trace_folder(logroot,req.match_info["case"],op)
    save(folder,"dsh-or-judge-request.json",body)
    for k in ("enable_thinking","thinking","reasoning","reasoning_effort","thinking_budget","max_completion_tokens"):body.pop(k,None)
    body.update(chat_template_kwargs={**(body.get("chat_template_kwargs") or {}),"enable_thinking":False})
    body["max_tokens" if chat else "max_output_tokens"]=8192
    body["model"]=cfg["served_model"]
    if chat and body.get("stream"):body["stream_options"]={"include_usage":True}
    tool=recall_request(body,op)
    save(folder,"request.json",body)
    started=time.monotonic()
    s=dict(stage=op,enable_thinking=False,reasoning_tokens=None,finish_reason=None,errors=[],retries=0,client_disconnected=False)
    def inspect(obj):
        usage=obj.get("usage") or {}
        if usage:
            s["usage"]=usage
            details=usage.get("completion_tokens_details") or usage.get("output_tokens_details") or {}
            s["reasoning_tokens"]=details.get("reasoning_tokens")
        if obj.get("incomplete_details"):s["finish_reason"]=obj["incomplete_details"].get("reason")
        for item in obj.get("choices",[]):
            if item.get("finish_reason"):s["finish_reason"]=item["finish_reason"]
        if obj.get("status"):s["status"]=obj["status"]
    try:
        async with slots.slot(chat), ClientSession(timeout=ClientTimeout(total=None,sock_connect=10,sock_read=cfg["read_timeout_s"])) as client:
            s["queue_s"]=round(time.monotonic()-started,3)
            upstream_start=time.monotonic()
            s["queue_ms"]=round(s["queue_s"]*1000)
            url=cfg["upstream"]+"/v1/"+("chat/completions" if chat else "responses")
            for n in range(3):
                try:
                    up=await client.post(url,json=body)
                    if up.status not in (429,503) or n==2:break
                    (folder/f"retry-{n}-{up.status}.raw").write_bytes(await up.read());up.release()
                except ClientConnectorError as e:
                    if n==2:raise
                    (folder/f"retry-{n}.txt").write_text(repr(e))
                s["retries"]+=1
                await asyncio.sleep(2**n)
            async with up:
                s["http_status"]=up.status
                ct=up.headers.get("Content-Type","application/json")
                if up.status>=400:s["errors"].append(f"HTTP {up.status}")
                if "event-stream" in ct:
                    out=web.StreamResponse(status=up.status,headers={"Content-Type":ct})
                    await out.prepare(req)
                    with (folder/"raw-response.sse").open("wb") as raw:
                        async for line in up.content:
                            raw.write(line);raw.flush()
                            if line.startswith(b"data:") and line[5:].strip()!=b"[DONE]":
                                try:inspect(json.loads(line[5:]))
                                except ValueError as e:s["errors"].append(str(e))
                            if not s["client_disconnected"]:
                                try:await out.write(line)
                                except ConnectionError:s["client_disconnected"]=True
                    return out
                data=await up.read()
                (folder/"raw-response.json").write_bytes(data)
                try:
                    obj=json.loads(data);inspect(obj)
                    if not chat and up.status==200:
                        text=obj.get("output_text") or "".join(b.get("text","") for x in obj.get("output",[]) for b in x.get("content",[]) if b.get("type")=="output_text")
                        json.loads(text)
                except ValueError as e:s["errors"].append(str(e))
                if tool and up.status == 200:
                    data = recall_sse(data, tool, folder.name.split("__")[1].replace("-", "_"))
                    (folder/"dsh-recall-tool-call.sse").write_bytes(data)
                    return web.Response(status=200,body=data,headers={"Content-Type":"text/event-stream"})
                return web.Response(status=up.status,body=data,headers={"Content-Type":ct})
    except Exception as e:
        s["errors"].append(repr(e))
        return web.json_response({"error":str(e)},status=503)
    finally:
        s["upstream_ms"]=round((time.monotonic()-upstream_start)*1000) if "upstream_start" in locals() else None
        s.setdefault("queue_ms",round((time.monotonic()-started)*1000))
        s["elapsed_s"]=round(time.monotonic()-started,3)
        if s["finish_reason"] in ("length","max_output_tokens"):s["errors"].append("length")
        if s["reasoning_tokens"] and s["reasoning_tokens"]>0:s["errors"].append("unexpected_reasoning_tokens")
        save(folder,"summary.json",s)
app=web.Application(client_max_size=16*1024**2)
async def health(req):
    return web.json_response({"status":"ok"})
app.router.add_get("/health",health)
for endpoint in ("/case/{case:[A-Za-z0-9_-]+}/v1/chat/completions","/case/{case:[A-Za-z0-9_-]+}/judge/v1/chat/completions"):app.router.add_post(endpoint,forward)
web.run_app(app,host="127.0.0.1",port=int(os.getenv("MEMCONFLICT_GATEWAY_TEST_PORT", cfg["gateway_port"])))

