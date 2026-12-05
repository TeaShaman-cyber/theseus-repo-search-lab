"""Historical write-bearing synthetic acceptance; exact Preview and bounded token, not a health probe."""
import json
import re

from preview_rpc import PreviewRPC

URL = 'https://theseus-repo-search-preview-p6u34r1h3-semyon-s-nakama.vercel.app/mcp'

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

    g=call("repo_graph_search",{"source_id":"theseus-digamma","query":query,"mode":"evidence","limit":5})
    assert g["status"]=="DEGRADED"
    assert g["lexical_status"]=="FOUND"
    assert g["graph_status"]=="UNAVAILABLE"
    assert g["hits"]
    assert g["telemetry_status"]=="ACCEPTED_NOT_VERIFIED"
    r=call("repo_request_get",{"request_ref":g["request_ref"]})["record"]
    assert r["trace_id"]==g["trace_id"]
    assert r["runtime"]=="federated-preview"
    assert r["status"]=="DEGRADED"
    print(json.dumps({"status":"PASS","revision":r["cli_revision"],**record(g)}),flush=True)


def main():
    verify(PreviewRPC.from_environment(URL))


if __name__ == "__main__":
    main()
