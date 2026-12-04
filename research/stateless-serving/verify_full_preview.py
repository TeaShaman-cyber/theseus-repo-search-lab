"""Historical write-bearing synthetic acceptance; exact Preview and bounded token, not a health probe."""
import json
import re

from preview_rpc import PreviewRPC

URL = 'https://theseus-repo-search-preview-p2zouisxl-semyon-s-nakama.vercel.app/mcp'

def verify(client):
    client.initialize('preview-trace-verifier')
    call = client.call
    tools=client.rpc("tools/list",{})
    assert {"repo_search","repo_graph_search","repo_discover","repo_context","repo_request_get"} <= {x["name"] for x in tools["tools"]}
    def record(payload):
        assert payload["journal_status"]=="RECORDED"
        assert re.fullmatch("[0-9a-f]{32}",payload["trace_id"])
        return {k:payload[k] for k in ("request_ref","trace_id","telemetry_status")}
    query="lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero"
    s=call("repo_search",{"query":query,"mode":"evidence","limit":5})
    assert s["status"]=="FOUND"
    assert s["searched_corpora"]==46
    assert s["unavailable_corpora"]==0
    assert s["hits"]
    print(json.dumps({"phase":"full_lexical","searched":s["searched_corpora"],"hits":len(s["hits"]),**record(s)}),flush=True)
    c=call("repo_context",{"source_id":"annals-challenge-marton","declaration":"lean:ConjectureOfMarton.theorem_1_2"})
    assert c["status"] in ("FOUND","DEGRADED")
    assert c["chunks"]
    assert c["source_id"]=="annals-challenge-marton"
    print(json.dumps({"phase":"non_canary_graph_context","status":c["status"],"chunks":len(c["chunks"]),**record(c)}),flush=True)
    g=call("repo_graph_search",{"source_id":"theseus-digamma","query":query,"mode":"evidence","limit":5})
    assert g["status"]=="DEGRADED"
    assert g["lexical_status"]=="FOUND"
    assert g["graph_status"]=="UNAVAILABLE"
    assert g["hits"]
    print(json.dumps({"phase":"explicit_kusto_unconfigured","status":g["status"],"graph_status":g["graph_status"],**record(g)}),flush=True)
    r=call("repo_request_get",{"request_ref":s["request_ref"]})["record"]
    assert r["trace_id"]==s["trace_id"]
    assert r["runtime"]=="federated-preview"
    assert r["searched_corpora"]==46
    print(json.dumps({"status":"PASS","revision":r["cli_revision"],"federated_query_ns":r["federated_query_ns"],"request_ref":s["request_ref"],"trace_id":s["trace_id"]}),flush=True)


def main():
    verify(PreviewRPC.from_environment(URL))


if __name__ == "__main__":
    main()
