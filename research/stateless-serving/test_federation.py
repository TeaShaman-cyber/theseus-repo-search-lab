"""MCP boundary shares CLI federation semantics, never substitutes prepared search."""
import unittest
from unittest.mock import MagicMock, Mock, patch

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
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1:8000', headers={'Accept': 'application/json, text/event-stream'}) as client,
        ):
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

    async def test_injected_catalog_search_preserves_partial_coverage_and_backend(self):
        reader = Mock(side_effect=AssertionError("legacy reader must not run"))
        search = Mock(return_value=RESULT)
        service = Federation(CATALOG, reader, catalog_search=search, lexical_backend="postgres")
        result = await self.call(service, "repo_search", {"query": "fixture", "mode": "evidence"})
        self.assertEqual(result["backend"], "postgres")
        self.assertEqual(result["status"], "DEGRADED")
        self.assertEqual(result["searched_corpora"], 1)
        self.assertEqual(result["unavailable"][0]["source_id"], "missing")
        reader.assert_not_called()

    async def test_graph_no_seed_does_not_acquire_client(self):
        factory=Mock(side_effect=AssertionError("unexpected graph connection"))
        with patch("federation_tools.search_reader_catalog",return_value=RESULT):
            result=await self.call(Federation(CATALOG,Mock(),factory),"repo_graph_search",{"query":"fixture"})
        self.assertEqual(result["graph_status"],"NOT_RUN")
        factory.assert_not_called()

    async def test_graph_only_reach_uses_accepted_artifact_without_lexical_reader(self):
        from theseus_repo_search.accepted_catalog import (
            AcceptedCorpus,
            accepted_catalog_sha256,
        )
        item = AcceptedCorpus("sample","tag","asset","receipt","descriptor","a"*64,"b"*64,
                              split_projection_sha256="c"*64)
        catalog = AcceptedCatalog(CATALOG.schema, "owner/repo", (item,))
        client = Mock()
        ready = [item.artifact_identity,"revision","internal_only",3,2,'["Sample"]',
                 "git","null",True,"lean-dep-viz"]
        client.query.side_effect = [[ready],[[3,2]],[[1]],[["lean:B",1],["lean:C",2]]]
        lexical = Mock(side_effect=AssertionError("lexical reader must not run"))
        service = Federation(catalog,lexical,Mock(return_value=client),catalog_search=lexical,
                             search_connection_factory=lexical,lexical_backend="postgres")
        result = await self.call(service,"repo_reach",{"source_id":"sample","declaration":"lean:A",
                                                      "depth":2,"limit":1,"reverse":True})
        self.assertEqual(result["status"],"DEGRADED")
        self.assertEqual(result["graph_status"],"DEGRADED")
        self.assertEqual(result["lexical_status"],"NOT_RUN")
        self.assertEqual(result["catalog_sha256"],accepted_catalog_sha256(catalog))
        self.assertEqual(result["artifact_identity"],item.artifact_identity)
        self.assertEqual(result["nodes"],[{"id":"lean:B","depth":1}])
        self.assertFalse(result["complete_within_scope"])
        self.assertEqual(result["direction"],"reverse")
        self.assertNotIn("chunks",result)
        self.assertNotIn("hits",result)
        lexical.assert_not_called()
        self.assertEqual(client.query.call_count,4)

    def test_graph_only_reach_rejects_bad_scope_and_bounds_before_auth(self):
        from theseus_repo_search.accepted_catalog import AcceptedCorpus
        item = AcceptedCorpus("sample","tag","asset","receipt","descriptor","a"*64,"b"*64)
        catalog = AcceptedCatalog(CATALOG.schema,"owner/repo",(item,))
        graph = Mock()
        service = Federation(catalog,Mock(),graph)
        for source, root, depth, limit, reverse, code in (
                ("missing","lean:A",1,10,False,"BLOCKED_ACCEPTED_CATALOG"),
                ("sample","A",1,10,False,"BLOCKED_QUERY_BOUNDS"),
                ("sample","lean:",1,10,False,"BLOCKED_QUERY_BOUNDS"),
                ("sample","lean:A",0,10,False,"BLOCKED_QUERY_BOUNDS"),
                ("sample","lean:A",1,501,False,"BLOCKED_QUERY_BOUNDS"),
                ("sample","lean:A",True,10,False,"BLOCKED_QUERY_BOUNDS"),
                ("sample","lean:A",1,10,1,"BLOCKED_QUERY_BOUNDS")):
            with self.subTest(root=root,depth=depth,limit=limit):
                result=service.reach(source,root,depth,limit,reverse)
                self.assertEqual(result["code"],code)
        graph.assert_not_called()

    def test_graph_only_auth_failure_has_graph_omission_not_lexical_failure(self):
        from theseus_repo_search.accepted_catalog import AcceptedCorpus
        item=AcceptedCorpus("sample","tag","asset","receipt","descriptor","a"*64,"b"*64)
        catalog=AcceptedCatalog(CATALOG.schema,"owner/repo",(item,))
        graph=Mock(side_effect=RepoSearchError("UNAVAILABLE_KUSTO_AUTH","not configured"))
        lexical=Mock()
        result=Federation(catalog,lexical,graph).reach("sample","lean:A",1,5,False)
        self.assertEqual(result["status"],"UNAVAILABLE")
        self.assertEqual(result["graph_status"],"UNAVAILABLE")
        self.assertEqual(result["lexical_status"],"NOT_RUN")
        self.assertEqual(result["graph_unavailable"],[{"source_id":"sample","code":"UNAVAILABLE_KUSTO_AUTH"}])
        self.assertEqual(result["artifact_identity"],item.artifact_identity)
        lexical.assert_not_called()

    def test_reach_journal_distinguishes_graph_failure_and_no_lexical_read(self):
        import sys
        import tempfile
        from pathlib import Path

        from theseus_repo_search.accepted_catalog import (
            AcceptedCorpus,
            accepted_catalog_sha256,
        )
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"gateway"))
        from adapter import Journal
        from journal_tools import record_query

        item = AcceptedCorpus("sample","tag","asset","receipt","descriptor","a"*64,"b"*64)
        catalog = AcceptedCatalog(CATALOG.schema,"owner/repo",(item,))
        client = Mock()
        ready = [item.artifact_identity,"revision","internal_only",3,2,'["Sample"]',
                 "git","null",True,"lean-dep-viz"]
        client.query.side_effect = [[ready],[[3,2]],[[0]]]
        lexical = Mock(side_effect=AssertionError("lexical reader must not run"))
        service = Federation(catalog,lexical,Mock(return_value=client),catalog_search=lexical)
        sender = Mock(return_value={"delivery":"ACCEPTED_NOT_VERIFIED"})
        with tempfile.TemporaryDirectory() as tmp:
            journal=Journal(Path(tmp)/"events.sqlite")
            missing=record_query(journal,"a"*40,"reach",service.reach,"sample","lean:A",1,5,False,
                                 sender=sender,runtime="federated-preview")
            self.assertEqual(missing["status"],"UNKNOWN")
            self.assertFalse(missing["found"])
            self.assertFalse(missing["complete_within_scope"])
            self.assertEqual(missing["journal_status"],"RECORDED")
            self.assertEqual(missing["telemetry_status"],"ACCEPTED_NOT_VERIFIED")
            row=journal.get("requests",missing["request_ref"])
            self.assertEqual(row["operation"],"reach")
            self.assertEqual(row["catalog_sha256"],accepted_catalog_sha256(catalog))
            self.assertEqual(row["artifact_identity"],item.artifact_identity)
            self.assertEqual(row["lexical_status"],"NOT_RUN")
            self.assertEqual(row["graph_status"],"UNKNOWN")
            self.assertNotIn("postgres_observations",row)
            client.query.side_effect = RepoSearchError("UNAVAILABLE_KUSTO_QUERY","graph unavailable")
            failed=record_query(journal,"a"*40,"reach",service.reach,"sample","lean:A",1,5,False,
                                sender=sender,runtime="federated-preview")
            row=journal.get("requests",failed["request_ref"])
            self.assertEqual(row["graph_failures"],[{"source_id":"sample","code":"UNAVAILABLE_KUSTO_QUERY"}])
            self.assertEqual(row["lexical_failures"],[])
            self.assertEqual(row["lexical_status"],"NOT_RUN")
            self.assertEqual(row["graph_status"],"UNAVAILABLE")
            self.assertNotIn("postgres_observations",row)
        self.assertEqual(sender.call_count,2)
        lexical.assert_not_called()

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
        from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
            ExportTraceServiceRequest,
        )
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

    async def test_structural_tool_routes_exact_inputs(self):
        service = Federation(CATALOG,Mock())
        with patch.object(service,"structural_evidence",create=True,return_value={"status":"FOUND"}) as helper:
            result = await self.call(service,"repo_structural_evidence",{
                "source_id":"fixture","target":"lean:T","candidates":["lean:A"],
                "operation":"rank"})
        self.assertEqual(result["status"],"FOUND")
        helper.assert_called_once_with("fixture","lean:T",["lean:A"],"rank",2,100,2000,32768,"edges","greedy")

    def test_structural_bounds_before_any_reader(self):
        reader=Mock()
        graphs=Mock()
        service=Federation(CATALOG,reader,graphs=graphs)
        for target,candidates,operation,depth,max_edges,token_budget,max_bytes,objective,algorithm in (
            ("T",["lean:A"],"rank",2,100,2000,32768,"edges","greedy"),
            ("lean:T",["lean:A","lean:A"],"rank",2,100,2000,32768,"edges","greedy"),
            ("lean:T",["lean:A"],"rank",6,100,2000,32768,"edges","greedy"),
            ("lean:T",["lean:A"],"other",2,100,2000,32768,"edges","greedy"),
            ("lean:T",[f"lean:X{i}" for i in range(13)],"select",2,100,2000,32768,"edges","exact"),
            ("lean:T",["lean:A"],"packet",2,100,2000,262145,"edges","greedy"),
        ):
            result=service.structural_evidence("fixture",target,candidates,operation,depth,max_edges,
                                             token_budget,max_bytes,objective,algorithm)
            self.assertEqual(result["code"],"BLOCKED_QUERY_BOUNDS")
        reader.assert_not_called()
        graphs.open_graph.assert_not_called()

    def test_structural_modes_use_same_verified_connection_and_preserve_paths(self):
        from tests.test_helper_graph_ranking import GraphRankingTests
        from theseus_repo_search.helper_evidence_packet import (
            assemble_packet,
            expand_packet,
        )
        from theseus_repo_search.helper_evidence_selection import select_evidence
        from theseus_repo_search.helper_graph_ranking import rank_branches
        fixture=GraphRankingTests()
        fixture.setUp()
        catalog,item=fixture.catalog,fixture.item
        context={**{k:fixture.graph[k] for k in ("source_id","artifact_identity","split_projection_sha256",
                    "catalog_sha256","source_revision","scope_root_modules","dependency_boundary","evidence_boundary")},
                    "target_id":"lean:T","status":"FOUND","estimated_tokens":1,
                    "chunks":[{"declaration_id":"lean:T","text":"True"}],"graph_edges":[]}
        expected_rank=rank_branches(catalog,item.source_id,"lean:T",fixture.candidates,fixture.graph,depth=3,max_edges=20)
        graphs=MagicMock()
        service=Federation(catalog,Mock(),graphs=graphs)
        for operation,expected in (
            ("rank",expected_rank),
            ("packet",assemble_packet(expected_rank,context,source_token_budget=100,max_bytes=32768)),
            ("select",select_evidence(expected_rank,context,objective="edges",algorithm="exact",
                                    source_token_budget=100,max_bytes=32768)),
        ):
            with self.subTest(operation=operation), patch("federation_tools.verify_corpus_connection") as verify, patch("federation_tools.SplitGraphConnection"), patch("federation_tools.query_graph",side_effect=[fixture.graph,context]) as query, patch("federation_tools._turso_graph_payload",side_effect=lambda result,*args:result):
                actual=service.structural_evidence(item.source_id,"lean:T",fixture.candidates,operation,3,20,100,32768,"edges","exact")
                self.assertEqual(actual,expected)
                verify.assert_called_once()
                self.assertEqual(query.call_count,1 if operation=="rank" else 2)
                self.assertEqual(query.call_args_list[0].args[1:3],("rdeps","lean:T"))
                if operation!="rank":
                    self.assertIs(query.call_args_list[0].args[0],query.call_args_list[1].args[0])
                    packet=actual if operation=="packet" else actual["packet"]
                    self.assertEqual(expand_packet(packet)[1],context)

    def test_structural_packet_journal_keeps_identity_without_raw_source(self):
        import tempfile
        from pathlib import Path

        from adapter import Journal
        from journal_tools import record_query
        with tempfile.TemporaryDirectory() as d:
            journal=Journal(Path(d)/"events.sqlite")
            result=record_query(journal,"a"*40,"structural-evidence",lambda:{
                "status":"FOUND","packet":{"shared":{"source_id":"fixture","artifact_identity":"b"*64,
                "catalog_sha256":"c"*64},"context":{"chunks":[{"text":"private fixture"}]}}},
                runtime="federated-preview")
            row=journal.get("requests",result["request_ref"])
            self.assertEqual(row["source_id"],"fixture")
            self.assertEqual(row["catalog_sha256"],"c"*64)
            self.assertNotIn("private fixture",str(row))

    def test_graph_failures_keep_explicit_status(self):
        import sqlite3

        from theseus_repo_search.accepted_catalog import AcceptedCorpus

        item = AcceptedCorpus("sample", "tag", "asset", "receipt", "descriptor",
                              "a"*64, "b"*64, split_projection_sha256="c"*64)
        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "owner/repo", (item,))
        for error, code in (
            (TimeoutError(), "UNAVAILABLE_LOCAL_GRAPH"),
            (OSError(), "UNAVAILABLE_LOCAL_GRAPH"),
            (sqlite3.Error(), "UNAVAILABLE_LOCAL_GRAPH"),
            (RepoSearchError("BLOCKED_LOCAL_GRAPH_INTEGRITY", "fixture"), "BLOCKED_LOCAL_GRAPH_INTEGRITY"),
        ):
            with self.subTest(error=type(error)):
                graphs = MagicMock()
                graphs.open_graph.side_effect = error
                reader = Mock()
                service = Federation(catalog, reader, graphs=graphs)
                context = service.context("sample", "lean:T")
                rank = service.structural_evidence("sample", "lean:T", ["lean:A"],
                    "rank", 2, 100, 2000, 32768, "edges", "greedy")
                for result in (context, rank):
                    self.assertEqual(result["code"], code)
                    self.assertEqual(result["status"], code.split("_", 1)[0])
                reader.assert_not_called()

    def test_unknown_source_is_not_replaced_by_another_corpus(self):
        reader, graphs = Mock(), Mock()
        service = Federation(CATALOG, reader, graphs=graphs)
        for result in (
            service.context("missing", "lean:T"),
            service.structural_evidence("missing", "lean:T", ["lean:A"],
                "rank", 2, 100, 2000, 32768, "edges", "greedy"),
        ):
            self.assertEqual(result["status"], "BLOCKED")
            self.assertEqual(result["code"], "BLOCKED_ACCEPTED_CATALOG")
        reader.assert_not_called()
        graphs.open_graph.assert_not_called()

    def test_context_preserves_verified_source_and_evidence(self):
        from tests.test_helper_graph_ranking import GraphRankingTests

        fixture = GraphRankingTests()
        fixture.setUp()
        graph = MagicMock()
        reader = Mock()
        service = Federation(fixture.catalog, reader, graphs=graph)
        payload = {"status": "FOUND", "source_id": fixture.item.source_id,
                   "chunks": [{"text": "True"}]}
        with (
            patch("federation_tools.verify_corpus_connection") as verify,
            patch("federation_tools.SplitGraphConnection"),
            patch("federation_tools.query_graph", return_value=payload) as query,
            patch("federation_tools._turso_graph_payload", return_value=payload),
        ):
            actual = service.context(fixture.item.source_id, "lean:T")
        self.assertEqual(actual, payload)
        reader.assert_called_once_with(fixture.item)
        verify.assert_called_once()
        self.assertEqual(query.call_args.args[1:3], ("context", "lean:T"))

    async def test_repo_context_schema_does_not_expose_source_link_inputs(self):
        import httpx2 as httpx

        app = create_app(None, federation=Federation(CATALOG, Mock()))
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://127.0.0.1:8000",
                headers={"Accept": "application/json, text/event-stream"},
            ) as client,
        ):
            initialized = await client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {},
                        "clientInfo": {"name": "schema-test", "version": "1"},
                    },
                },
            )
            initialized.raise_for_status()
            client.headers["MCP-Protocol-Version"] = initialized.json()["result"]["protocolVersion"]
            response = await client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            )
            response.raise_for_status()

        tool = next(
            item for item in response.json()["result"]["tools"]
            if item["name"] == "repo_context"
        )
        self.assertEqual(
            set(tool["inputSchema"]["properties"]),
            {"source_id", "declaration"},
        )
        self.assertNotIn("source_links", tool["inputSchema"]["properties"])
        self.assertNotIn("source_links_sha256", tool["inputSchema"]["properties"])
