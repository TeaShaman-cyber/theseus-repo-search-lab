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
       "REPO_SEARCH_RESERVE_TOKEN":secrets.token_urlsafe(32)}
QUERY = "lean:Example.a"
HIT = {"source_id":ITEM.source_id,"artifact_identity":ITEM.artifact_identity,
       "candidate_id":ITEM.source_id+"::"+QUERY,"declaration_id":QUERY}
PAYLOAD = {"status":"FOUND","backend":"postgres","source_filter":ITEM.source_id,
           "query":QUERY,"query_mode":"evidence","catalog_sha256":accepted_catalog_sha256(CATALOG),
           "searched_corpora":1,"unavailable_corpora":0,"unavailable":[],"hits":[HIT]}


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
        self.assertFalse(request.call_args.kwargs["follow_redirects"])
        self.assertEqual(request.call_args.kwargs["max_bytes"],262144)

    def test_reject_mismatch_and_incomplete_coverage(self):
        for changed in ({"catalog_sha256":"0"*64},{"source_filter":"other"},
                        {"query":"other"},{"searched_corpora":0},{"unavailable_corpora":1},
                        {"hits":[{**HIT,"artifact_identity":"0"*64}]},
                        {"hits":[{**HIT,"source_id":"other"}]},{"hits":[]},
                        {"hits":[HIT,HIT]}):
            with self.subTest(changed=changed), patch("runtime_reserve.request_json",return_value={**PAYLOAD,**changed}), self.assertRaises(RepoSearchError):
                configured_reserve(CATALOG,ENV)(QUERY,1)

    def test_unknown_is_not_unavailable(self):
        with patch("runtime_reserve.request_json",return_value={**PAYLOAD,"status":"UNKNOWN","hits":[]}):
            self.assertEqual(configured_reserve(CATALOG,ENV)(QUERY,1)["status"],"UNKNOWN")

    def test_missing_token_fails_without_network(self):
        with patch("runtime_reserve.request_json") as request, self.assertRaises(RepoSearchError):
            configured_reserve(CATALOG,{**ENV,"REPO_SEARCH_RESERVE_TOKEN":""})(QUERY,1)
        request.assert_not_called()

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
