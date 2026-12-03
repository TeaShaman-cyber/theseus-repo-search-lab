"""One bounded public corpus query; verify durable correlation, not ingestion."""
import json
import os
import re
import time
import urllib.request

url="https://theseus-repo-search-preview-8bhr25zrf-semyon-s-nakama.vercel.app/mcp"
headers={"Accept":"application/json, text/event-stream","Content-Type":"application/json","x-vercel-trusted-oidc-idp-token":os.environ["VERCEL_OIDC_TOKEN"]}
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
opener=urllib.request.build_opener(NoRedirect())
count=0
def rpc(method,params):
    global count
    count+=1
    request=urllib.request.Request(url,method="POST",headers=headers,data=json.dumps({"jsonrpc":"2.0","id":count,"method":method,"params":params}).encode())
    started=time.monotonic()
    with opener.open(request,timeout=35) as response:
        payload=json.loads(response.read(2*1024*1024))
        print("RPC",method,response.status,round((time.monotonic()-started)*1000),flush=True)
    assert payload.get("id")==count
    assert "error" not in payload
    return payload["result"]
init=rpc("initialize",{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"preview-trace-verifier","version":"1"}})
headers["MCP-Protocol-Version"]=init["protocolVersion"]
def call(name,args):
    result=rpc("tools/call",{"name":name,"arguments":args})
    assert not result.get("isError"),name
    return result["structuredContent"] if "structuredContent" in result else json.loads(result["content"][0]["text"])
s=call("portable_search",{"source":"theseus-digamma","query":"zzq_no_such_declaration_923"})
assert s["status"]=="UNKNOWN"
assert s["journal_status"]=="RECORDED"
assert s["telemetry_status"]=="NOT_CONFIGURED"
assert re.fullmatch("[0-9a-f]{32}",s["trace_id"])
r=call("repo_request_get",{"request_ref":s["request_ref"]})["record"]
assert r["trace_id"]==s["trace_id"]
assert r["status"]=="UNKNOWN"
assert r["prepared_query_ns"]>=0
assert "zzq_no_such" not in str(r)
print(json.dumps({"status":"PASS","request_ref":s["request_ref"],"trace_id":s["trace_id"],"prepared_query_ns":r["prepared_query_ns"],"telemetry_status":s["telemetry_status"],"synthetic":True,"revision":r["cli_revision"]}))
