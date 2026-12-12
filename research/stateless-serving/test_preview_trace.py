"""Measured preview traces; synthetic input only."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"gateway"))
from adapter import Journal
from journal_tools import record_query
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)


class PreviewTraceTests(unittest.TestCase):
    def run_query(self, journal, sender=None):
        def query(*args):
            return {"status":"UNKNOWN","hits":[],"source_id":"theseus-digamma",
                    "artifact_identity":"a"*64,"catalog_sha256":"b"*64,
                    "private":"PRIVATE_QUERY"}
        return record_query(journal,"c"*40,"search",query,"PRIVATE_QUERY", sender=sender)

    def test_real_spans_match_persisted_reference_and_exclude_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal=Journal(Path(tmp)/"events.sqlite")
            sender=Mock(return_value={"delivery":"ACCEPTED_NOT_VERIFIED"})
            result=self.run_query(journal,sender)
            self.assertEqual(result["telemetry_status"],"ACCEPTED_NOT_VERIFIED")
            row=journal.get("requests",result["request_ref"])
            self.assertEqual(row["trace_id"],result["trace_id"])
            sender.assert_called_once()
            wire=sender.call_args.args[0]
            self.assertNotIn(b"PRIVATE_QUERY",wire)
            req=ExportTraceServiceRequest.FromString(wire)
            spans=req.resource_spans[0].scope_spans[0].spans
            self.assertEqual([x.name for x in spans],["repo_search.request","repo_search.prepared_query","repo_search.journal"])
            for child in spans[1:]:
                self.assertEqual(child.trace_id.hex(),row["trace_id"])
                self.assertEqual(child.parent_span_id,spans[0].span_id)
                self.assertGreaterEqual(child.start_time_unix_nano,spans[0].start_time_unix_nano)
                self.assertLessEqual(child.end_time_unix_nano,spans[0].end_time_unix_nano)
            self.assertLessEqual(spans[1].end_time_unix_nano,spans[2].start_time_unix_nano)

    def test_gce_roundtrip_receipt_persisted_without_body(self):
        import urllib.request

        import httpx2 as httpx
        from runtime_reserve import request_session

        original = httpx.AsyncClient

        async def handler(request):
            return httpx.Response(200, json={"private": "PRIVATE_SOURCE"})

        def query():
            with request_session() as read:
                for _ in range(2):
                    read(urllib.request.Request("https://example.invalid/v2/lookup", data=b"PRIVATE_QUERY"))
            return {"status": "DEGRADED", "discovery": {
                "graph_enrichment": "bound_exact_or_full_literal_coverage",
                "graph_skipped": [{"root": "PRIVATE_ROOT"}]},
                "context_skipped": [{"root": "PRIVATE_ROOT"}]}

        with tempfile.TemporaryDirectory() as tmp, patch(
                "runtime_reserve.httpx.AsyncClient",
                side_effect=lambda **kw: original(transport=httpx.MockTransport(handler), **kw)):
            journal = Journal(Path(tmp)/"events.sqlite")
            sender = Mock(return_value={"delivery": "ACCEPTED_NOT_VERIFIED"})
            result = record_query(journal, "c"*40, "discover", query, sender=sender, runtime="federated-preview")
            row = journal.get("requests", result["request_ref"])
            self.assertEqual(row["gce_lookup_calls"], 2)
            self.assertEqual(row["gce_lookup_errors"], 0)
            self.assertEqual(row["graph_skipped"], 1)
            self.assertNotIn("gce_search_calls", row)
            wire = sender.call_args.args[0]
            self.assertNotIn(b"PRIVATE_", wire)
            span = ExportTraceServiceRequest.FromString(wire).resource_spans[0].scope_spans[0].spans[0]
            attrs = {a.key: a.value.int_value for a in span.attributes}
            self.assertEqual(attrs["repo_search.gce_lookup_calls"], 2)
            self.assertEqual(attrs["repo_search.context_skipped"], 1)

    def test_disabled_and_failed_transport_preserve_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal=Journal(Path(tmp)/"events.sqlite")
            first=self.run_query(journal)
            self.assertEqual(first["telemetry_status"],"NOT_CONFIGURED")
            fail=Mock(side_effect=OSError("PRIVATE_ERROR"))
            second=self.run_query(journal,fail)
            self.assertEqual(second["telemetry_status"],"UNKNOWN")
            self.assertEqual(second["status"],"UNKNOWN")
            self.assertEqual(second["journal_status"],"RECORDED")
            fail.assert_called_once()

    def test_failed_journal_is_a_separate_outcome(self):
        journal=Mock()
        journal.put.side_effect=ValueError("PRIVATE_ERROR")
        sender=Mock(return_value={"delivery":"REJECTED"})
        result=self.run_query(journal,sender)
        self.assertEqual(result["journal_status"],"UNAVAILABLE")
        self.assertEqual(result["telemetry_status"],"REJECTED")
        spans=ExportTraceServiceRequest.FromString(sender.call_args.args[0]).resource_spans[0].scope_spans[0].spans
        self.assertEqual(spans[2].status.code,2)
        self.assertNotIn(b"PRIVATE_ERROR",sender.call_args.args[0])

    def test_graph_search_degradation_is_exportable(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal=Journal(Path(tmp)/"events.sqlite")
            sender=Mock(return_value={"delivery":"ACCEPTED_NOT_VERIFIED"})
            result=record_query(journal,"c"*40,"graph-search",
                lambda:{"status":"DEGRADED","lexical_status":"FOUND","graph_status":"UNAVAILABLE","hits":[]},
                sender=sender,runtime="federated-preview")
            self.assertEqual(result["status"],"DEGRADED")
            self.assertEqual(result["telemetry_status"],"ACCEPTED_NOT_VERIFIED")
            request=ExportTraceServiceRequest.FromString(sender.call_args.args[0])
            attrs={a.key:a.value.string_value for a in request.resource_spans[0].scope_spans[0].spans[0].attributes}
            self.assertEqual(attrs["repo_search.operation"],"graph-search")
            self.assertEqual(attrs["repo_search.status"],"DEGRADED")

    def test_unrecognized_delivery_does_not_claim_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = Journal(Path(tmp) / "events.sqlite")
            result = self.run_query(journal, Mock(return_value={"delivery": "UNRECOGNIZED"}))
            self.assertEqual(result["telemetry_status"], "UNKNOWN")
            self.assertEqual(result["journal_status"], "RECORDED")

    def test_invalid_span_time_is_not_exported(self):
        from preview_trace import PreviewTrace

        trace = PreviewTrace()
        sender = Mock()
        result = trace.export(
            {"runtime": "prepared-split-preview", "request_ref": "a" * 32},
            trace.start_ns - 1, trace.start_ns, trace.start_ns, "RECORDED", sender,
        )
        self.assertEqual(result, "UNKNOWN")
        sender.assert_not_called()

    def test_lexical_attempts_persist_only_in_exact_private_record(self):
        from theseus_repo_search.errors import transport_phase
        from theseus_repo_search.lexical_observations import active_capture

        def query():
            capture = active_capture()
            with capture.attempt("fixture", "a"*64, "reader"), transport_phase("EXACT_LOOKUP"):
                pass
            return {"status": "UNKNOWN", "hits": [], "searched_corpora": 1}
        with tempfile.TemporaryDirectory() as tmp:
            journal = Journal(Path(tmp)/"events.sqlite")
            sender = Mock(return_value={"delivery":"ACCEPTED_NOT_VERIFIED"})
            now = int(time.time())
            with patch.dict(os.environ, {"REPO_SEARCH_LEXICAL_OBSERVATIONS_WINDOW": f"{now-1}:{now+60}"}):
                result = record_query(journal, "c"*40, "search", query, sender=sender,
                                      runtime="federated-preview")
            row = journal.get("requests", result["request_ref"])
            self.assertEqual(row["lexical_observations"]["status"], "COMPLETE")
            self.assertEqual(row["lexical_observations"]["attempts"][0]["outcome"], "OK")
            self.assertNotIn("lexical_observations", result)
            review = journal.review(1)["problem_requests"][0]
            self.assertNotIn("lexical_observations", review)
            self.assertNotIn(b"lexical_observations", sender.call_args.args[0])

    def test_expired_or_missing_window_does_not_collect(self):
        from theseus_repo_search.lexical_observations import active_capture

        def query():
            self.assertIsNone(active_capture())
            return {"status": "UNKNOWN", "hits": []}

        with tempfile.TemporaryDirectory() as tmp:
            journal = Journal(Path(tmp)/"events.sqlite")
            for window in ("", "1000:1100", "1:999999999999"):
                with patch.dict(os.environ, {"REPO_SEARCH_LEXICAL_OBSERVATIONS_WINDOW": window}):
                    result = record_query(journal, "c"*40, "search", query,
                                          runtime="federated-preview")
                self.assertNotIn("lexical_observations", journal.get("requests", result["request_ref"]))

    def test_recovered_retry_is_persisted_and_exported_outside_verbose_window(self):
        retry = {"source_id": "poincare-proof-endpoints", "failure_stage": "FTS_MATCH_RANK",
                 "first_transport_class": "TIMEOUT", "first_elapsed_ms": 5001,
                 "second_elapsed_ms": 42, "outcome": "RECOVERED",
                 "second_code": None, "second_transport_class": None, "second_http_status": None}
        with tempfile.TemporaryDirectory() as tmp:
            journal = Journal(Path(tmp) / "events.sqlite")
            sender = Mock(return_value={"delivery": "ACCEPTED_NOT_VERIFIED"})
            with patch.dict(os.environ, {"REPO_SEARCH_LEXICAL_OBSERVATIONS_WINDOW": ""}):
                result = record_query(journal, "c"*40, "search",
                    lambda: {"status": "FOUND", "hits": [], "lexical_retry": retry},
                    sender=sender, runtime="federated-preview")
            row = journal.get("requests", result["request_ref"])
            self.assertEqual(result["status"], "FOUND")
            self.assertEqual(row["lexical_retry"], retry)
            self.assertNotIn("lexical_observations", row)
            self.assertEqual(journal.review(1)["problem_requests"][0]["request_ref"], result["request_ref"])
            span = ExportTraceServiceRequest.FromString(sender.call_args.args[0]).resource_spans[0].scope_spans[0].spans[0]
            attrs = {a.key: a.value for a in span.attributes}
            self.assertEqual(attrs["repo_search.lexical_retry_outcome"].string_value, "RECOVERED")
            self.assertEqual(attrs["repo_search.lexical_retry_first_ms"].int_value, 5001)
            self.assertEqual(attrs["repo_search.lexical_retry_second_ms"].int_value, 42)

    def test_postgres_attempts_correlate_journal_and_tempo_even_outside_verbose_window(self):
        from pg_reader.observations import active_postgres

        from theseus_repo_search.accepted_catalog import AcceptedCorpus
        from theseus_repo_search.errors import RepoSearchError

        item = AcceptedCorpus("sample", "tag", "asset", "receipt", "descriptor", "a"*64, "b"*64)
        def query():
            capture = active_postgres()
            capture.add("shard-10", item, "c"*64, 1, "QUERY", time.monotonic_ns(),
                        RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "PRIVATE_ERROR", transport_class="TIMEOUT"))
            capture.add("shard-10", item, "c"*64, 2, "QUERY", time.monotonic_ns())
            return {"status": "FOUND", "hits": [], "searched_corpora": 1, "unavailable_corpora": 0}
        with tempfile.TemporaryDirectory() as tmp:
            journal = Journal(Path(tmp)/"events.sqlite")
            sender = Mock(return_value={"delivery": "ACCEPTED_NOT_VERIFIED"})
            result = record_query(journal, "c"*40, "search", query, sender=sender, runtime="federated-preview")
            row = journal.get("requests", result["request_ref"])
            self.assertEqual(row["postgres_retry_count"], 1)
            self.assertEqual(result["postgres_retry_count"], 1)
            self.assertEqual(journal.review(1)["problem_requests"][0]["request_ref"], result["request_ref"])
            self.assertNotIn("postgres_observations", journal.review(1)["problem_requests"][0])
            self.assertNotIn("postgres_observations", result)
            wire = sender.call_args.args[0]
            self.assertNotIn(b"PRIVATE_ERROR", wire)
            spans = ExportTraceServiceRequest.FromString(wire).resource_spans[0].scope_spans[0].spans
            attempts = [s for s in spans if s.name == "repo_search.postgres_attempt"]
            self.assertEqual(len(attempts), 2)
            self.assertEqual(attempts[0].status.code, 2)
            for span in attempts:
                self.assertEqual(span.parent_span_id, spans[1].span_id)
                attrs = {a.key: a.value for a in span.attributes}
                self.assertEqual(attrs["repo_search.request_ref"].string_value, result["request_ref"])
                self.assertEqual(attrs["repo_search.shard_id"].string_value, "shard-10")
                self.assertEqual(attrs["repo_search.generation_id"].string_value, "c"*64)

    def test_postgres_export_is_bounded_and_reports_omitted_spans(self):
        from pg_reader.observations import active_postgres

        from theseus_repo_search.accepted_catalog import AcceptedCorpus

        item = AcceptedCorpus("x"*128, "tag", "asset", "receipt", "descriptor", "a"*64, "b"*64)
        def query():
            capture = active_postgres()
            for _ in range(200):
                capture.add("shard-10", item, "c"*64, 1, "QUERY", time.monotonic_ns())
            return {"status": "FOUND", "hits": []}
        with tempfile.TemporaryDirectory() as tmp:
            journal = Journal(Path(tmp)/"events.sqlite")
            sender = Mock(return_value={"delivery": "ACCEPTED_NOT_VERIFIED"})
            result = record_query(journal, "c"*40, "search", query, sender=sender, runtime="federated-preview")
            wire = sender.call_args.args[0]
            self.assertLessEqual(len(wire), 32768)
            spans = ExportTraceServiceRequest.FromString(wire).resource_spans[0].scope_spans[0].spans
            attrs = {a.key: a.value for a in spans[0].attributes}
            self.assertEqual(attrs["repo_search.export.observed_spans"].int_value, 203)
            self.assertEqual(attrs["repo_search.export.omitted_spans"].int_value, 203-len(spans))
            self.assertEqual(journal.get("requests", result["request_ref"])["postgres_observations"]["status"], "TRUNCATED")
