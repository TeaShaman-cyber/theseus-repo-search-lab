import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "gateway"))
from heartbeat import EXPECTED, QUERY, SCHEDULE, run_controls, valid_dispatch


class HeartbeatTests(unittest.TestCase):
    def test_valid_dispatch_only_accepts_our_schedule(self):
        headers = {"ce-specversion": "1.0", "ce-type": "com.vercel.schedule.v1beta",
                   "ce-vssschedulename": SCHEDULE, "ce-vssnamespace": "default",
                   "ce-id": "schx_fixture"}
        self.assertTrue(valid_dispatch(headers))
        self.assertFalse(valid_dispatch({}))
        self.assertFalse(valid_dispatch(dict(headers, **{"ce-vssschedulename": "other"})))

    def test_both_real_reads_match_fixture(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE controls (id TEXT, rank REAL)")
        conn.executemany("INSERT INTO controls VALUES (?,?)", EXPECTED)
        class Reader:
            def execute(self, sql, params):
                if params != (QUERY,):
                    raise AssertionError("unexpected query")
                return conn.execute("SELECT id,rank FROM controls")
        results = run_controls(Reader())
        self.assertEqual([r["status"] for r in results], ["PASS", "PASS"])
        self.assertTrue(all(r["elapsed_ms"] >= 0 for r in results))

    def test_bad_result_is_not_healthy(self):
        conn = Mock()
        conn.execute.return_value.fetchall.return_value = []
        self.assertEqual([r["status"] for r in run_controls(conn)], ["MISMATCH", "MISMATCH"])

    def test_transport_error_does_not_hide_second_sample(self):
        from theseus_repo_search.errors import RepoSearchError
        conn = Mock()
        conn.execute.side_effect = [RepoSearchError("TURSO_HTTP_ERROR", "private"),
                                    Mock(**{"fetchall.return_value": list(EXPECTED)})]
        results = run_controls(conn)
        self.assertEqual([r["status"] for r in results], ["UNAVAILABLE", "PASS"])
        self.assertNotIn("private", str(results))

    def test_telemetry_distinguishes_failed_probe_and_delivery(self):
        from unittest.mock import patch

        from heartbeat import execute_heartbeat
        from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
            ExportTraceServiceRequest,
        )

        samples = [{"sample": "first", "status": "UNAVAILABLE", "elapsed_ms": 5000},
                   {"sample": "repeat", "status": "PASS", "elapsed_ms": 50}]
        sender = Mock(return_value={"delivery": "ACCEPTED_NOT_VERIFIED"})
        with patch("heartbeat.probe", return_value=samples), patch("heartbeat.configured_sender", return_value=sender):
            receipt = execute_heartbeat("fixture-run")
        self.assertEqual(receipt["status"], "DEGRADED")
        self.assertEqual(receipt["telemetry_status"], "ACCEPTED_NOT_VERIFIED")
        payload = sender.call_args.args[0]
        self.assertNotIn(b"fixture-run", payload)
        span = ExportTraceServiceRequest.FromString(payload).resource_spans[0].scope_spans[0].spans[0]
        self.assertEqual(span.trace_id.hex(), receipt["trace_id"])
        self.assertEqual(span.status.code, 2)

    def test_changed_catalog_does_not_read_provider(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from heartbeat import SOURCE, probe

        from theseus_repo_search.errors import RepoSearchError
        with (patch("heartbeat.load_catalog", return_value=SimpleNamespace(corpora=[
                SimpleNamespace(source_id=SOURCE, artifact_identity="other")])),
              patch("heartbeat.TursoGroupReader") as reader,
              self.assertRaises(RepoSearchError)):
            probe()
        reader.assert_not_called()

    def test_missing_telemetry_does_not_turn_failed_probe_into_pass(self):
        from unittest.mock import patch

        from heartbeat import execute_heartbeat

        from theseus_repo_search.errors import RepoSearchError
        with (patch("heartbeat.probe", side_effect=RepoSearchError("BLOCKED_HEARTBEAT_PIN", "private")),
              patch("heartbeat.configured_sender", return_value=None)):
            receipt = execute_heartbeat("fixture-run")
        self.assertEqual(receipt["status"], "BLOCKED")
        self.assertEqual(receipt["telemetry_status"], "NOT_CONFIGURED")
        self.assertNotIn("private", str(receipt))

    def test_handler_accepts_only_valid_event_and_reports_health(self):
        from unittest.mock import patch

        from heartbeat_entry import handler

        request = Mock()
        request.headers = {}
        handler.do_POST(request)
        request.send_error.assert_called_once_with(400, "Invalid schedule event")
        request.headers = {"ce-specversion": "1.0", "ce-type": "com.vercel.schedule.v1beta",
                           "ce-vssschedulename": SCHEDULE, "ce-vssnamespace": "default",
                           "ce-id": "fixture"}
        for status, code in (("PASS", 200), ("DEGRADED", 503)):
            request.reset_mock()
            with patch("heartbeat_entry.execute_heartbeat", return_value={"status": status}) as run:
                handler.do_POST(request)
            run.assert_called_once_with("fixture")
            request.send_response.assert_called_once_with(code)
            request.end_headers.assert_called_once()

    def test_probe_reuses_catalog_bound_reader(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from heartbeat import PIN, SOURCE, probe

        item = SimpleNamespace(source_id=SOURCE, artifact_identity=PIN)
        reader = Mock()
        reader.return_value.execute.return_value.fetchall.return_value = list(EXPECTED)
        with (patch("heartbeat.load_catalog", return_value=SimpleNamespace(corpora=[item])),
              patch("heartbeat.TursoGroupReader", return_value=reader),
              patch("heartbeat.verify_corpus_connection", side_effect=lambda item, conn: conn)):
            samples = probe()
        self.assertEqual([s["status"] for s in samples], ["PASS", "PASS"])

    def test_delivery_failure_does_not_claim_telemetry_success(self):
        from unittest.mock import patch

        from heartbeat import execute_heartbeat

        samples = [{"sample": name, "status": "PASS", "elapsed_ms": 50} for name in ("first", "repeat")]
        for sender in (Mock(side_effect=OSError("private")), Mock(return_value={"delivery": "unexpected"})):
            with patch("heartbeat.probe", return_value=samples), patch("heartbeat.configured_sender", return_value=sender):
                receipt = execute_heartbeat("fixture")
            self.assertEqual(receipt["status"], "PASS")
            self.assertEqual(receipt["telemetry_status"], "UNKNOWN")
            self.assertNotIn("private", str(receipt))
