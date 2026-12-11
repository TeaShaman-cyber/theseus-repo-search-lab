"""Private MCP query/feedback boundary tests, stdlib only."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from adapter import Gateway, Journal, query_args


class GatewayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.journal = Journal(self.root / "events.sqlite")
        self.gateway = Gateway(self.journal, Path("/test/cli"), "a" * 40)

    def test_only_bounded_operations_and_arguments(self):
        self.assertEqual(query_args("search", "edit distance", "openai-edit-distance"),
                         ["search", "edit distance", "--source", "openai-edit-distance",
                          "--mode", "discovery", "--limit", "5"])
        for args in (("materialize-turso", "x"), ("search", "--catalog"),
                     ("search", "x", "--bad"), ("search", "x"*513)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                query_args(*args)
        with self.assertRaises(ValueError):
            query_args("search", "x", limit=True)
        with self.assertRaises(ValueError):
            query_args("context", "x")

    def test_partial_status_preserved_and_payload_not_logged(self):
        result = {"status": "DEGRADED", "discovery": {
            "status": "FOUND", "lexical_status": "FOUND", "graph_status": "UNAVAILABLE",
            "searched_corpora": 45, "unavailable_corpora": 1,
            "catalog_sha256": "b"*64, "hits": [{"text": "PRIVATE_SOURCE"}],
            "graph_unavailable": [{"source_id": "openai-edit-distance", "code": "NO_DECLARATION_ID",
                                   "message": "PRIVATE_ERROR"}]},
            "contexts": [{"status": "UNKNOWN"}], "unbound_hits": 1, "omitted_exact": []}
        with patch.object(self.gateway, "_execute", return_value=(result, "none", [], "NOT_OBSERVED")):
            reply = self.gateway.query("discover", "PRIVATE_QUERY")
        self.assertEqual(reply["result"], result)
        ref = reply["request_ref"]
        trace = self.journal.get("requests", ref)
        self.assertEqual(trace["status"], "DEGRADED")
        self.assertEqual(trace["graph_status"], "UNAVAILABLE")
        self.assertEqual(trace["unavailable_corpora"], 1)
        self.assertEqual(trace["context_statuses"], {"UNKNOWN": 1})
        self.assertEqual(trace["graph_failures"], [{"source_id": "openai-edit-distance",
                                                    "code": "NO_DECLARATION_ID"}])
        self.assertNotIn("PRIVATE_", json.dumps(trace))
        self.assertNotIn(b"PRIVATE_", (self.root / "events.sqlite").read_bytes())

    def test_found_does_not_prejudge_relevance_and_feedback_is_idempotent(self):
        with patch.object(self.gateway, "_execute", return_value=(
                {"status": "FOUND", "hits": [], "searched_corpora": 46,
                 "unavailable_corpora": 0}, "none", [], "NOT_OBSERVED")):
            ref = self.gateway.query("search", "dominator")["request_ref"]
        first = self.journal.feedback(ref, None, "OFF_TARGET", "UNKNOWN", "private note")
        second = self.journal.feedback(ref, None, "OFF_TARGET", "UNKNOWN", "private note")
        self.assertEqual(first["status"], "RECORDED")
        self.assertEqual(second["status"], "UNCHANGED")
        self.assertEqual(first["feedback_ref"], second["feedback_ref"])
        row = self.journal.get("feedback", first["feedback_ref"])
        self.assertEqual(row["notes"], "private note")
        self.assertEqual(row["baseline_request_ref"], ref)
        self.assertEqual(self.journal.get("requests", ref)["status"], "FOUND")
        self.assertEqual(Journal(self.root / "events.sqlite").get("feedback", first["feedback_ref"]), row)

    def test_unknown_reference_and_invalid_feedback_fail_closed(self):
        for ref, failure in (("f"*32, "OFF_TARGET"), ("bad", "OFF_TARGET"),
                             ("f"*32, "invented")):
            with self.subTest(ref=ref, failure=failure), self.assertRaises(ValueError):
                self.journal.feedback(ref, None, failure, "UNKNOWN", None)

    def test_telemetry_failure_does_not_change_successful_result(self):
        with (
            patch.object(self.gateway, "_execute", return_value=({"status": "FOUND"}, "none", [], "NOT_OBSERVED")),
            patch.object(self.journal, "put", side_effect=sqlite3.OperationalError("private")),
        ):
            reply = self.gateway.query("search", "x")
        self.assertEqual(reply["result"], {"status": "FOUND"})
        self.assertEqual(reply["trace_status"], "UNAVAILABLE")

    def test_timeout_and_process_failure_are_not_no_signal(self):
        import subprocess
        for error, kind in ((subprocess.TimeoutExpired("private", 1), "TIMEOUT"),
                            (OSError("private"), "EXECUTION_ERROR")):
            with self.subTest(kind=kind), patch("adapter.subprocess.run", side_effect=error):
                reply = self.gateway.query("search", "x")
                self.assertEqual(reply["result"]["status"], "UNAVAILABLE")
                self.assertEqual(self.journal.get("requests", reply["request_ref"])["failure_layer"], kind)
                self.assertNotIn("private", json.dumps(reply))

    def test_nonzero_structured_cli_failure_preserves_class_not_message(self):
        import subprocess
        process = subprocess.CompletedProcess([], 2, b"", b'{"status":"UNAVAILABLE","code":"UNAVAILABLE_PROJECTION","message":"PRIVATE"}')
        with patch("adapter.subprocess.run", return_value=process):
            reply = self.gateway.query("search", "x")
        self.assertEqual(reply["result"], {"status": "UNAVAILABLE", "code": "UNAVAILABLE_PROJECTION"})
        self.assertEqual(self.journal.get("requests", reply["request_ref"])["failure_layer"], "CLI_ERROR")
        self.assertNotIn("PRIVATE", json.dumps(reply))

    def test_malformed_success_cannot_be_a_semantic_miss(self):
        import subprocess
        process = subprocess.CompletedProcess([], 0, b'{"oops":42}', b"")
        with patch("adapter.subprocess.run", return_value=process):
            reply = self.gateway.query("search", "x")
        self.assertEqual(reply["result"]["status"], "ERROR")

    def test_actual_otel_parent_child_and_correlation_without_text(self):
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
            InMemorySpanExporter,
        )
        provider = TracerProvider()
        self.addCleanup(provider.shutdown)
        exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        self.gateway.tracer = provider.get_tracer("test")
        with patch.object(self.gateway, "_execute", return_value=(
                {"status": "UNKNOWN", "hits": []}, "none", [], "NOT_OBSERVED")):
            reply = self.gateway.query("search", "PRIVATE_QUERY")
        child, root = exporter.get_finished_spans()
        self.assertEqual(root.name, "repo_search.request")
        self.assertEqual(child.name, "repo_search.cli")
        self.assertEqual(child.parent.span_id, root.context.span_id)
        self.assertEqual(root.attributes["repo_search.request_ref"], reply["request_ref"])
        row = self.journal.get("requests", reply["request_ref"])
        self.assertEqual(row["trace_id"], format(root.context.trace_id, "032x"))
        self.assertNotIn("PRIVATE_QUERY", root.to_json() + child.to_json())

    def test_review_includes_failed_queries_and_off_target_feedback_without_notes(self):
        with patch.object(self.gateway, "_execute", return_value=({"status": "UNKNOWN"}, "none", [], "NOT_OBSERVED")):
            miss = self.gateway.query("search", "x")["request_ref"]
        with patch.object(self.gateway, "_execute", return_value=({"status": "FOUND"}, "none", [], "NOT_OBSERVED")):
            found = self.gateway.query("search", "y")["request_ref"]
        feedback = self.journal.feedback(found, None, "OFF_TARGET", "UNKNOWN", "PRIVATE_NOTE")
        review = self.journal.review(10)
        self.assertEqual([r["request_ref"] for r in review["problem_requests"]], [miss])
        self.assertEqual(review["feedback"][0]["feedback_ref"], feedback["feedback_ref"])
        self.assertEqual(review["feedback"][0]["baseline_request_ref"], found)
        self.assertNotIn("PRIVATE_NOTE", json.dumps(review))
        with self.assertRaises(ValueError):
            self.journal.review(101)

    def test_journal_requires_canonical_fixed_filename_in_private_directory(self):
        for path in (self.root / "other.sqlite", Path("events.sqlite"),
                     self.root / ".." / self.root.name / "events.sqlite"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                Journal(path)
        public = self.root / "public"
        public.mkdir(mode=0o755)
        with self.assertRaises(ValueError):
            Journal(public / "events.sqlite")
        alias = self.root / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            Journal(alias / "events.sqlite")

    def test_unconfigured_startup_preserves_offline_orientation(self):
        import subprocess
        payload = {"catalog": {"status": "NOT_CONFIGURED"}, "availability": "NOT_CHECKED",
                   "components": {"turso": {"role": "lexical"}}}
        process = subprocess.CompletedProcess([], 0, json.dumps(payload).encode(), b"")
        with patch("adapter.subprocess.run", return_value=process):
            reply = self.gateway.query("startup")
            self.assertEqual(reply["result"], payload)
            self.assertEqual(self.journal.get("requests", reply["request_ref"])["status"],
                             "NOT_CONFIGURED")

    def test_journal_does_not_recreate_missing_database(self):
        path = self.root / "events.sqlite"
        path.unlink()
        with self.assertRaises(sqlite3.OperationalError):
            self.journal.get("requests", "f" * 32)
        self.assertFalse(path.exists())

    def test_journal_path_special_characters_are_literal(self):
        root = self.root / "state?mode=ro#test"
        root.mkdir(mode=0o700)
        journal = Journal(root / "events.sqlite")
        self.assertEqual(journal.get("requests", "f" * 32), None)
        self.assertTrue((root / "events.sqlite").is_file())

    def test_revision_guard_rejects_drift_before_or_after_query(self):
        import subprocess
        process = subprocess.CompletedProcess([], 0, b'{"status":"FOUND","hits":[]}', b"")
        for revisions, executed in ((["b"*40], False), ([None], False),
                                    (["a"*40, "b"*40], True), (["a"*40, None], True)):
            with self.subTest(revisions=revisions), patch("adapter.subprocess.run", return_value=process) as run:
                self.gateway.revision_probe = lambda pending=revisions: pending.pop(0)
                reply = self.gateway.query("search", "x")
                self.assertEqual(reply["result"], {"status": "UNAVAILABLE", "code": "CLI_REVISION_UNVERIFIED"})
                self.assertEqual(run.called, executed)
                trace = self.journal.get("requests", reply["request_ref"])
                self.assertEqual(trace["failure_layer"], "CLI_RESULT")
                self.assertEqual(trace["status"], "UNAVAILABLE")

    def test_revision_guard_preserves_current_result(self):
        import subprocess
        process = subprocess.CompletedProcess([], 0, b'{"status":"FOUND","hits":[]}', b"")
        self.gateway.revision_probe = lambda: "a"*40
        with patch("adapter.subprocess.run", return_value=process):
            reply = self.gateway.query("search", "x")
        self.assertEqual(reply["result"], {"status": "FOUND", "hits": []})


    def test_transport_failure_metadata_is_retained_and_sanitized(self):
        from adapter import failure_rows

        rows = [
            {"source_id": "a", "code": "TURSO_HTTP_ERROR", "transport_class": "HTTP_RATE_LIMIT",
             "http_status": 429, "elapsed_ms": 31, "message": "PRIVATE", "token": "PRIVATE"},
            {"source_id": "b", "code": "TURSO_HTTP_ERROR", "transport_class": "TIMEOUT",
             "elapsed_ms": 5000},
            {"source_id": "c", "code": "TURSO_HTTP_ERROR", "transport_class": "PRIVATE",
             "http_status": "PRIVATE", "elapsed_ms": -1},
            {"source_id": "d", "code": "TURSO_HTTP_ERROR", "transport_class": "HTTP_AUTH",
             "http_status": 503, "elapsed_ms": True},
        ]
        expected = [
            {"source_id": "a", "code": "TURSO_HTTP_ERROR", "transport_class": "HTTP_RATE_LIMIT",
             "http_status": 429, "elapsed_ms": 31},
            {"source_id": "b", "code": "TURSO_HTTP_ERROR", "transport_class": "TIMEOUT",
             "elapsed_ms": 5000},
            {"source_id": "c", "code": "TURSO_HTTP_ERROR"},
            {"source_id": "d", "code": "TURSO_HTTP_ERROR"},
        ]
        self.assertEqual(failure_rows(rows), expected)
        for kind, status in (("HTTP_AUTH", 401), ("HTTP_AUTH", 403), ("HTTP_SERVER", 503),
                             ("HTTP_OTHER", 404)):
            with self.subTest(kind=kind, status=status):
                row = {"source_id": "a", "code": "TURSO_HTTP_ERROR",
                       "transport_class": kind, "http_status": status, "elapsed_ms": 0}
                self.assertEqual(failure_rows([row]), [row])
        for bad in (True, -1, 1_000_000_001, "PRIVATE"):
            row = {"source_id": "a", "code": "TURSO_HTTP_ERROR",
                   "transport_class": "TIMEOUT", "elapsed_ms": bad}
            self.assertEqual(failure_rows([row]), [{k: v for k, v in row.items() if k != "elapsed_ms"}])
        result = {"status": "DEGRADED", "unavailable": rows, "unavailable_corpora": 4,
                  "searched_corpora": 1, "hits": []}
        with patch.object(self.gateway, "_execute", return_value=(result, "none", [], "NOT_OBSERVED")):
            reply = self.gateway.query("search", "PRIVATE")
        trace = self.journal.get("requests", reply["request_ref"])
        self.assertEqual(trace["lexical_failures"], expected)
        self.assertEqual(trace["status"], "DEGRADED")
        self.assertNotIn("PRIVATE", json.dumps(trace))


    def test_standalone_context_pressure_error_preserved_by_cli_and_journal(self):
        import subprocess
        for reason in ("SHARD_PRESSURE_VETO","SHARD_PRESSURE_UNKNOWN",
                       "SHARD_PRESSURE_SCOPED_ONLY","PRIVATE",["invalid"]):
            error = {"status":"UNAVAILABLE","code":"UNAVAILABLE_POSTGRES_CORPUS",
                     "transport_class":reason,"message":"PRIVATE"}
            process = subprocess.CompletedProcess([],2,b"",json.dumps(error).encode())
            with self.subTest(reason=reason), patch("adapter.subprocess.run",return_value=process):
                reply = self.gateway.query("context","lean:A","sample")
                row = self.journal.get("requests",reply["request_ref"])
                if isinstance(reason,str) and reason.startswith("SHARD_PRESSURE_"):
                    self.assertEqual(reply["result"]["transport_class"],reason)
                    self.assertEqual(row["admission_reason"],reason)
                else:
                    self.assertNotIn("transport_class",reply["result"])
                    self.assertNotIn("admission_reason",row)
                self.assertNotIn("PRIVATE",json.dumps(row))

    def test_pressure_admission_reason_survives_journal_sanitization(self):
        from adapter import failure_rows

        for kind in ("SHARD_PRESSURE_VETO","SHARD_PRESSURE_SCOPED_ONLY","SHARD_PRESSURE_UNKNOWN"):
            row = {"source_id":"sample","code":"UNAVAILABLE_POSTGRES_CORPUS",
                   "transport_class":kind,"elapsed_ms":1,"failure_stage":"ADMISSION","stage_elapsed_ms":0}
            with self.subTest(kind=kind):
                self.assertEqual(failure_rows([{**row,"provider_detail":"private"}]),[row])

    def test_stage_evidence_requires_valid_transport_and_duration(self):
        from adapter import failure_rows

        row = {"source_id": "a", "code": "TURSO_HTTP_ERROR", "transport_class": "TIMEOUT",
               "elapsed_ms": 31, "failure_stage": "FTS_MATCH_RANK", "stage_elapsed_ms": 30}
        self.assertEqual(failure_rows([row]), [row])
        for bad in ({"failure_stage": "PRIVATE"}, {"stage_elapsed_ms": 32},
                    {"stage_elapsed_ms": True}, {"stage_elapsed_ms": -1},
                    {"stage_elapsed_ms": "PRIVATE"}, {"elapsed_ms": None}):
            candidate = {**row, **bad}
            got = failure_rows([candidate])[0]
            self.assertNotIn("failure_stage", got)
            self.assertNotIn("stage_elapsed_ms", got)
        self.assertEqual(failure_rows([{**row, "transport_class": "PRIVATE"}]),
                         [{"source_id": "a", "code": "TURSO_HTTP_ERROR"}])

    def test_retry_receipt_is_typed_and_excludes_private_fields(self):
        from adapter import retry_metadata

        receipt = {"source_id": "poincare-proof-endpoints", "failure_stage": "FTS_MATCH_RANK",
                   "first_transport_class": "TIMEOUT", "first_elapsed_ms": 5000,
                   "second_elapsed_ms": 42, "outcome": "FAILED", "second_code": "TURSO_HTTP_ERROR",
                   "second_transport_class": "HTTP_RATE_LIMIT", "second_http_status": 429}
        self.assertEqual(retry_metadata({**receipt, "message": "PRIVATE"}), {"lexical_retry": receipt})
        for changes in ({"source_id": "other"}, {"failure_stage": "PRIVATE"},
                        {"first_elapsed_ms": True}, {"second_elapsed_ms": -1},
                        {"second_http_status": 503}, {"outcome": "RECOVERED"},
                        {"second_code": "PRIVATE secret"}):
            with self.subTest(changes=changes):
                self.assertEqual(retry_metadata({**receipt, **changes}), {})


if __name__ == "__main__":
    unittest.main()

class PostgresRetrySummaryTests(unittest.TestCase):
    def test_valid_local_retry_summary_and_untrusted_fields(self):
        from adapter import summarize
        result = {"status": "FOUND", "postgres_retry_count": 1,
                  "postgres_observations_status": "COMPLETE", "PRIVATE": "SECRET"}
        payload = summarize("search", result)
        self.assertEqual(payload["postgres_retry_count"], 1)
        self.assertEqual(payload["postgres_observations_status"], "COMPLETE")
        self.assertNotIn("SECRET", str(payload))
        for changes in ({"postgres_retry_count": True}, {"postgres_retry_count": 101},
                        {"postgres_observations_status": "PRIVATE"}):
            self.assertNotIn("postgres_retry_count", summarize("search", {**result, **changes}))
