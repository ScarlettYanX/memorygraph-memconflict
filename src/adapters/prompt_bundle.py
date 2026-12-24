import copy,json
def enc(x):return json.dumps(x,sort_keys=True,separators=(",",":"))
def make_example(target, text):
    ex=copy.deepcopy(target)
    o=ex["payload"]["observations"][0]
    o.update(observation_id="EXAMPLE_MSG_1",source_key="EXAMPLE_source",content=text,observed_at="2026-03-20T00:00:00Z",effective_at=None)
    o["chunks"]=[dict(chunk_id="EXAMPLE_CHUNK_1",ordinal=0,content=text,start_offset=0,end_offset=len(text))]
    ex["payload"].update(observations=[o],bundle_id="EXAMPLE_bundle",bank_id="EXAMPLE_bank",alias_hints=[],metadata={})
    return ex

def input_messages(bundle, prompt):
    example, answer=prompt
    text=json.loads(example['content'])['payload']['observations'][0]['content']
    return [dict(role='user',content=enc(make_example(bundle,text))),answer,
            dict(role='user',content=enc(bundle))]
