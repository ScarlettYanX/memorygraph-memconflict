from pathlib import Path
p=Path("staging/model_gateway.py")
s=p.read_text()
Path("staging/model_gateway.before-recall-adapter.py").write_text(s)
s=s.replace("from aiohttp import", "from recall_wire import trace_folder, recall_request, recall_sse\nfrom aiohttp import",1)
s=s.replace('    folder=logroot/req.match_info["case"]/op/(time.strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex)\n    folder.mkdir(parents=True)',
            '    folder=trace_folder(logroot,req.match_info["case"],op)\n    save(folder,"dsh-or-judge-request.json",body)')
s=s.replace('    save(folder,"request.json",body)', '    tool=recall_request(body,op)\n    save(folder,"request.json",body)')
s=s.replace('with (folder/"response.sse").open("wb")', 'with (folder/"raw-response.sse").open("wb")')
s=s.replace('(folder/"response.raw").write_bytes(data)', '(folder/"raw-response.json").write_bytes(data)')
s=s.replace('                return web.Response(status=up.status,body=data,headers={"Content-Type":ct})',
'''                if tool and up.status == 200:
                    data = recall_sse(data, tool, folder.name.split("__")[1].replace("-", "_"))
                    (folder/"dsh-recall-tool-call.sse").write_bytes(data)
                    return web.Response(status=200,body=data,headers={"Content-Type":"text/event-stream"})
                return web.Response(status=up.status,body=data,headers={"Content-Type":ct})''')
s=s.replace('port=cfg["gateway_port"])', 'port=int(os.getenv("MEMCONFLICT_GATEWAY_TEST_PORT", cfg["gateway_port"])))')
assert "recall_sse(data" in s and "folder=trace_folder" in s and 'MEMCONFLICT_GATEWAY_TEST_PORT' in s
p.write_text(s)
p=Path("staging/runner.py")
s=p.read_text()
p.write_text(s.replace('    p = path / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:10])\n    p.mkdir(parents=True)\n    return p','''    path.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    seq = sum(1 for item in path.iterdir() if item.is_dir()) + 1
    while True:
        p = path / f"attempt-{seq:03d}__{stamp}"
        try:
            p.mkdir()
            return p
        except FileExistsError:
            seq += 1'''))
