"""Build on an authorized producer, then run a credential-free stateless ASGI consumer."""
import argparse
import asyncio
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from canary import Bundle, CASES, create_app, prepare
from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.multicorpus import ensure_local_corpus
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.turso_query import query_graph


def reference(root, cache):
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    results = {}
    for source, name in CASES.items():
        state = ensure_local_corpus(catalog, source, repository_root=root, cache_root=cache)
        with closing(sqlite3.connect(state.db_path.as_uri() + "?mode=ro", uri=True)) as conn:
            results[source] = {
                "hits": [asdict(h) for h in search_connection(conn, name, mode="evidence", limit=5)],
                "context": query_graph(conn, "context", name, depth=1, max_edges=50, token_budget=4000),
                "miss": [asdict(h) for h in search_connection(conn, "zzq_no_such_declaration_923", mode="evidence", limit=5)],
            }
    return results


async def run_http(bundle, expected):
    import httpx2 as httpx
    app = create_app(bundle)
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://127.0.0.1:8000", headers=headers) as client:
            async def rpc(method, params, number):
                reply = await client.post("/mcp", json={"jsonrpc": "2.0", "id": number,
                                                      "method": method, "params": params})
                reply.raise_for_status()
                result = reply.json()
                if "error" in result:
                    raise ValueError("RPC rejected: " + method)
                return result["result"]
            init = await rpc("initialize", {"protocolVersion": "2025-11-25",
                "capabilities": {}, "clientInfo": {"name": "portable-canary", "version": "1"}}, 1)
            assert init["serverInfo"]["name"] == "Repo Search prepared-split research canary"
            headers["MCP-Protocol-Version"] = init["protocolVersion"]
            client.headers.update(headers)
            tools = await rpc("tools/list", {}, 2)
            assert {t["name"] for t in tools["tools"]} == {"portable_scope", "portable_search", "portable_context"}
            async def call(name, args):
                result = await rpc("tools/call", {"name": name, "arguments": args}, 3)
                assert not result.get("isError"), name
                if "structuredContent" in result:
                    return result["structuredContent"]
                return json.loads(result["content"][0]["text"])
            assert (await call("portable_scope", {})) == bundle.scope()
            records = {}
            for source, name in CASES.items():
                search = await call("portable_search", {"source": source, "query": name})
                context = await call("portable_context", {"source": source, "declaration": name})
                miss = await call("portable_search", {"source": source, "query": "zzq_no_such_declaration_923"})
                assert search["status"] == "FOUND" and miss["status"] == "UNKNOWN"
                observed = {"hits": search["hits"], "context": context["context"], "miss": miss["hits"]}
                assert observed == expected[source], source
                records[source] = sha256(json.dumps(observed, sort_keys=True).encode()).hexdigest()
            return records


def consume(runtime):
    expected = json.loads((runtime / "expected.json").read_text())
    bundle = Bundle(runtime / "bundle", runtime / "bin/duckdb")
    before = bundle.manifest
    first = asyncio.run(run_http(bundle, expected))
    second = asyncio.run(run_http(Bundle(runtime / "bundle", runtime / "bin/duckdb"), expected))
    assert first == second and Bundle(runtime / "bundle", runtime / "bin/duckdb").manifest == before
    return {"status": "PASS", "scope": bundle.scope(), "transport": "stateless ASGI MCP",
            "exact_parity": 6, "restart_parity": True, "result_sha256": first}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--duckdb", type=Path)
    parser.add_argument("--consume", action="store_true")
    args = parser.parse_args()
    stage = args.stage.resolve()
    if args.consume:
        print(json.dumps(consume(stage), sort_keys=True))
        return
    root = Path.cwd()
    stage.mkdir()
    runtime = stage / "runtime"
    runtime.mkdir()
    cache = stage / "build-cache"
    executable = args.duckdb.resolve()
    prepare(root, cache, runtime / "bundle", executable)
    (runtime / "expected.json").write_text(json.dumps(reference(root, cache), sort_keys=True))
    shutil.copytree(root / "src", runtime / "src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(root / "scripts", runtime / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(Path(__file__).parent, runtime / "canary", ignore=shutil.ignore_patterns("__pycache__"))
    (runtime / "bin").mkdir()
    shutil.copy2(executable, runtime / "bin/duckdb")
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(runtime / "src") + os.pathsep + str(runtime),
           "HOME": str(runtime), "PYTHONDONTWRITEBYTECODE": "1"}
    started = time.monotonic()
    p = subprocess.run([sys.executable, "-B", str(runtime / "canary/replay.py"),
                        "--stage", str(runtime), "--consume"], cwd=runtime, env=env,
                       capture_output=True, check=False, timeout=120)
    if p.returncode:
        raise RuntimeError(p.stderr.decode()[-4000:])
    receipt = json.loads(p.stdout)
    receipt.update({"runtime_bytes": sum(f.stat().st_size for f in runtime.rglob("*") if f.is_file()),
                    "elapsed_ms": round((time.monotonic()-started)*1000),
                    "duckdb_bytes": (runtime / "bin/duckdb").stat().st_size})
    (stage / "receipt.json").write_text(json.dumps(receipt, sort_keys=True, indent=2)+"\n")
    print(json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
