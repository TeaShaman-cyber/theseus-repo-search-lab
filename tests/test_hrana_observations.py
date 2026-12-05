"""Optional server-reported metrics must not alter decoded retrieval."""
import io
import json
import unittest
from unittest.mock import patch

from test_turso_group_reader import CATALOG, ITEM, SUFFIX

from theseus_repo_search.lexical_observations import capture_lexical_attempts
from theseus_repo_search.turso_group_reader import TursoGroupReader
from theseus_repo_search.turso_materializer import TursoHttpClient


def payload(stats):
    return {"results": [
        {"type": "ok", "response": {"type": "execute", "result": {
            "cols": [{}], "rows": [[{"type": "text", "value": "PRIVATE"}]], **stats}}},
        {"type": "ok", "response": {"type": "close"}},
    ], "baton": "PRIVATE_BATON"}


class HranaObservationsTests(unittest.TestCase):
    def observe(self, stats, route="reader"):
        response = io.BytesIO(json.dumps(payload(stats)).encode())
        with (
            capture_lexical_attempts() as capture,
            capture.attempt("fixture", "a"*64, route),
            patch("urllib.request.build_opener") as build,
            patch("urllib.request.urlopen", return_value=response),
        ):
            build.return_value.open.return_value = response
            if route == "reader":
                rows = TursoGroupReader(CATALOG, hostname_suffix=SUFFIX, token="PRIVATE_TOKEN")(ITEM).execute("SELECT 1").fetchall()
            else:
                client = TursoHttpClient(organization="fixture")
                rows = client.query_rows("fixture.invalid", "PRIVATE_TOKEN", "SELECT 1")
        self.assertEqual(rows, [("PRIVATE",)])
        receipt = capture.receipt()
        self.assertNotIn("PRIVATE", json.dumps(receipt))
        return receipt["attempts"][0]["http"][0]

    def test_both_read_routes_keep_valid_optional_statistics(self):
        for route in ("reader", "per-database"):
            with self.subTest(route=route):
                row = self.observe({"query_duration_ms": 1405.387, "rows_read": 34023,
                                    "rows_written": 0}, route)
                self.assertEqual(row["provider_statement_stats"], {
                    "query_duration_ms": 1405.387, "rows_read": 34023, "rows_written": 0})

    def test_absence_and_malformed_stats_do_not_change_query_outcome(self):
        for stats in ({}, {"query_duration_ms": True, "rows_read": "PRIVATE",
                            "rows_written": -1},
                      {"query_duration_ms": 10**400, "rows_read": 2**64, "rows_written": False}):
            with self.subTest(stats=stats):
                self.assertNotIn("provider_statement_stats", self.observe(stats))
        self.assertEqual(self.observe({"query_duration_ms": -1, "rows_read": 0})[
            "provider_statement_stats"], {"rows_read": 0})

    def test_only_explicit_statement_response_is_observed(self):
        import urllib.request

        from theseus_repo_search.http_json import request_json
        response = io.BytesIO(json.dumps(payload({"rows_read": 3})).encode())
        with (
            capture_lexical_attempts() as capture,
            capture.attempt("fixture", "a"*64, "reader"),
            patch("urllib.request.urlopen", return_value=response),
        ):
            request_json(urllib.request.Request("https://fixture.invalid"), timeout=1,
                         transport_code="TRANSPORT", invalid_code="INVALID", service="fixture")
        self.assertNotIn("provider_statement_stats", capture.receipt()["attempts"][0]["http"][0])

    def test_nonfinite_and_non_statement_envelopes(self):
        from theseus_repo_search.lexical_observations import statement_stats
        for duration in (float("nan"), float("inf"), -float("inf"), None, "1.2"):
            with self.subTest(duration=duration):
                self.assertEqual(statement_stats(payload({"query_duration_ms": duration})), {})
        valid = payload({"rows_read": 7})
        valid["results"][1]["extra"] = "PRIVATE"
        self.assertEqual(statement_stats(valid), {"rows_read": 7})
        for invalid in (None, [], {}, {"results": []}, {"results": [None, None]},
                        {"results": [valid["results"][0], {"type": "error"}]},
                        {"results": [valid["results"][0], valid["results"][0], valid["results"][1]]}):
            with self.subTest(invalid=invalid):
                self.assertEqual(statement_stats(invalid), {})

    def test_timeout_and_truncation_cannot_inherit_prior_statistics(self):
        response = io.BytesIO(json.dumps(payload({"rows_read": 7})).encode())
        client = TursoHttpClient(organization="fixture")
        from theseus_repo_search.errors import RepoSearchError
        with (
            capture_lexical_attempts(max_http=2) as capture,
            capture.attempt("fixture", "a"*64, "per-database"),
            patch("urllib.request.urlopen", side_effect=[response, TimeoutError("PRIVATE"),
                io.BytesIO(json.dumps(payload({"rows_read": 9})).encode())]),
        ):
            self.assertEqual(client.query_rows("fixture.invalid", "PRIVATE_TOKEN", "SELECT 1"), [("PRIVATE",)])
            with self.assertRaises(RepoSearchError):
                client.query_rows("fixture.invalid", "PRIVATE_TOKEN", "SELECT 1")
            self.assertEqual(client.query_rows("fixture.invalid", "PRIVATE_TOKEN", "SELECT 1"), [("PRIVATE",)])
        receipt = capture.receipt()
        self.assertEqual(receipt["status"], "TRUNCATED")
        calls = receipt["attempts"][0]["http"]
        self.assertEqual(calls[0]["provider_statement_stats"], {"rows_read": 7})
        self.assertEqual(calls[1]["transport_class"], "TIMEOUT")
        self.assertNotIn("provider_statement_stats", calls[1])
        self.assertNotIn("PRIVATE", json.dumps(receipt))
