"""Actual MCP transport and graph bridge on the disposable hosted service."""
from __future__ import annotations

import json
import math
import os
import sqlite3
from argparse import Namespace
from contextlib import closing, contextmanager
from dataclasses import replace
from unittest.mock import patch
from urllib.parse import quote

import httpx2 as httpx
from canary import create_app
from federation_tools import Federation, graph_unconfigured
from layerbase_intake import create_graph, verify
from pg_reader.federated_reader import PostgresFederatedReader
from remote_frontier import RemoteGraphConnection

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.cli import _turso_graph_payload, agent_search_payload
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.helper_discovery import (
    CONTEXT_DEPTH,
    CONTEXT_MAX_EDGES,
    CONTEXT_TOKEN_BUDGET,
)
from theseus_repo_search.multicorpus import ensure_local_corpus
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.turso_query import query_graph, search_bound_catalog


def compare(expected, actual, key=""):
    """Exact JSON values except the established BM25 numerical tolerance."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        if expected.keys() != actual.keys():
            raise AssertionError(f"payload keys differ at {key}")
        for name in expected:
            compare(expected[name], actual[name], name)
    elif isinstance(expected, (list, tuple)) and isinstance(actual, (list, tuple)):
        if len(expected) != len(actual):
            raise AssertionError(f"payload length differs at {key}")
        for a, b in zip(expected, actual, strict=True):
            compare(a, b, key)
    elif key == "score" and isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if not math.isclose(expected, actual, abs_tol=1e-13, rel_tol=1e-12):
            raise AssertionError("score differs")
    elif expected != actual:
        raise AssertionError(f"payload value differs at {key}")


async def verify_mcp(root, work, item, identity, connect):
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    full = ensure_local_corpus(catalog, item.source_id, repository_root=root,
                              cache_root=work / "cache").db_path
    files = [work / "split/nodes.csv", work / "split/edges.csv"]
    # Reuse actual Layerbase compact graph intake/reader shape on the Actions
    # service, not a mock and not the live Layerbase database.
    with connect() as conn, conn.transaction():
        create_graph(conn, item, files)
        graph_counts = verify(conn, item, files)
    with connect() as conn:
        if verify(conn, item, files) != graph_counts:
            raise AssertionError("graph readback differs after commit")

    @contextmanager
    def open_graph(selected, reader):
        with connect() as graph, graph.transaction():
            graph.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            yield RemoteGraphConnection(reader, selected, lambda statement, params:
                                        graph.execute(statement, params).fetchall(),
                                        graph_backend="actions-postgres-graph-fixture")

    reader = PostgresFederatedReader(catalog, {item.source_id: identity}, lambda _: connect())

    def unavailable_legacy(_):
        raise AssertionError("unexpected legacy lexical fallback")

    service = Federation(catalog, unavailable_legacy, graph_connection=open_graph,
                         catalog_search=reader.search_catalog, search_connection_factory=reader.open,
                         lexical_backend="postgres")

    def local_search(selected, *, query, limit, mode):
        if selected != item:
            raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "accepted generation not configured")
        with closing(sqlite3.connect(full.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            return search_connection(conn, query, limit=limit, mode=mode)

    def oracle(query, source_id, operation, limit, grouped=False, ranking="local-rank"):
        args = Namespace(operation=operation, query=query, source_id=source_id, limit=limit,
                         mode="evidence" if ranking == "local-rank" else "discovery",
                         grouped=grouped, depth=2, graph_limit=30, reverse=False, ranking=ranking)
        return agent_search_payload(args, catalog,
                                    search_catalog=lambda c, **kw: search_bound_catalog(
                                        c, local_search, route="fixture-oracle", **kw),
                                    graph_client=graph_unconfigured, lexical_backend="postgres")

    with closing(sqlite3.connect(full.resolve().as_uri() + "?mode=ro", uri=True)) as local:
        # Select a real exact declaration with nonempty context and graph edges.
        for (target,) in local.execute("SELECT id FROM nodes ORDER BY id"):
            expected_context = query_graph(local, "context", target, depth=CONTEXT_DEPTH,
                                           max_edges=CONTEXT_MAX_EDGES,
                                           token_budget=CONTEXT_TOKEN_BUDGET)
            if not isinstance(expected_context, dict):
                raise TypeError("context oracle returned unexpected type")
            if expected_context["chunks"] and expected_context["graph_edges"]:
                break
        else:
            raise AssertionError("no nonempty graph-context witness")
        expected_context = _turso_graph_payload(expected_context, local, item, catalog)
        expected_context["graph_backend"] = "actions-postgres-graph-fixture"

    app = create_app(None, federation=service)
    calls = 0
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                          base_url="http://127.0.0.1:8000",
                          headers={"Accept": "application/json, text/event-stream"}) as client,
    ):
        async def call(tool, args):
            nonlocal calls
            calls += 1
            response = await client.post("/mcp", json={"jsonrpc": "2.0", "id": calls,
                                                      "method": "tools/call",
                                                      "params": {"name": tool, "arguments": args}})
            response.raise_for_status()
            result = response.json()["result"]
            if result.get("isError"):
                raise AssertionError(f"MCP tool failed: {tool}")
            return result.get("structuredContent") or json.loads(result["content"][0]["text"])

        for query, source_id, grouped, ranking in (
            (target, item.source_id, False, "local-rank"),
            ("readBytesLE", item.source_id, False, "local-rank"),
            ("zzzz_no_hit_401", item.source_id, False, "local-rank"),
            (target, None, False, "local-rank"),
            ("readBytesLE", item.source_id, True, "local-rank"),
            ("readBytesLE memory", item.source_id, False, "coverage"),
        ):
            args = {"query": query, "limit": 5, "grouped": grouped, "ranking": ranking,
                    "mode": "evidence" if ranking == "local-rank" else "discovery"}
            if source_id is not None:
                args["source_id"] = source_id
            observed = await call("repo_search", args)
            compare(oracle(query, source_id, "search", 5, grouped, ranking), observed)
            if source_id is None and (
                observed["status"] != "DEGRADED" or observed["searched_corpora"] != 1
                or observed["unavailable_corpora"] != len(catalog.corpora)-1
            ):
                raise AssertionError("partial coverage not explicit")
        context = await call("repo_context", {"source_id": item.source_id, "declaration": target})
        compare(expected_context, context)
        graph = await call("repo_graph_search", {"query": target, "source_id": item.source_id,
                                                "limit": 5, "mode": "evidence"})
        compare(oracle(target, item.source_id, "graph-search", 5), graph)
        if graph["graph_status"] != "UNAVAILABLE" or not graph["hits"]:
            raise AssertionError("graph failure did not preserve lexical hits")
    return {"calls": calls, "catalog_corpora": len(catalog.corpora), "searched": 1,
            "unavailable": len(catalog.corpora)-1, "graph_nodes": graph_counts[0],
            "graph_edges": graph_counts[1], "context_chunks": len(context["chunks"]),
            "context_edges": len(context["graph_edges"]), "parity": True,
            "graph_unavailable_preserved": True}


async def verify_data_transition(root, first_item, connect, publish_second, *, second_connect=None):
    """Same ASGI app and config across an actual transactional data addition."""
    from runtime_federation import request_federation
    from runtime_postgres import discovered_reader, discovered_shard_reader

    accepted = load_accepted_catalog(root / "producer/accepted-corpora.json")
    second = next(i for i in accepted.corpora if i.source_id == "theseus-digamma")
    initial = replace(accepted, corpora=(first_item,))
    expanded = replace(accepted, corpora=(first_item, second))
    active = [initial]
    snapshots = []
    env = {"REPO_SEARCH_GRAPH_BACKEND": "layerbase",
           "REPO_SEARCH_LEXICAL_BACKEND": "postgres",
           "REPO_SEARCH_POSTGRES_READ_DSN":
               "postgresql://fixture:" + quote(os.environ["PGPASSWORD"], safe="")
               + "@ep-fixture.neon.tech/repo_search"}

    def restricted_connection(factory):
        @contextmanager
        def restricted(_):
            with factory() as conn:
                conn.execute("SET ROLE repo_search_reader")
                yield conn
        return restricted

    restricted = restricted_connection(connect)
    if second_connect is not None:
        env["REPO_SEARCH_POSTGRES_READ_DSN_02"] = env["REPO_SEARCH_POSTGRES_READ_DSN"].replace(
            "@ep-fixture.", "@ep-fixture-second.")
        second_reader = restricted_connection(second_connect)
        builder = "runtime_postgres.build_shard_reader"
        def make_reader(catalog, _):
            return discovered_shard_reader(catalog, (restricted, second_reader))
    else:
        builder = "runtime_postgres.build_reader"
        def make_reader(catalog, _):
            return discovered_reader(catalog, restricted)

    async def app(scope, receive, send):
        federation = request_federation(None, env, ())
        snapshots.append(federation)
        server = create_app(None, federation=federation)
        async with server.router.lifespan_context(server):
            await server(scope, receive, send)

    async def search(client, number, query, source_id=None):
        args = {"query": query, "mode": "evidence", "limit": 5}
        if source_id is not None:
            args["source_id"] = source_id
        response = await client.post("/mcp", json={"jsonrpc": "2.0", "id": number,
            "method": "tools/call", "params": {"name": "repo_search", "arguments": args}})
        response.raise_for_status()
        result = response.json()["result"]
        if result.get("isError"):
            raise AssertionError("MCP transition failed")
        return result.get("structuredContent") or json.loads(result["content"][0]["text"])

    with (patch("runtime_federation.load_catalog", side_effect=lambda: active[0]),
          patch("runtime_federation.layerbase_connection", return_value=None),
          patch(builder, side_effect=make_reader)):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000",
            headers={"Accept": "application/json, text/event-stream"},
        ) as client:
            before = await search(client, 1, "readBytesLE", first_item.source_id)
            if before["status"] != "FOUND" or before["searched_corpora"] != 1:
                raise AssertionError("initial generation not discovered")
            active[0] = expanded
            pending = await search(client, 2, "readBytesLE")
            if pending["status"] != "DEGRADED" or pending["searched_corpora"] != 1 or pending["unavailable_corpora"] != 1:
                raise AssertionError("unpublished generation not explicitly unavailable")
            publish_second(second)
            after = await search(client, 3, "lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero")
            if (after["status"] != "FOUND" or after["searched_corpora"] != 2
                    or after["unavailable_corpora"] != 0
                    or not any(hit["source_id"] == second.source_id for hit in after["hits"])):
                raise AssertionError("published generation not discovered")
            frozen = snapshots[1].query("search", "readBytesLE", None, 5,
                                        "evidence", False, 2, 30, False)
            if frozen["searched_corpora"] != 1 or frozen["unavailable_corpora"] != 1:
                raise AssertionError("in-flight request routing changed")
    return {"same_app": True, "before": 1, "pending_unavailable": 1,
            "after": 2, "frozen_snapshot": True}
