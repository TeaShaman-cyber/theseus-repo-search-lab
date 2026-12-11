import secrets
import unittest
from unittest.mock import Mock, patch

from federation_tools import Federation
from runtime_reserve import configured_reserve

from theseus_repo_search.accepted_catalog import (
    AcceptedCatalog,
    AcceptedCorpus,
    accepted_catalog_sha256,
)
from theseus_repo_search.errors import RepoSearchError

ITEM = AcceptedCorpus("openai-euler","tag","asset","receipt","descriptor","a"*64,"b"*64,
                      split_projection_sha256="c"*64)
CATALOG = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1","owner/repo",(ITEM,))
ENV = {"VERCEL_ENV":"preview", "REPO_SEARCH_RESERVE_SOURCE":"openai-euler",
       "REPO_SEARCH_RESERVE_TOKEN":secrets.token_urlsafe(32),
       "REPO_SEARCH_RESERVE_GENERATION":"d"*64}
QUERY = "lean:Example.a"
HIT = {"source_id":ITEM.source_id,"artifact_identity":ITEM.artifact_identity,
       "candidate_id":ITEM.source_id+"::"+QUERY,"declaration_id":QUERY,
       "local_rank":1,"evidence_grade":"LEXICAL_HIT","text":"theorem a : True := trivial",
       "source_commit":"f9e8bc5b38b6e212696e8a30e3e91517af887bbd",
       "source_path":"Euler/Example.lean","source_start_line":1,"source_end_line":1,
       "created_from_authoritative_commit":True,"query_mode":"evidence","match_mode":"exact"}
PAYLOAD = {"status":"FOUND","backend":"postgres","source_filter":ITEM.source_id,
           "query":QUERY,"query_mode":"evidence","catalog_sha256":accepted_catalog_sha256(CATALOG),
           "searched_corpora":1,"unavailable_corpora":0,"unavailable":[],"hits":[HIT],
           "generation_id":"d"*64}


