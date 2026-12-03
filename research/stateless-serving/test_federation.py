"""MCP boundary shares CLI federation semantics, never substitutes prepared search."""
import argparse
import unittest
from unittest.mock import Mock, patch
from canary import create_app
from federation_tools import Federation
from theseus_repo_search.accepted_catalog import AcceptedCatalog
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.multicorpus import MultiCorpusResult, UnavailableCorpus

CATALOG = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1","owner/repo",())
RESULT = MultiCorpusResult("a"*64, 1, (UnavailableCorpus("missing","UNAVAILABLE_TURSO_CORPUS","missing"),), ())


class FederationTests(unittest.IsolatedAsyncioTestCase):
    async def call(self, service, tool, args):
        import httpx2 as httpx
        app = create_app(None, federation=service)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                base_url="http://127.0.0.1:8000",headers={"Accept":"application/json, text/event-stream"}) as client:
                r=await client.post("/mcp",json={"jsonrpc":"2.0","id":1,"method":"tools/call",
                    "params":{"name":tool,"arguments":args}})
                r.raise_for_status()
                result=r.json()["result"]
                self.assertFalse(result.get("isError"),tool)
                return result.get("structuredContent") or __import__("json").loads(result["content"][0]["text"])

    async def test_partial_coverage_preserved(self):
        with patch("federation_tools.search_reader_catalog",return_value=RESULT) as search:
            service=Federation(CATALOG,Mock())
            result=await self.call(service,"repo_search",{"query":"fixture","limit":5,"mode":"evidence"})
        self.assertEqual(result["status"],"DEGRADED")
        self.assertEqual(result["searched_corpora"],1)
        self.assertEqual(result["unavailable"][0]["source_id"],"missing")
        self.assertEqual(search.call_args.kwargs["query"],"fixture")

    async def test_graph_no_seed_does_not_acquire_client(self):
        factory=Mock(side_effect=AssertionError("unexpected graph connection"))
        with patch("federation_tools.search_reader_catalog",return_value=RESULT):
            result=await self.call(Federation(CATALOG,Mock(),factory),"repo_graph_search",{"query":"fixture"})
        self.assertEqual(result["graph_status"],"NOT_RUN")
        factory.assert_not_called()

    def test_graph_bounds_before_network(self):
        with patch("federation_tools.search_reader_catalog") as search:
            with self.assertRaises(RepoSearchError):
                Federation(CATALOG,Mock()).query("graph-search","fixture",None,11,"evidence",False,2,30,False)
            search.assert_not_called()

    def test_graph_unavailable_keeps_exact_lexical_hits(self):
        from types import SimpleNamespace
        hit=SimpleNamespace(source_id="fixture",candidate_id="fixture::lean:X",local_rank=1,
                            hit=SimpleNamespace(match_mode="exact"))
        result=MultiCorpusResult("a"*64,1,(),(hit,))
        with patch("federation_tools.search_reader_catalog",return_value=result), \
             patch("theseus_repo_search.cli._multicorpus_payload",return_value={"status":"FOUND","hits":[{"candidate_id":hit.candidate_id}]}):
            output=Federation(CATALOG,Mock()).query("graph-search","fixture",None,5,"evidence",False,2,30,False)
        self.assertEqual(output["status"],"DEGRADED")
        self.assertEqual(output["lexical_status"],"FOUND")
        self.assertEqual(output["graph_status"],"UNAVAILABLE")
        self.assertEqual(output["hits"],[{"candidate_id":hit.candidate_id}])

    def test_federated_journal_trace_is_not_prepared_query(self):
        import sys
        import tempfile
        from pathlib import Path
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"gateway"))
        from adapter import Journal
        from journal_tools import record_query
        from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
        with tempfile.TemporaryDirectory() as tmp:
            journal=Journal(Path(tmp)/"events.sqlite")
            sender=Mock(return_value={"delivery":"ACCEPTED_NOT_VERIFIED"})
            result=record_query(journal,"a"*40,"search",lambda:{"status":"FOUND","hits":[],"searched_corpora":46},
                                sender=sender,runtime="federated-preview")
            row=journal.get("requests",result["request_ref"])
            self.assertEqual(row["runtime"],"federated-preview")
            self.assertNotIn("prepared_query_ns",row)
            self.assertGreaterEqual(row["federated_query_ns"],0)
            spans=ExportTraceServiceRequest.FromString(sender.call_args.args[0]).resource_spans[0].scope_spans[0].spans
            self.assertEqual([x.name for x in spans],["repo_search.request","repo_search.federated_query","repo_search.journal"])

    def test_discovery_uses_existing_context_contract(self):
        from theseus_repo_search.accepted_catalog import accepted_catalog_sha256
        payload={"status":"UNKNOWN","catalog_sha256":accepted_catalog_sha256(CATALOG),"hits":[]}
        with patch("federation_tools.agent_search_payload",return_value=payload):
            result=Federation(CATALOG,Mock()).discover("fixture",None,"evidence",2)
        self.assertEqual(result["schema"],"theseus.repo-search.discovery.v1")
        self.assertEqual(result["status"],"UNKNOWN")
        self.assertEqual(result["contexts"],[])

    def test_unavailable_graph_bundle_is_explicit(self):
        from theseus_repo_search.accepted_catalog import AcceptedCorpus
        item=AcceptedCorpus("sample","tag","asset","receipt","descriptor","a"*64,"b"*64,
                            split_projection_sha256="c"*64)
        catalog=AcceptedCatalog("theseus.repo-search.accepted-catalog.v1","owner/repo",(item,))
        reader=Mock()
        output=Federation(catalog,reader).context("sample","lean:X")
        self.assertEqual(output["status"],"UNAVAILABLE")
        self.assertEqual(output["code"],"UNAVAILABLE_LOCAL_GRAPH")
        reader.assert_not_called()

    async def test_optional_coverage_reaches_reader(self):
        from dataclasses import replace
        result = replace(RESULT, ranking="coverage", candidate_limit_per_corpus=20)
        with patch("federation_tools.search_reader_catalog", return_value=result) as search:
            payload = await self.call(Federation(CATALOG, Mock()), "repo_search",
                                      {"query": "monotone LipschitzWith", "limit": 5, "ranking": "coverage"})
        self.assertEqual(search.call_args.kwargs["ranking"], "coverage")
        self.assertEqual(payload["ranking"]["candidate_limit_per_corpus"], 20)
        self.assertEqual(payload["status"], "DEGRADED")
