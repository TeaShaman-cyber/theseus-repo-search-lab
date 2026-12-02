"""Live operator acceptance via real ASGI MCP, no externally listening server.

Uses existing governed workbench Kusto authorization, not a cloud runtime
credential. No journal/telemetry writes and no provider provisioning.
"""
import asyncio
import json
import os
import subprocess
import shutil
import tempfile
import time
from hashlib import sha256
from pathlib import Path

import httpx2 as httpx
from canary import create_app
from federation_tools import Federation
from graph_bundle import GraphBundle, pack_graphs
from probe_turso_group import group_reader, SOURCE, QUERY
from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.kusto_query import KustoClient

CLUSTER = "https://kvc-5fsgaeugakbztnvwjh.northeurope.kusto.windows.net"
DATABASE = "repository_search"


async def replay(service):
    app=create_app(None,federation=service)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",headers={"Accept":"application/json, text/event-stream"}) as client:
            number=0
            async def rpc(method,params):
                nonlocal number
                number+=1
                r=await client.post("/mcp",json={"jsonrpc":"2.0","id":number,"method":method,"params":params})
                r.raise_for_status()
                payload=r.json()
                assert "error" not in payload and payload["id"]==number
                return payload["result"]
            init=await rpc("initialize",{"protocolVersion":"2025-11-25","capabilities":{},
                                         "clientInfo":{"name":"federation-verifier","version":"1"}})
            client.headers["MCP-Protocol-Version"]=init["protocolVersion"]
            tools=await rpc("tools/list",{})
            assert {"repo_search","repo_graph_search"} <= {x["name"] for x in tools["tools"]}
            async def call(name,args):
                started=time.monotonic()
                result=await rpc("tools/call",{"name":name,"arguments":args})
                assert not result.get("isError"), name
                payload=result.get("structuredContent") or json.loads(result["content"][0]["text"])
                return payload, round((time.monotonic()-started)*1000)
            full, elapsed=await call("repo_graph_search",{"query":QUERY,"mode":"evidence","limit":5,"depth":1,"graph_limit":30})
            print(json.dumps({"phase":"all_corpora_graph_search","elapsed_ms":elapsed,
                              "status":full["status"],"searched":full["searched_corpora"],
                              "unavailable":full["unavailable_corpora"],"graph_status":full["graph_status"],
                              "graph_seeds":full["graph_seeds"],"graphs":len(full["graphs"]),
                              "graph_unavailable":full["graph_unavailable"]}),flush=True)
            assert full["searched_corpora"]==46 and full["unavailable_corpora"]==0
            assert full["hits"] and full["graphs"] and not full["graph_unavailable"]
            direct, elapsed=await call("repo_graph_search",{"source_id":SOURCE,"query":QUERY,
                              "mode":"evidence","limit":5,"depth":1,"graph_limit":30})
            env={**os.environ,"REPO_SEARCH_TURSO_ORGANIZATION":"saymondzen",
                 "REPO_SEARCH_TURSO_PLATFORM_URL":"https://turso.int.exe.xyz",
                 "REPO_SEARCH_KUSTO_CLUSTER":CLUSTER,"REPO_SEARCH_KUSTO_DATABASE":DATABASE}
            reference=json.loads(subprocess.check_output(
                ["./tools/repo-search","query","graph-search",QUERY,"--source",SOURCE,
                 "--mode","evidence","--limit","5","--depth","1","--graph-limit","30"],
                env=env,timeout=60))
            assert direct==reference, "canonical CLI result mismatch"
            discovery, discovery_ms = await call("repo_discover",{"source_id":SOURCE,"query":QUERY,
                                                                 "mode":"evidence","context_limit":1})
            reference_discovery=json.loads(subprocess.check_output(
                ["./tools/repo-search","query","discover",QUERY,"--source",SOURCE,
                 "--mode","evidence","--context-limit","1"],env=env,timeout=60))
            assert discovery==reference_discovery, "canonical discovery result mismatch"
            assert discovery["contexts"] and discovery["discovery"]["graph_status"]=="FOUND"
            context=discovery["contexts"][0]
            evidence=context["evidence"]
            assert evidence["complete_within_scope"] and evidence["chunks"]
            assert all(x["reason"]=="TOKEN_BUDGET" for x in evidence["omitted_chunks"])
            print(json.dumps({"phase":"exact_discover_payload_parity","status":"PASS","elapsed_ms":discovery_ms,
                "discovery_status":discovery["status"],"contexts":len(discovery["contexts"]),
                "chunks":len(evidence["chunks"]),"omitted":len(evidence["omitted_chunks"]),
                "sha256":sha256(json.dumps(discovery,sort_keys=True).encode()).hexdigest()}),flush=True)

            print(json.dumps({"phase":"exact_graph_payload_parity","status":"PASS","elapsed_ms":elapsed,
                "graph_status":direct["graph_status"],"nodes":sum(len(g["nodes"]) for g in direct["graphs"]),
                "sha256":sha256(json.dumps(direct,sort_keys=True).encode()).hexdigest()}),flush=True)


def main():
    catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
    reader=group_reader(catalog)
    graph=KustoClient(CLUSTER,DATABASE)
    with tempfile.TemporaryDirectory(prefix="rs-federated-graphs-") as tmp:
        root=Path(tmp)/"graphs"
        manifest=pack_graphs(catalog,Path.home()/".cache/theseus-repo-search",root)
        bundle=GraphBundle(catalog,root)
        for item in catalog.corpora:
            with bundle.open_graph(item) as path:
                assert path.is_file()
        print(json.dumps({"phase":"graph_bundle","graphs":len(manifest["graphs"]),
            "uncompressed_bytes":sum(row["bytes"] for row in manifest["graphs"].values()),
            "packaged_bytes":sum(p.stat().st_size for p in root.iterdir()),
            "native_duckdb_bytes":Path(shutil.which("duckdb")).stat().st_size}),flush=True)
        asyncio.run(replay(Federation(catalog,reader,lambda:graph,graphs=bundle)))


if __name__=="__main__":
    main()