class ReserveRouteTests(unittest.TestCase):
    def test_disabled_by_default_and_nonpreview(self):
        self.assertIsNone(configured_reserve(CATALOG, {}))
        self.assertIsNone(configured_reserve(CATALOG, {**ENV,"VERCEL_ENV":"production"}))

    def test_client_checks_identity_and_fixed_transport(self):
        with patch("runtime_reserve.request_json",return_value=PAYLOAD) as request:
            result=configured_reserve(CATALOG,ENV)(QUERY,1)
        self.assertEqual(result["backend"],"postgres-reserve")
        self.assertEqual(result["artifact_identity"],ITEM.artifact_identity)
        self.assertEqual(result["hits"],[HIT])
        req=request.call_args.args[0]
        self.assertEqual(req.full_url,"https://theseus-repo-reserve.taila635.ts.net/v1/search")
        self.assertEqual(result["generation_id"],"d"*64)

    def test_reject_mismatch_and_incomplete_coverage(self):
        for changed in ({"generation_id":"0"*64},{"catalog_sha256":"0"*64},{"source_filter":"other"},
                        {"query":"other"},{"searched_corpora":0},{"unavailable_corpora":1},
                        {"hits":[{**HIT,"artifact_identity":"0"*64}]},
                        {"hits":[{**HIT,"source_id":"other"}]},{"hits":[]},
                        {"hits":[HIT,HIT]}):
            with self.subTest(changed=changed), patch("runtime_reserve.request_json",return_value={**PAYLOAD,**changed}), self.assertRaises(RepoSearchError):
                configured_reserve(CATALOG,ENV)(QUERY,1)

    def test_reject_incomplete_evidence(self):
        for key in ("text","local_rank","evidence_grade","source_commit","source_path",
                    "source_start_line","source_end_line","created_from_authoritative_commit"):
            hit={k:v for k,v in HIT.items() if k != key}
            with self.subTest(key=key), patch("runtime_reserve.request_json",return_value={**PAYLOAD,"hits":[hit]}), self.assertRaises(RepoSearchError):
                configured_reserve(CATALOG,ENV)(QUERY,1)

    def test_missing_generation_pin_fails_before_network(self):
        with patch("runtime_reserve.request_json") as request, self.assertRaises(RepoSearchError):
            configured_reserve(CATALOG,{**ENV,"REPO_SEARCH_RESERVE_GENERATION":""})(QUERY,1)
        request.assert_not_called()

    def test_unavailable_is_typed(self):
        with patch("runtime_reserve.request_json",return_value={**PAYLOAD,"status":"UNAVAILABLE"}), self.assertRaises(RepoSearchError) as error:
            configured_reserve(CATALOG,ENV)(QUERY,1)
        self.assertEqual(error.exception.code,"UNAVAILABLE_RESERVE_CORPUS")

    def test_unknown_is_not_unavailable(self):
        with patch("runtime_reserve.request_json",return_value={**PAYLOAD,"status":"UNKNOWN","hits":[]}):
            self.assertEqual(configured_reserve(CATALOG,ENV)(QUERY,1)["status"],"UNKNOWN")

    def test_missing_token_fails_without_network(self):
        with patch("runtime_reserve.request_json") as request, self.assertRaises(RepoSearchError):
            configured_reserve(CATALOG,{**ENV,"REPO_SEARCH_RESERVE_TOKEN":""})(QUERY,1)
        request.assert_not_called()

    def test_invalid_configuration_or_query_never_opens_transport(self):
        for env, query, code in (
                ({**ENV,"REPO_SEARCH_RESERVE_TOKEN":"bad"}, QUERY, "UNAVAILABLE_RESERVE_AUTH"),
                ({**ENV,"REPO_SEARCH_RESERVE_GENERATION":"g"*64}, QUERY, "UNAVAILABLE_RESERVE_CORPUS"),
                (ENV,"x"*513,"BLOCKED_QUERY_BOUNDS"),
                (ENV,"word "*17,"BLOCKED_QUERY_BOUNDS"),
                (ENV,"a\x00b","BLOCKED_QUERY_BOUNDS")):
            with self.subTest(code=code,query=query), patch("runtime_reserve.request_json") as request:
                with self.assertRaises(RepoSearchError) as error:
                    configured_reserve(CATALOG,env)(query,1)
                self.assertEqual(error.exception.code,code)
                request.assert_not_called()

    def test_valid_sixteen_word_query(self):
        query=" ".join(["word"]*16)
        with patch("runtime_reserve.request_json",return_value={**PAYLOAD,"query":query,"status":"UNKNOWN","hits":[]}) as request:
            self.assertEqual(configured_reserve(CATALOG,ENV)(query,1)["status"],"UNKNOWN")
        request.assert_called_once()

    def test_invalid_provenance(self):
        for changed in ({"source_commit":"0"*40},{"candidate_id":"wrong"},
                        {"source_path":"/tmp/fixture"},{"source_path":"a/../b"}):
            with self.subTest(changed=changed), patch("runtime_reserve.request_json",return_value={
                    **PAYLOAD,"hits":[{**HIT,**changed}]}), self.assertRaises(RepoSearchError):
                configured_reserve(CATALOG,ENV)(QUERY,1)

    def test_blocked_bounds_are_not_corpus_outages(self):
        service=Federation(CATALOG,Mock(),lexical_backend="postgres",
                           reserve_search=configured_reserve(CATALOG,ENV))
        with patch("runtime_reserve.request_json") as request, patch(
                "federation_tools.agent_search_payload") as primary:
            result=service.query("search","word "*17,ITEM.source_id,1,"evidence",False,2,30,False)
        request.assert_not_called()
        primary.assert_not_called()
        self.assertEqual(result["status"],"BLOCKED")
        self.assertEqual(result["code"],"BLOCKED_QUERY_BOUNDS")
        self.assertEqual(result.get("unavailable_corpora",0),0)

    def test_only_eligible_source_uses_reserve(self):
        primary=Mock(return_value={"status":"PRIMARY"})
        reserve=Mock(return_value={"status":"FOUND","backend":"postgres-reserve"})
        service=Federation(CATALOG,Mock(),lexical_backend="postgres",reserve_search=reserve)
        with patch("federation_tools.agent_search_payload",primary):
            result=service.query("search",QUERY,ITEM.source_id,1,"evidence",False,2,30,False)
            self.assertEqual(result["backend"],"postgres-reserve")
            primary.assert_not_called()
            for source,limit,mode,grouped in ((None,1,"evidence",False),(ITEM.source_id,6,"evidence",False),
                                               (ITEM.source_id,1,"discovery",False),(ITEM.source_id,1,"evidence",True)):
                self.assertEqual(service.query("search",QUERY,source,limit,mode,grouped,2,30,False)["status"],"PRIMARY")
        reserve.assert_called_once_with(QUERY,1)

    def test_reserve_failure_does_not_retry_primary(self):
        reserve=Mock(side_effect=RepoSearchError("UNAVAILABLE_RESERVE_TRANSPORT","reserve reader unavailable"))
        service=Federation(CATALOG,Mock(),lexical_backend="postgres",reserve_search=reserve)
        with patch("federation_tools.agent_search_payload") as primary:
            result=service.query("search",QUERY,ITEM.source_id,1,"evidence",False,2,30,False)
        primary.assert_not_called()
        self.assertEqual(result["status"],"UNAVAILABLE")
        self.assertEqual(result["lexical_route"],"gce-reserve")
        self.assertEqual(result["catalog_sha256"],accepted_catalog_sha256(CATALOG))
        self.assertEqual(result["unavailable"],[{"source_id":ITEM.source_id,"code":"UNAVAILABLE_RESERVE_TRANSPORT"}])

    def test_request_runtime_carries_reserve_route(self):
        from runtime_federation import request_federation
        base=Federation(CATALOG,Mock(),lexical_backend="postgres")
        with patch("runtime_federation.configured_postgres"), patch(
                "runtime_reserve.request_json",return_value=PAYLOAD):
            service=request_federation(base,{**ENV,"REPO_SEARCH_LEXICAL_BACKEND":"postgres"},[])
            result=service.query("search",QUERY,ITEM.source_id,1,"evidence",False,2,30,False)
        self.assertEqual(result["lexical_route"],"gce-reserve")

    def test_journal_and_trace_keep_only_known_route(self):
        import sys
        from pathlib import Path

        from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
            ExportTraceServiceRequest,
        )

        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"gateway"))
        from adapter import summarize
        from preview_trace import PreviewTrace

        row=summarize("search",{**PAYLOAD,"lexical_route":"gce-reserve"})
        self.assertEqual(row["lexical_route"],"gce-reserve")
        self.assertNotIn("lexical_route",summarize("search",{**PAYLOAD,"lexical_route":"untrusted"}))
        trace=PreviewTrace()
        now=trace.stamp()
        record={**row,"request_ref":"a"*32,"runtime":"federated-preview","cli_revision":"b"*40}
        request=ExportTraceServiceRequest.FromString(trace.payload(record,now,now,now,"RECORDED"))
        root=request.resource_spans[0].scope_spans[0].spans[0]
        self.assertEqual({a.key:a.value.string_value for a in root.attributes}["repo_search.lexical_route"],"gce-reserve")


