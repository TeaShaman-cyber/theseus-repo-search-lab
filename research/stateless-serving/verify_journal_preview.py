"""One marked synthetic protected-preview journal acceptance; no secret output."""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

url="https://theseus-repo-search-preview-4gdw6okoo-semyon-s-nakama.vercel.app/mcp"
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
        print("HTTP_FAILURE",method,error.code,flush=True)
        raise SystemExit(2) from None
    if "error" in payload or payload.get("id")!=count:
        raise ValueError("RPC rejected")
    return payload["result"]
init=rpc("initialize",{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"theseus-journal-verifier","version":"1"}})
headers["MCP-Protocol-Version"]=init["protocolVersion"]
tools=rpc("tools/list",{})
assert {t["name"] for t in tools["tools"]}=={"portable_scope","portable_search","portable_context","repo_request_get","repo_feedback","repo_feedback_get","repo_review"}
def call(name,args):
    result=rpc("tools/call",{"name":name,"arguments":args})
    if result.get("isError"):
        print("TOOL_FAILURE",name,flush=True)
        raise SystemExit(4)
    return result["structuredContent"] if "structuredContent" in result else json.loads(result["content"][0]["text"])
source="theseus-digamma"
name="lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero"
s=call("portable_search",{"source":source,"query":name})
print("SEARCH_JOURNAL",s.get("journal_status"),s.get("request_ref"),flush=True)
assert s["journal_status"]=="RECORDED"
assert s["status"]=="FOUND"
c=call("portable_context",{"source":source,"declaration":name})
assert c["journal_status"]=="RECORDED"
m=call("portable_search",{"source":source,"query":"zzq_no_such_declaration_923"})
assert m["journal_status"]=="RECORDED"
assert m["status"]=="UNKNOWN"
digest=hashlib.sha256(json.dumps({"hits":s["hits"],"context":c["context"],"miss":m["hits"]},sort_keys=True).encode()).hexdigest()
assert digest=="86de7c71d7b3254749c66ec005e128d51173653e0b5323250358c195e73ddcc6"
ref=m["request_ref"]
row=call("repo_request_get",{"request_ref":ref})
assert row["status"]=="FOUND"
assert row["record"]["status"]=="UNKNOWN"
assert row["record"]["research_subset"]
assert "zzq_no_such" not in str(row)
args={"baseline_request_ref":ref,"failure_class":"NO_HIT","outcome":"UNKNOWN",
      "notes":"SYNTHETIC_ISSUE162_PROTECTED_PREVIEW_ACCEPTANCE"}
first=call("repo_feedback",args)
print("FEEDBACK",first["status"],first["feedback_ref"],flush=True)
assert first["status"]=="RECORDED"
second=call("repo_feedback",args)
assert second=={"status":"UNCHANGED","feedback_ref":first["feedback_ref"]}
read=call("repo_feedback_get",{"feedback_ref":first["feedback_ref"]})
assert read["status"]=="FOUND"
assert read["record"]["notes"]==args["notes"]
assert read["record"]["baseline_request_ref"]==ref
review=call("repo_review",{"limit":20})
assert "SYNTHETIC_ISSUE162" not in str(review)
assert any(x["feedback_ref"]==first["feedback_ref"] for x in review["feedback"])
print(json.dumps({"status":"PASS","calls":count,"request_refs":[s["request_ref"],c["request_ref"],ref],"feedback_ref":first["feedback_ref"],"result_sha256":digest,"synthetic":True},sort_keys=True))
