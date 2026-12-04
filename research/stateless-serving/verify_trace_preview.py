"""One bounded public corpus query; verify durable correlation, not ingestion."""
import json
import re

from preview_rpc import PreviewRPC

URL = 'https://theseus-repo-search-preview-8bhr25zrf-semyon-s-nakama.vercel.app/mcp'

def verify(client):
    client.initialize('preview-trace-verifier')
    call = client.call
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


def main():
    verify(PreviewRPC.from_environment(URL))


if __name__ == "__main__":
    main()