class ReserveDeadlineTests(unittest.IsolatedAsyncioTestCase):
    async def test_total_deadline_cancels_slow_response(self):
        import asyncio
        import urllib.request
        from contextlib import asynccontextmanager

        from runtime_reserve import read_response

        class SlowResponse:
            status_code = 200
            def __init__(self):
                self.headers = {}

            async def aiter_bytes(self, chunk_size):
                await asyncio.sleep(10)
                yield b"{}"

        @asynccontextmanager
        async def stream(*args, **kwargs):
            yield SlowResponse()

        @asynccontextmanager
        async def client(*args, **kwargs):
            self.assertFalse(kwargs["follow_redirects"])
            self.assertFalse(kwargs["trust_env"])
            yield Mock(stream=stream)

        with patch("runtime_reserve.HTTP_BUDGET",0.01), patch(
                "runtime_reserve.httpx.AsyncClient",client), self.assertRaises(RepoSearchError) as error:
            await read_response(urllib.request.Request("https://example.invalid",data=b"{}"))
        self.assertEqual(error.exception.transport_class,"TIMEOUT")

    async def test_real_mcp_handler_runs_async_transport_in_worker(self):
        import httpx2 as httpx
        from canary import create_app
        from runtime_reserve import configured_reserve

        service=Federation(CATALOG,Mock(),lexical_backend="postgres",
                           reserve_search=configured_reserve(CATALOG,ENV))

        async def handler(request):
            return httpx.Response(200,json=PAYLOAD)

        original=httpx.AsyncClient
        app=create_app(None,federation=service)
        with patch("runtime_reserve.httpx.AsyncClient",
                   side_effect=lambda **kwargs:original(transport=httpx.MockTransport(handler),**kwargs)):
            async with app.router.lifespan_context(app), original(
                    transport=httpx.ASGITransport(app=app),base_url="http://127.0.0.1:8000",
                    headers={"Accept":"application/json, text/event-stream"}) as client:
                response=await client.post("/mcp",json={"jsonrpc":"2.0","id":1,"method":"tools/call",
                    "params":{"name":"repo_search","arguments":{"query":QUERY,"source_id":ITEM.source_id,
                              "limit":1,"mode":"evidence"}}})
                response.raise_for_status()
                rpc=response.json()["result"]
        self.assertFalse(rpc.get("isError"),rpc)
        import json
        result=rpc.get("structuredContent") or json.loads(rpc["content"][0]["text"])
        self.assertEqual(result["status"],"FOUND")
        self.assertEqual(result["generation_id"],"d"*64)

    async def test_transport_rejects_bad_response(self):
        import urllib.request

        import httpx2 as httpx
        from runtime_reserve import read_response

        original=httpx.AsyncClient
        request=urllib.request.Request("https://example.invalid",data=b"{}")
        for status, headers, body, code in (
                (401,{},b"{}","UNAVAILABLE_RESERVE_AUTH"),
                (302,{},b"{}","UNAVAILABLE_RESERVE_TRANSPORT"),
                (200,{"content-encoding":"gzip"},b"x","UNAVAILABLE_RESERVE_RESPONSE"),
                (200,{},b"x"*262145,"UNAVAILABLE_RESERVE_RESPONSE"),
                (200,{},b"not-json","UNAVAILABLE_RESERVE_RESPONSE")):
            async def handler(_, status=status, headers=headers, body=body):
                return httpx.Response(status,headers=headers,content=body)
            with self.subTest(status=status,code=code), patch(
                    "runtime_reserve.httpx.AsyncClient",
                    side_effect=lambda **kwargs:original(transport=httpx.MockTransport(handler),**kwargs)), self.assertRaises(
                        RepoSearchError) as error:
                await read_response(request)
            self.assertEqual(error.exception.code,code)
