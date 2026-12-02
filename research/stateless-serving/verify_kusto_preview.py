"""One synthetic hosted graph acceptance; creates a request receipt, not feedback."""
import argparse
import hashlib
import json
import os
import subprocess
import time
import urllib.request

from runtime_kusto import CLUSTER, DATABASE

URL = "https://theseus-repo-search-preview-1b5jmrc0k-semyon-s-nakama.vercel.app/mcp"
REVISION = "a9d891e74035feecccd893f54d893a1005c1e32c"
QUERY = "lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero"
SOURCE = "theseus-digamma"
HEADERS = {"Accept": "application/json, text/event-stream",
           "Content-Type": "application/json"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="search all 46 accepted corpora")
    options = parser.parse_args()
    headers = {**HEADERS, "x-vercel-trusted-oidc-idp-token": os.environ["VERCEL_OIDC_TOKEN"]}
    opener = urllib.request.build_opener(NoRedirect())
    count = 0

    def rpc(method, params):
        nonlocal count
        count += 1
        request = urllib.request.Request(URL, method="POST", headers=headers,
            data=json.dumps({"jsonrpc":"2.0","id":count,"method":method,"params":params}).encode())
        started = time.monotonic()
        with opener.open(request,timeout=35) as response:
            payload = json.loads(response.read(2*1024*1024))
            print("RPC", method, response.status, round((time.monotonic()-started)*1000), flush=True)
        if payload.get("id") != count or "error" in payload:
            raise SystemExit("RPC_FAILED")
        return payload["result"]

    def call(name, args):
        result = rpc("tools/call", {"name":name,"arguments":args})
        if result.get("isError"):
            raise SystemExit("TOOL_FAILED")
        return result.get("structuredContent") or json.loads(result["content"][0]["text"])

    init = rpc("initialize", {"protocolVersion":"2025-11-25","capabilities":{},
        "clientInfo":{"name":"preview-kusto-verifier","version":"1"}})
    headers["MCP-Protocol-Version"] = init["protocolVersion"]
    args = {"source_id":SOURCE,"query":QUERY,"mode":"evidence","limit":5,"depth":1,"graph_limit":30}
    if options.full:
        del args["source_id"]
    graph = call("repo_graph_search", args)
    print(json.dumps({k:graph.get(k) for k in ("status","graph_status","lexical_status",
        "searched_corpora","unavailable_corpora","graph_unavailable","request_ref","journal_status","trace_id","telemetry_status")}),flush=True)
    if graph.get("graph_status") != "FOUND" or not graph.get("graphs") or graph.get("graph_unavailable"):
        raise SystemExit("HOSTED_GRAPH_NOT_QUALIFIED")
    if graph.get("searched_corpora") != (46 if options.full else 1) or graph.get("unavailable_corpora") != 0:
        raise SystemExit("HOSTED_COVERAGE_NOT_QUALIFIED")
    if graph.get("journal_status") != "RECORDED":
        raise SystemExit("JOURNAL_NOT_QUALIFIED")
    ref = call("repo_request_get", {"request_ref":graph["request_ref"]})["record"]
    if ref["cli_revision"] != REVISION or ref["trace_id"] != graph["trace_id"]:
        raise SystemExit("RECEIPT_MISMATCH")
    env = {**os.environ,"REPO_SEARCH_TURSO_ORGANIZATION":"saymondzen",
           "REPO_SEARCH_TURSO_PLATFORM_URL":"https://turso.int.exe.xyz",
           "REPO_SEARCH_KUSTO_CLUSTER":CLUSTER,"REPO_SEARCH_KUSTO_DATABASE":DATABASE}
    env.pop("VERCEL_OIDC_TOKEN", None)
    command = ["./tools/repo-search","query","graph-search",QUERY,"--mode","evidence",
               "--limit","5","--depth","1","--graph-limit","30"]
    if not options.full:
        command.extend(["--source", SOURCE])
    reference = json.loads(subprocess.check_output(command,env=env,timeout=60))
    actual = {k:v for k,v in graph.items() if k not in
              ("request_ref","journal_status","trace_id","telemetry_status")}
    if actual != reference:
        raise SystemExit("HOSTED_GRAPH_PARITY_MISMATCH")
    print(json.dumps({"status":"VERIFIED","revision":ref["cli_revision"],
        "nodes":sum(len(g["nodes"]) for g in graph["graphs"]),
        "sha256":hashlib.sha256(json.dumps(actual,sort_keys=True).encode()).hexdigest()}),flush=True)


if __name__ == "__main__":
    main()
