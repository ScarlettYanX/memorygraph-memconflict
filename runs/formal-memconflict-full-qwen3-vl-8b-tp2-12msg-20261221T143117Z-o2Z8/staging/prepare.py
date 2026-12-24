import json
from pathlib import Path
p=Path("config/profile.json")
cfg=json.loads(p.read_text())
cfg.update(gateway_port=18512, dream_batch_size=12, scope="official_full", temperature=.7, top_p=.8)
p.write_text(json.dumps(cfg,indent=2)+"\n")
p=Path("staging/model_gateway.py")
s=p.read_text()
s=s.replace('req.path.startswith("/judge")','"/judge/" in req.path')
s=s.replace('folder=logroot/(time.strftime', 'folder=logroot/req.match_info["case"]/op/(time.strftime')
s=s.replace('    folder.mkdir()', '    folder.mkdir(parents=True)')
s=s.replace('for endpoint in ("/v1/responses","/v1/chat/completions","/judge/v1/chat/completions"):', 'async def health(req):\n    return web.json_response({"status":"ok"})\napp.router.add_get("/health",health)\nfor endpoint in ("/case/{case:[A-Za-z0-9_-]+}/v1/chat/completions","/case/{case:[A-Za-z0-9_-]+}/judge/v1/chat/completions"):')
p.write_text(s)
