import hashlib
import json
import os
import time
import urllib.error
import urllib.request

url="https://theseus-repo-search-preview-c60cx78il-semyon-s-nakama.vercel.app/mcp"
headers={"Accept":"application/json, text/event-stream","Content-Type":"application/json",
         "x-vercel-trusted-oidc-idp-token":os.environ["VERCEL_OIDC_TOKEN"]}
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
opener=urllib.request.build_opener(NoRedirect())
count=0
def rpc(method,params):
    global count
    count+=1
    request=urllib.request.Request(url,method="POST",headers=headers,data=json.dumps({"jsonrpc":"2.0","id":count,"method":method,"params":params}).encode())
    started=time.monotonic()
    try:
        with opener.open(request,timeout=35) as response:
            payload=json.loads(response.read(2*1024*1024))
            print("RPC",method,response.status,round((time.monotonic()-started)*1000),flush=True)
    except urllib.error.HTTPError as error:
        print("HTTP_FAILURE",method,error.code,error.headers.get("x-vercel-error"),flush=True)
        raise SystemExit(2) from None
    if "error" in payload or payload.get("id")!=count:
        print("RPC_FAILURE",method,flush=True)
        raise SystemExit(3)
    return payload["result"]
init=rpc("initialize",{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"theseus-preview-verifier","version":"1"}})
assert init["serverInfo"]["name"]=="Repo Search prepared-split research canary"
headers["MCP-Protocol-Version"]=init["protocolVersion"]
tools=rpc("tools/list",{})
assert {t["name"] for t in tools["tools"]}=={"portable_scope","portable_search","portable_context"}
def call(name,args):
    result=rpc("tools/call",{"name":name,"arguments":args})
    if result.get("isError"):
        print("TOOL_FAILURE",name,flush=True)
        raise SystemExit(4)
    return result["structuredContent"] if "structuredContent" in result else json.loads(result["content"][0]["text"])
scope=call("portable_scope",{})
assert scope["accepted"]==46
assert set(scope["available"])=={"theseus-digamma","nikolaou-proof-space"}
cases={"theseus-digamma":("lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero","86de7c71d7b3254749c66ec005e128d51173653e0b5323250358c195e73ddcc6"),"nikolaou-proof-space":("lean:PD.Primes.E'","6fcde428b6621ea3dd36e331055798a0cd122f4c1d486b64451880e78c627ce6")}
digests={}
for source,(name,expected) in cases.items():
    s=call("portable_search",{"source":source,"query":name})
    c=call("portable_context",{"source":source,"declaration":name})
    m=call("portable_search",{"source":source,"query":"zzq_no_such_declaration_923"})
    assert s["status"]=="FOUND"
    assert m["status"]=="UNKNOWN"
    digest=hashlib.sha256(json.dumps({"hits":s["hits"],"context":c["context"],"miss":m["hits"]},sort_keys=True).encode()).hexdigest()
    assert digest==expected,(source,digest)
    digests[source]=digest
print(json.dumps({"status":"PASS","calls":count,"scope":scope,"result_sha256":digests},sort_keys=True))
