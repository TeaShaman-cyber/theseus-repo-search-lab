"""One-shot wire protocol tests against a loopback-only fake receiver."""
import json
import base64
import subprocess
from urllib.parse import quote
import sqlite3
import io
from contextlib import redirect_stdout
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
from otlp_export import deliver, endpoint_host, prepare, send_configured, main, send_keyring
from adapter import Journal
from test_compact_trace import REF, fixture


class WireTests(unittest.TestCase):
    def exchange(self, status, response, mime='application/x-protobuf'):
        observed = []

        class Receiver(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                observed.append((self.path, self.headers["Content-Type"],
                                 self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(status)
                self.send_header("Content-Type", mime)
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

    def test_generic_success_is_not_otlp_acknowledgement(self):
        self.assertEqual(self.exchange(200, b"", "text/html")["delivery"], "UNKNOWN")

    def test_standard_base64_token_characters(self):
        with patch.dict("os.environ", {"REPO_SEARCH_OTLP_ENDPOINT":
                "https://otlp-gateway-test.grafana.net/otlp/v1/traces",
                "REPO_SEARCH_OTLP_INSTANCE_ID": "123",
                "REPO_SEARCH_OTLP_TOKEN": "glc_synthetic+example/=="}, clear=True):
            with patch("otlp_export.http.client.HTTPSConnection"), patch("otlp_export.deliver",
                    return_value={"delivery": "ACCEPTED_NOT_VERIFIED"}) as send:
                self.assertEqual(send_configured(b"data")["delivery"], "ACCEPTED_NOT_VERIFIED")
                self.assertTrue(send.called)

    def test_sqlite_error_returns_sanitized_blocked_receipt(self):
        with patch("sys.argv", ["otlp_export.py", REF]), patch(
                "otlp_export.prepare", side_effect=sqlite3.DatabaseError("PRIVATE")):
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(), 2)
            self.assertEqual(json.loads(out.getvalue())["delivery"], "BLOCKED")
            self.assertNotIn("PRIVATE", out.getvalue())

    def test_large_valid_local_span_line_can_be_compacted(self):
        with TemporaryDirectory() as tmp:
            state = Path(tmp)
            rows = fixture()
            attrs = rows[-1]["attributes"]
            attrs["repo_search.journal_status"] = "RECORDED"
            attrs["repo_search.cli_revision"] = "a" * 40
            attrs["repo_search.graph_failures"] = "PRIVATE" * 20000
            Journal(state / "events.sqlite").put("requests", REF, {
                "trace_id": rows[-1]["context"]["trace_id"][2:],
                "status": "DEGRADED", "cli_revision": "a" * 40,
                "stage_summary": json.loads(attrs["repo_search.stage_summary"])})
            path = state / "spans.jsonl"
            path.write_text("".join(json.dumps(r)+"\n" for r in rows))
            path.chmod(0o600)
            payload, _ = prepare(state, REF)
            self.assertNotIn(b"PRIVATE", payload)

    def test_existing_keyring_header_is_decoded_for_exact_stack(self):
        token = "glc_synthetic+example/=="
        auth = "Basic " + base64.b64encode(("1891821:"+token).encode()).decode()
        secret = ("Authorization="+quote(auth,safe="")+"\n").encode()
        with patch("otlp_export.subprocess.run", return_value=subprocess.CompletedProcess(
                [],0,stdout=secret,stderr=b"")) as lookup, patch(
                "otlp_export.http.client.HTTPSConnection") as conn, patch(
                "otlp_export.deliver",return_value={"delivery":"ACCEPTED_NOT_VERIFIED"}) as send:
            self.assertEqual(send_keyring(b"data")["delivery"],"ACCEPTED_NOT_VERIFIED")
            self.assertEqual(lookup.call_args.args[0],["secret-tool","lookup","app","theseus",
                             "credential","session-search-grafana-otlp"])
            conn.assert_called_once_with("otlp-gateway-prod-eu-west-2.grafana.net",timeout=5)
            self.assertEqual(send.call_args.args[2],auth)

    def test_keyring_wrong_instance_or_invalid_header_cannot_send(self):
        for raw in (b"PRIVATE", b"Authorization=Bearer%20PRIVATE",
                    b"Authorization=Basic%20"+base64.b64encode(b"123:glc_synthetic_example"),
                    b"Authorization=Basic%20PRIVATE"):
            with patch("otlp_export.subprocess.run",return_value=subprocess.CompletedProcess(
                    [],0,stdout=raw,stderr=b"")), patch(
                    "otlp_export.http.client.HTTPSConnection") as conn:
                with self.assertRaises(ValueError):
                    send_keyring(b"data")
                conn.assert_not_called()

    def test_dry_run_never_loads_keyring(self):
        with patch("sys.argv",["otlp_export.py",REF]), patch(
                "otlp_export.prepare",return_value=(b"data",{"delivery":"NOT_REQUESTED"})), patch(
                "otlp_export.subprocess.run") as lookup, redirect_stdout(io.StringIO()):
            self.assertEqual(main(),0)
            lookup.assert_not_called()

    def test_empty_existing_database_is_not_initialized_by_export(self):
        with TemporaryDirectory() as tmp:
            state = Path(tmp)
            db = state / "events.sqlite"
            db.touch(mode=0o600)
            before = db.read_bytes()
            with patch("sys.argv", ["otlp_export.py", REF]), patch(
                    "otlp_export.Path.home", return_value=state), patch(
                    "otlp_export.prepare", side_effect=lambda _, ref: prepare(state, ref)):
                with redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main(), 2)
                self.assertEqual(json.loads(out.getvalue())["delivery"], "BLOCKED")
            self.assertEqual(db.read_bytes(), before)

    def test_corrupt_span_attributes_are_sanitized(self):
        with TemporaryDirectory() as tmp:
            state = Path(tmp)
            Journal(state / "events.sqlite").put("requests", REF, {"trace_id": "1"*32})
            path = state / "spans.jsonl"
            path.write_text('{"attributes":null}\n')
            path.chmod(0o600)
            with patch("sys.argv", ["otlp_export.py", REF]), patch(
                    "otlp_export.prepare", side_effect=lambda _, ref: prepare(state, ref)):
                with redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main(), 2)
                self.assertEqual(json.loads(out.getvalue())["delivery"], "BLOCKED")
