import json
import time
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from dataclasses import replace
from reanchor import adapt
from memorygraph.providers.openai_compatible import _structured_output
from memorygraph import MemoryGraph
from memorygraph.providers.openai_compatible import OpenAICompatibleConfig, OpenAICompatibleDreamProvider

MODEL="Qwen/Qwen3.8-27B-FP8"
API="http://127.0.0.1:18369/v1/responses"
context={}
log_dir=None

def log(name, record):
    with (log_dir/(name+".jsonl")).open("a",encoding="utf8") as f:
        f.write(json.dumps({**context,**record},ensure_ascii=False,default=str)+"\n")

def request_metrics():
    names = {
        "request_queue_time_seconds", "request_prefill_time_seconds",
        "request_decode_time_seconds", "e2e_request_latency_seconds",
    }
    result = {}
    try:
        endpoint = API.replace(":18471/v1/responses", ":18468/metrics")
        with urlopen(endpoint, timeout=2) as response:
            for line in response.read().decode().splitlines():
                match = re.match(r"^vllm:([a-z_]+)_(sum|count)(?:[{][^}]*[}])? ([0-9.eE+-]+)", line)
                if match and match[1] in names:
                    key = match[1]+"_"+match[2]
                    result[key] = result.get(key, 0.0) + float(match[3])
    except OSError:
        pass
    return result

class TracedTransport:
    def request(self, *, payload, headers):
        operation=json.loads(payload["input"])["operation"]
        log("stage_progress",dict(stage=operation,event="start",session_id=self.session,batch=self.batch))
        request=Request(API,data=json.dumps(payload).encode(),headers=headers,method="POST")
        before = request_metrics()
        started = time.time()
        try:
            with urlopen(request,timeout=3600) as response:
                result=json.load(response)
        except Exception as error:
            log("extraction",dict(session_id=self.session,batch=self.batch,request=payload,error=str(error),started=started,ended=time.time()))
            raise
        ended = time.time()
        after = request_metrics()
        serving_times = {}
        for key in after:
            if not key.endswith("_count"):
                continue
            metric = key[:-6]
            sum_key = metric + "_sum"
            if after[key]-before.get(key, 0) == 1 and sum_key in after:
                serving_times[metric] = after[sum_key]-before.get(sum_key, 0)
        log("extraction",dict(session_id=self.session,batch=self.batch,request=payload,response=result,started=started,ended=ended,serving_times=serving_times))
        self.last_response = result
        return result

class ReanchoredProvider(OpenAICompatibleDreamProvider):
    def extract(self, source_bundle):
        result = super().extract(source_bundle)
        transport = self.transport
        raw = _structured_output(transport.last_response)
        observations = {o.observation_id: o.content for o in source_bundle.observations}
        def emit(row):
            log("extraction", dict(event="reanchor", session_id=transport.session,
                                  batch=transport.batch, bundle_id=source_bundle.bundle_id, **row))
        def skipped(index, field, missing_id):
            log("skipped_candidates", dict(session_id=transport.session, batch=transport.batch,
                bundle_id=source_bundle.bundle_id, candidate_index=index, raw_candidate=raw["claims"][index],
                missing_field=field, missing_id=missing_id))
        from reanchor import skip_logger
        skip_logger.set(skipped)
        return replace(result, candidates=adapt(result.candidates, observations, emit))

def messages(session):
    ordered=sorted(session["Session_Dialogue"],key=lambda x:int(re.search(r"\d+",x)[0]) if re.search(r"\d+",x) else 0)
    for key in ordered:
        for item in session["Session_Dialogue"][key]:
            if item.get("role") in ("user","assistant") and item.get("content"):
                yield key,item

def stamp(day,item,index):
    for k in ("chat_time","timestamp","created_at","time"):
        if isinstance(item.get(k),str):
            try:
                parsed=datetime.fromisoformat(item[k].replace("Z","+00:00"))
                return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).isoformat()
            except ValueError:
                continue
    return (datetime.fromisoformat(day).replace(tzinfo=timezone.utc)+timedelta(seconds=index)).isoformat()

