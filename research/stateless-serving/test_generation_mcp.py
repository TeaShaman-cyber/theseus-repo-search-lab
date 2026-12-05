"""One fixed MCP HTTP entrypoint, two synthetic catalog generations."""
import json
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import httpx2 as httpx
from canary import create_app
from graph_bundle import pack_graphs
from runtime_federation import configured_generation, request_federation
from test_graph_bundle import CATALOG, DATA, ITEM

from tests import test_retrieval
from theseus_repo_search.accepted_catalog import accepted_catalog_sha256
from theseus_repo_search.split_projection import PROFILE
from theseus_repo_search.split_turso import split_database_name


class GenerationMCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_same_http_entrypoint_observes_new_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            second = replace(ITEM, source_id="second", release_tag="second",
                             artifact_identity="d" * 64, split_projection_sha256="e" * 64)
            new_catalog = replace(CATALOG, corpora=(ITEM, second))
            paths = {}
            graph = root / "fixture.duckdb"
            graph.write_bytes(DATA)
            with patch("graph_bundle._check_cache", return_value=graph):
                manifests = [
                    pack_graphs(CATALOG, root, root / "generation-one"),
                    pack_graphs(new_catalog, root, root / "generation-two"),
                ]
            for item in new_catalog.corpora:
                directory = root / item.source_id
                directory.mkdir()
                db, _ = test_retrieval.RetrievalTests().build_db(directory)
                with sqlite3.connect(db) as conn:
                    conn.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", [
                        ("artifact_identity", item.artifact_identity),
                        ("projection_profile", PROFILE),
                        ("split_projection_sha256", item.split_projection_sha256),
                    ])
                paths[split_database_name(item) + "-saymondzen.aws-eu-central-1.turso.io"] = db

            def query_rows(_reader, hostname, _token, sql, parameters=()):
                with sqlite3.connect(paths[hostname].as_uri() + "?mode=ro", uri=True) as conn:
                    return conn.execute(sql, parameters).fetchall()

            def open_blob(digest):
                return (root / "generation-two" / (digest + ".gz")).open("rb")

            env = {"REPO_SEARCH_TURSO_READ_TOKEN": "synthetic"}
            active = [CATALOG, manifests[0]]
            snapshots = []

            async def app(scope, receive, send):
                catalog, manifest = active
                base = configured_generation(catalog, manifest, open_blob, env, "duckdb")
                snapshots.append(base)
                server = create_app(None, federation=request_federation(base, env, ()))
                async with server.router.lifespan_context(server):
                    await server(scope, receive, send)

            with patch("theseus_repo_search.turso_group_reader.TursoGroupReader.query_rows", query_rows):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app),
                    base_url="http://127.0.0.1:8000",
                    headers={"Accept": "application/json, text/event-stream"},
                ) as client:
                    async def search(number):
                        response = await client.post("/mcp", json={
                            "jsonrpc": "2.0", "id": number, "method": "tools/call",
                            "params": {"name": "repo_search", "arguments": {
                                "query": "moment", "mode": "evidence", "limit": 5,
                            }},
                        })
                        response.raise_for_status()
                        result = response.json()["result"]
                        self.assertFalse(result.get("isError"), result)
                        return result.get("structuredContent") or json.loads(result["content"][0]["text"])

                    before = await search(1)
                    active[:] = [new_catalog, manifests[1]]
                    after = await search(2)

            self.assertEqual(before["catalog_sha256"], accepted_catalog_sha256(CATALOG))
            self.assertEqual(before["searched_corpora"], 1)
            self.assertEqual(after["catalog_sha256"], accepted_catalog_sha256(new_catalog))
            self.assertEqual(after["searched_corpora"], 2)
            self.assertEqual(after["unavailable_corpora"], 0)
            self.assertEqual({hit["source_id"] for hit in after["hits"]}, {ITEM.source_id, second.source_id})
            self.assertEqual(snapshots[0].catalog, CATALOG)
            self.assertEqual(snapshots[1].catalog, new_catalog)
