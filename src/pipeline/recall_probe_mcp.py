import json
import sys
from pathlib import Path
from memorygraph.mcp.server import MemoryGraphMCPServer, JSONRPCError, _read_message, _write_message, _error_response

db, bank, trace = sys.argv[1:4]
as_of = sys.argv[4] if len(sys.argv) > 4 else None
server = MemoryGraphMCPServer(db)
delivered = False
try:
    while (request := _read_message(sys.stdin.buffer)) is not None:
        try:
            method, params = request.get("method"), request.get("params", {})
            if method == "tools/call":
                args = params.get("arguments", {})
                if params.get("name") != "recall" or args.get("bank") != bank:
                    raise JSONRPCError(-32602, "Use recall with the configured bank")
                if as_of is not None and args.get("as_of") != as_of:
                    raise JSONRPCError(-32602, "Recall requires the configured as_of")
                if delivered:
                    raise JSONRPCError(-32602, "One successful Recall per question")
                if len(sys.argv)>6:
                    from query_expansion import expand
                    config=json.loads(sys.argv[6])
                    question=sys.argv[5]
                    mode=config["query_expansion"]
                    if mode not in ("none","domain_synonyms_a"):raise ValueError(mode)
                    rules=json.loads(sys.argv[7]) if mode=="domain_synonyms_a" else []
                    args.update(query=expand(question,rules) if mode=="domain_synonyms_a" else question,
                                max_tokens=config["word_budget"],limit=config["mcp_limit"])
            response = server.handle_message(request)
            if method == "tools/call" and response and "result" in response:
                result = response["result"]
                if not result.get("isError") and "structuredContent" in result:
                    result["content"].append({
                        "type": "text",
                        "text": json.dumps(result["structuredContent"], ensure_ascii=False),
                    })
            if method == "tools/list" and response:
                response["result"]["tools"] = [x for x in response["result"]["tools"] if x["name"] == "recall"]
        except JSONRPCError as error:
            response = _error_response(request.get("id"), error)
        if method == "tools/call":
            delivered = delivered or bool(response and "result" in response and not response["result"].get("isError"))
            with Path(trace).open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(dict(request=request,response=response),ensure_ascii=False)+"\n")
        if response is not None:
            _write_message(sys.stdout.buffer, response)
finally:
    server.close()
