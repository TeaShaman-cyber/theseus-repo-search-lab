"""Same-response GCE timing is optional, bounded and content-free."""
import hashlib
import json
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "gateway"))

import httpx2 as httpx
from adapter import Journal
from journal_tools import record_query
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)
from reserve_api import make_app
from runtime_reserve import capture_reserve, request_json
from starlette.testclient import TestClient
from test_gce_catalog import CATALOG, OPTS, PAYLOAD

from theseus_repo_search.lexical_observations import active_capture, observe_phase

HEADER = "x-theseus-search-timing-v1"
TIMING = {"handler_ms": 100, "attempts": 2, "worker_sum_ms": 180,
          "exact_sum_ms": 40, "rank_sum_ms": 120, "bind_sum_ms": 5}


class GCETimingTests(unittest.TestCase):
    def test_authenticated_response_carries_phase_totals_without_changing_body(self):
        def search(_):
            capture = active_capture()
            if capture is not None:
                for item in CATALOG.corpora:
                    with capture.attempt(item.source_id, item.artifact_identity, "postgres"), observe_phase("EXACT_LOOKUP"):
                        pass
            return PAYLOAD

        token = "x"*43
        app = make_app(hashlib.sha256(token.encode()).hexdigest(), frozenset({"git-a"}),
                       Mock(), catalog=CATALOG, catalog_search=search)
        client = TestClient(app)
        response = client.post("/v2/search", json=OPTS, headers={"Authorization": "Bearer " + token})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), json.loads(json.dumps(PAYLOAD)))
        timing = json.loads(response.headers[HEADER])
        self.assertEqual(timing.keys(), TIMING.keys())
        self.assertEqual(timing["attempts"], 2)
        self.assertNotIn("git-a", response.headers[HEADER])
        self.assertNotIn(HEADER, client.post("/v2/search", json=OPTS).headers)

    def test_same_http_response_is_journaled_and_exported(self):
        original = httpx.AsyncClient

        async def handler(_):
            return httpx.Response(200, json={"status": "UNKNOWN", "hits": []},
                                  headers={HEADER: json.dumps(TIMING)})

        with tempfile.TemporaryDirectory() as tmp, patch(
                "runtime_reserve.httpx.AsyncClient",
                side_effect=lambda **kw: original(transport=httpx.MockTransport(handler), **kw)):
            journal = Journal(Path(tmp)/"events.sqlite")
            sender = Mock(return_value={"delivery": "ACCEPTED_NOT_VERIFIED"})
            result = record_query(journal, "c"*40, "search", request_json,
                                  urllib.request.Request("https://example.invalid/v2/search", data=b"private"),
                                  sender=sender, runtime="federated-preview")
            row = journal.get("requests", result["request_ref"])
            self.assertEqual(row["gce_search_timing_calls"], 1)
            for k, v in TIMING.items():
                self.assertEqual(row["gce_search_"+k], v)
            root = ExportTraceServiceRequest.FromString(sender.call_args.args[0]).resource_spans[0].scope_spans[0].spans[0]
            attrs = {a.key: a.value.int_value for a in root.attributes}
            self.assertEqual(attrs["repo_search.gce_search_handler_ms"], 100)
            self.assertEqual(attrs["repo_search.gce_search_rank_sum_ms"], 120)

    def test_missing_or_invalid_header_does_not_change_search(self):
        original = httpx.AsyncClient
        for header in (None, "not-json", "x"*513, json.dumps({**TIMING, "attempts": True}),
                       json.dumps({**TIMING, "private": "unexpected"}), json.dumps({**TIMING, "rank_sum_ms": -1})):
            async def handler(_, value=header):
                return httpx.Response(200, json={"status": "UNKNOWN"}, headers={} if value is None else {HEADER: value})
            with self.subTest(header=header), capture_reserve() as counts, patch(
                    "runtime_reserve.httpx.AsyncClient",
                    side_effect=lambda **kw: original(transport=httpx.MockTransport(handler), **kw)):
                self.assertEqual(request_json(urllib.request.Request("https://example.invalid/v2/search", data=b"x")), {"status": "UNKNOWN"})
                self.assertEqual(counts["gce_search_calls"], 1)
                self.assertNotIn("gce_search_timing_calls", counts)

    def test_truncated_capture_omits_timing(self):
        from theseus_repo_search.gce_timing import encode_timing
        from theseus_repo_search.lexical_observations import capture_lexical_attempts

        with capture_lexical_attempts(max_attempts=1) as capture:
            for item in CATALOG.corpora:
                with capture.attempt(item.source_id, item.artifact_identity, "postgres"):
                    pass
        self.assertEqual(capture.receipt()["status"], "TRUNCATED")
        self.assertIsNone(encode_timing(capture.receipt(), 10))

    def test_duplicate_and_out_of_bound_headers_are_not_trusted(self):
        from theseus_repo_search.gce_timing import parse_timing

        for row in (json.dumps({**TIMING, "attempts": 65}),
                    json.dumps({**TIMING, "handler_ms": 120001}),
                    json.dumps({**TIMING, "rank_sum_ms": 181}),
                    json.dumps(TIMING)[:-1] + ',"attempts":2}'):
            self.assertIsNone(parse_timing(row))

    def test_authenticated_legacy_search_has_no_timing_header(self):
        token = "x"*43
        payload = {"status": "FOUND", "hits": []}
        search = Mock(return_value=payload)
        client = TestClient(make_app(hashlib.sha256(token.encode()).hexdigest(),
                                     frozenset({"git-a"}), search))
        response = client.post("/v1/search", json={"source_id": "git-a", "query": "example", "limit": 1},
                               headers={"Authorization": "Bearer " + token})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), payload)
        self.assertNotIn(HEADER, response.headers)

    def test_non_search_response_does_not_record_search_timing(self):
        original = httpx.AsyncClient

        async def handler(_):
            return httpx.Response(200, json={"rows": []}, headers={HEADER: json.dumps(TIMING)})

        with capture_reserve() as counts, patch(
                "runtime_reserve.httpx.AsyncClient",
                side_effect=lambda **kw: original(transport=httpx.MockTransport(handler), **kw)):
            self.assertEqual(request_json(urllib.request.Request("https://example.invalid/v2/lookup", data=b"x")), {"rows": []})
            self.assertEqual(counts["gce_lookup_calls"], 1)
            self.assertFalse(any(key.startswith("gce_search_") for key in counts))

    def test_search_timing_without_capture_is_not_retained(self):
        from runtime_reserve import _record_search_timing

        request = urllib.request.Request("https://example.invalid/v2/search", data=b"x")
        with capture_reserve() as before:
            _record_search_timing(request, json.dumps(TIMING))
        snapshot = before.copy()
        _record_search_timing(request, json.dumps(TIMING))
        self.assertEqual(before, snapshot)
        with capture_reserve() as after:
            self.assertEqual(after, {})
