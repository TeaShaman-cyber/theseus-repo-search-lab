import http.client
import io
import socket
import ssl
import unittest
import urllib.error
import urllib.request
from dataclasses import asdict
from unittest.mock import patch

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.http_json import request_json
from theseus_repo_search.multicorpus import federate_search


class TransportDiagnosticsTests(unittest.TestCase):
    def send(self, error):
        with patch("urllib.request.urlopen", side_effect=error) as send:
            with self.assertRaises(RepoSearchError) as caught:
                request_json(urllib.request.Request("https://fixture.invalid"),
                             timeout=1, transport_code="TURSO_HTTP_ERROR",
                             invalid_code="INVALID", service="Turso",
                             auth_code="UNAVAILABLE_TURSO_AUTH")
            send.assert_called_once()
        return caught.exception

    def test_transport_classification_without_raw_messages(self):
        for error, kind in (
            (TimeoutError("PRIVATE"), "TIMEOUT"),
            (urllib.error.URLError(socket.gaierror(-2, "PRIVATE")), "DNS"),
            (urllib.error.URLError(ssl.SSLError("PRIVATE")), "TLS"),
            (ConnectionRefusedError("PRIVATE"), "CONNECTION_REFUSED"),
            (ConnectionResetError("PRIVATE"), "CONNECTION_RESET"),
            (http.client.RemoteDisconnected("PRIVATE"), "HTTP_DISCONNECTED"),
            (http.client.BadStatusLine("PRIVATE"), "HTTP_PROTOCOL"),
            (urllib.error.URLError("PRIVATE"), "OTHER_IO"),
        ):
            with self.subTest(kind=kind):
                exc = self.send(error)
                self.assertEqual(exc.code, "TURSO_HTTP_ERROR")
                self.assertEqual(exc.transport_class, kind)
                self.assertIsNone(exc.http_status)
                self.assertNotIn("PRIVATE", str(exc))

    def test_http_status_is_observation_not_provider_attribution(self):
        for status, kind, code in (
            (401, "HTTP_AUTH", "UNAVAILABLE_TURSO_AUTH"),
            (403, "HTTP_AUTH", "UNAVAILABLE_TURSO_AUTH"),
            (429, "HTTP_RATE_LIMIT", "TURSO_HTTP_ERROR"),
            (503, "HTTP_SERVER", "TURSO_HTTP_ERROR"),
            (404, "HTTP_OTHER", "TURSO_HTTP_ERROR"),
        ):
            with self.subTest(status=status):
                exc = self.send(urllib.error.HTTPError("https://fixture.invalid", status,
                                    "PRIVATE", {}, io.BytesIO(b"PRIVATE")))
                self.assertEqual((exc.code, exc.transport_class, exc.http_status), (code, kind, status))
                self.assertNotIn("PRIVATE", str(exc))

    def test_failed_corpus_preserves_class_and_worker_time_not_queue_time(self):
        def fail():
            raise self.send(TimeoutError("PRIVATE"))
        with patch("theseus_repo_search.multicorpus.time.monotonic_ns", side_effect=[1000000, 26000000, 30000000]):
            result = federate_search((("bad", fail), ("good", list)), (),
                                     catalog_sha256="a"*64, limit=1)
        self.assertEqual(result.searched_corpora, 1)
        row = result.unavailable_corpora[0]
        self.assertEqual(row.source_id, "bad")
        self.assertEqual(row.transport_class, "TIMEOUT")
        self.assertEqual(row.elapsed_ms, 25)
        self.assertIsNone(row.http_status)


    def test_wire_payload_preserves_failure_diagnostics_without_changing_coverage(self):
        from argparse import Namespace

        from theseus_repo_search.cli import _multicorpus_payload

        def fail():
            raise self.send(urllib.error.HTTPError("https://fixture.invalid", 429,
                                                   "PRIVATE", {}, io.BytesIO(b"PRIVATE")))
        result = federate_search((("bad", fail), ("good", list)), (),
                                 catalog_sha256="a"*64, limit=1)
        payload = _multicorpus_payload(Namespace(query="fixture", mode="evidence",
                                                source_id=None, limit=1), result)
        self.assertEqual(payload["status"], "DEGRADED")
        self.assertEqual(payload["searched_corpora"], 1)
        self.assertEqual(payload["unavailable_corpora"], 1)
        row = payload["unavailable"][0]
        self.assertEqual(row, {k: v for k, v in asdict(result.unavailable_corpora[0]).items() if v is not None})
        self.assertEqual(row["transport_class"], "HTTP_RATE_LIMIT")
        self.assertEqual(row["http_status"], 429)
        self.assertGreaterEqual(row["elapsed_ms"], 0)
        self.assertNotIn("PRIVATE", row["message"])

    def test_nested_phase_retains_inner_observation(self):
        from theseus_repo_search.errors import transport_phase

        error = RepoSearchError("TURSO_HTTP_ERROR", "Turso transport failure", transport_class="TIMEOUT")
        with (
            patch("theseus_repo_search.errors.time.monotonic_ns", side_effect=[1000000, 2000000, 6000000]),
            self.assertRaises(RepoSearchError) as caught,
            transport_phase("CONNECT_IDENTITY"),
            transport_phase("PROVENANCE"),
        ):
            raise error
        self.assertIs(caught.exception, error)
        self.assertEqual(error.failure_stage, "PROVENANCE")
        self.assertEqual(error.stage_elapsed_ms, 4)

    def test_nontransport_error_not_mislabeled(self):
        from theseus_repo_search.errors import transport_phase

        error = RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "fixture")
        with self.assertRaises(RepoSearchError) as caught, transport_phase("PROVENANCE"):
            raise error
        self.assertIs(caught.exception, error)
        self.assertIsNone(error.failure_stage)
        self.assertIsNone(error.stage_elapsed_ms)
