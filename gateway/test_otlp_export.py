"""One-shot wire protocol tests against a loopback-only fake receiver."""
import json
import threading
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest, ExportTraceServiceResponse,
)

from compact_trace import build_request
from otlp_export import deliver, endpoint_host, prepare, send_configured
from adapter import Journal
from test_compact_trace import REF, fixture


class WireTests(unittest.TestCase):
    def exchange(self, status, response):
        observed = []

        class Receiver(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                observed.append((self.path, self.headers["Content-Type"],
                                 self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(status)
                self.send_header("Content-Type", "application/x-protobuf")
                self.end_headers()
                self.wfile.write(response)

        request, _ = build_request(fixture(), REF)
        with HTTPServer(("127.0.0.1", 0), Receiver) as server:
            worker = threading.Thread(target=server.handle_request)
            worker.start()
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            try:
                result = deliver(connection, request.SerializeToString(), "Basic synthetic")
            finally:
                connection.close()
                worker.join(timeout=4)
        self.assertEqual(len(observed), 1)
        path, mime, body = observed[0]
        self.assertEqual(path, "/otlp/v1/traces")
        self.assertEqual(mime, "application/x-protobuf")
        self.assertEqual(ExportTraceServiceRequest.FromString(body), request)
        return result

    def test_wire_success_and_partial(self):
        self.assertEqual(self.exchange(200, b"")["delivery"], "ACCEPTED_NOT_VERIFIED")
        response = ExportTraceServiceResponse()
        response.partial_success.rejected_spans = 1
        response.partial_success.error_message = "PRIVATE_RESPONSE"
        result = self.exchange(200, response.SerializeToString())
        self.assertEqual(result["delivery"], "PARTIAL")
        self.assertEqual(result["rejected_spans"], 1)
        self.assertNotIn("PRIVATE_RESPONSE", json.dumps(result))
        response.partial_success.rejected_spans = 0
        self.assertEqual(self.exchange(200, response.SerializeToString())["delivery"],
                         "ACCEPTED_WITH_WARNING_NOT_VERIFIED")

    def test_non_success_is_not_retried_or_followed(self):
        self.assertEqual(self.exchange(403, b"")["delivery"], "REJECTED")
        self.assertEqual(self.exchange(503, b"")["delivery"], "UNKNOWN")
        self.assertEqual(self.exchange(302, b"")["delivery"], "UNKNOWN")
        self.assertEqual(self.exchange(200, b"\xff")["delivery"], "UNKNOWN")

    def test_destination_requires_grafana_https_otlp(self):
        self.assertEqual(endpoint_host("https://otlp-gateway-prod-eu-west-2.grafana.net/otlp/v1/traces"),
                         "otlp-gateway-prod-eu-west-2.grafana.net")
        for value in ("http://otlp-gateway-test.grafana.net/otlp/v1/traces",
                      "https://otlp-gateway-test.grafana.net.example.org/otlp/v1/traces",
                      "https://otlp-gateway-test.grafana.net/otlp/v1/traces?x=1",
                      "https://other.grafana.net/otlp/v1/traces"):
            with self.assertRaises(ValueError):
                endpoint_host(value)

    def test_prepare_reads_exact_private_journal_and_never_sends(self):
        with TemporaryDirectory() as tmp:
            state = Path(tmp)
            rows = fixture()
            attrs = rows[-1]["attributes"]
            attrs["repo_search.journal_status"] = "RECORDED"
            attrs["repo_search.cli_revision"] = "a" * 40
            record = {"trace_id": rows[-1]["context"]["trace_id"][2:],
                      "status": "DEGRADED", "cli_revision": "a" * 40,
                      "stage_summary": json.loads(attrs["repo_search.stage_summary"])}
            journal = Journal(state / "events.sqlite")
            journal.put("requests", REF, record)
            path = state / "spans.jsonl"
            path.write_text("".join(json.dumps(r)+"\n" for r in rows))
            path.chmod(0o600)
            before = path.read_bytes()
            payload, receipt = prepare(state, REF)
            self.assertEqual(receipt["delivery"], "NOT_REQUESTED")
            self.assertEqual(receipt["exported_spans"], 10)
            self.assertNotIn(b"PRIVATE", payload)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(journal.get("requests", REF), record)
            path.write_text("".join(json.dumps(r)+"\n" for r in rows[1:]))
            with self.assertRaises(ValueError):
                prepare(state, REF)

    def test_unconfigured_remote_send_does_not_open_connection(self):
        with patch.dict("os.environ", {}, clear=True), patch("otlp_export.http.client.HTTPSConnection") as conn:
            with self.assertRaises(ValueError):
                send_configured(b"data")
            conn.assert_not_called()
