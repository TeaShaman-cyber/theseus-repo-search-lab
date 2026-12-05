import json
import unittest
import urllib.request
from unittest.mock import MagicMock, patch

from theseus_repo_search.errors import RepoSearchError, transport_phase
from theseus_repo_search.http_json import request_json


class LexicalObservationsTests(unittest.TestCase):
    def request(self):
        return request_json(urllib.request.Request("https://fixture.invalid/private"),
                            timeout=5, transport_code="TURSO_HTTP_ERROR",
                            invalid_code="INVALID", service="Turso")

    def test_success_and_timeout_have_distinct_http_boundaries(self):
        from theseus_repo_search.lexical_observations import capture_lexical_attempts

        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b'{"PRIVATE":1}'
        with capture_lexical_attempts() as capture:
            with (
                capture.attempt("good", "a"*64, "reader"),
                transport_phase("FTS_MATCH_RANK"),
                patch("urllib.request.urlopen", return_value=response),
            ):
                self.assertEqual(self.request(), {"PRIVATE": 1})
            with (
                self.assertRaises(RepoSearchError),
                capture.attempt("bad", "b"*64, "reader"),
                transport_phase("FTS_MATCH_RANK"),
                patch("urllib.request.urlopen", side_effect=TimeoutError("PRIVATE")),
            ):
                self.request()
            result = capture.receipt()
        self.assertEqual(result["status"], "COMPLETE")
        self.assertEqual(result["started"], 2)
        good, bad = result["attempts"]
        self.assertEqual(good["outcome"], "OK")
        self.assertEqual(bad["outcome"], "ERROR")
        self.assertEqual(good["phases"][0]["stage"], "FTS_MATCH_RANK")
        self.assertEqual(bad["phases"][0]["outcome"], "ERROR")
        self.assertEqual([x["boundary"] for x in good["http"][0]["boundaries"]],
                         ["OPEN_HEADERS", "READ_BODY", "DECODE_JSON"])
        self.assertEqual(bad["http"][0]["transport_class"], "TIMEOUT")
        self.assertEqual(bad["http"][0]["timeout_ms"], 5000)
        self.assertEqual([x["boundary"] for x in bad["http"][0]["boundaries"]], ["OPEN_HEADERS"])
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertNotIn("fixture.invalid", json.dumps(result))

    def test_body_failure_preserves_completed_header_observation(self):
        from theseus_repo_search.lexical_observations import capture_lexical_attempts

        response = MagicMock()
        response.__enter__.return_value = response
        response.read.side_effect = TimeoutError("PRIVATE")
        with capture_lexical_attempts() as capture:
            with (
                self.assertRaises(RepoSearchError),
                capture.attempt("fixture", "a"*64, "reader"),
                patch("urllib.request.urlopen", return_value=response),
            ):
                self.request()
            row = capture.receipt()["attempts"][0]["http"][0]
        self.assertEqual(row["transport_class"], "TIMEOUT")
        self.assertEqual([(x["boundary"], x["outcome"]) for x in row["boundaries"]],
                         [("OPEN_HEADERS", "OK"), ("READ_BODY", "ERROR")])

    def test_caps_are_explicit_and_nested_capture_is_isolated(self):
        from theseus_repo_search.lexical_observations import capture_lexical_attempts

        with capture_lexical_attempts(max_attempts=1, max_http=1) as outer:
            with outer.attempt("first", "a"*64, "reader"):
                response = MagicMock()
                response.__enter__.return_value = response
                response.read.return_value = b"{}"
                with patch("urllib.request.urlopen", return_value=response):
                    self.request()
                    self.request()
                with capture_lexical_attempts() as inner:
                    self.assertEqual(inner.receipt()["started"], 0)
                    with inner.attempt("inner", "b"*64, "reader"):
                        pass
                self.assertEqual(inner.receipt()["started"], 1)
            with outer.attempt("second", "c"*64, "reader"):
                pass
            receipt = outer.receipt()
        self.assertEqual(receipt["status"], "TRUNCATED")
        self.assertEqual(receipt["started"], 2)
        self.assertEqual(len(receipt["attempts"]), 1)
        self.assertEqual(receipt["attempts"][0]["http_started"], 2)
        self.assertEqual(len(receipt["attempts"][0]["http"]), 1)

    def test_parallel_catalog_attempts_are_attributed_and_do_not_leak(self):
        from pathlib import Path
        from threading import Barrier

        from theseus_repo_search.accepted_catalog import load_accepted_catalog
        from theseus_repo_search.lexical_observations import capture_lexical_attempts
        from theseus_repo_search.turso_query import search_reader_catalog

        catalog = load_accepted_catalog(Path(__file__).resolve().parents[1] / "producer/accepted-corpora.json")
        from dataclasses import replace
        catalog = replace(catalog, corpora=catalog.corpora[:2])
        barrier = Barrier(2)

        def reader(item):
            barrier.wait(timeout=5)
            if item == catalog.corpora[0]:
                raise RepoSearchError("TURSO_HTTP_ERROR", "PRIVATE", transport_class="TIMEOUT")
            raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "PRIVATE")

        with capture_lexical_attempts() as capture:
            result = search_reader_catalog(catalog, reader, query="x", workers=2)
            observed = capture.receipt()
        self.assertEqual(len(result.unavailable_corpora), 2)
        self.assertEqual(observed["status"], "COMPLETE")
        self.assertEqual({row["source_id"]: row["artifact_identity"] for row in observed["attempts"]},
                         {item.source_id: item.artifact_identity for item in catalog.corpora})
        self.assertEqual({row["outcome"] for row in observed["attempts"]}, {"ERROR"})
        self.assertEqual({row["local_in_flight"] for row in observed["attempts"]}, {1, 2})
        self.assertEqual({row["phases"][0]["stage"] for row in observed["attempts"]}, {"CONNECT_IDENTITY"})
        self.assertNotIn("PRIVATE", json.dumps(observed))

    def test_capture_window_is_explicit_finite_and_fail_closed(self):
        from theseus_repo_search.lexical_observations import capture_window_open

        for value in (None, "", "1", "1000:2801", "1100:1000", "0:999999999999",
                      "PRIVATE:1000", "1000:1100:1200"):
            self.assertFalse(capture_window_open(value, 1050))
        self.assertTrue(capture_window_open("1000:1100", 1000))
        self.assertTrue(capture_window_open("1000:1100", 1099))
        self.assertFalse(capture_window_open("1000:1100", 1100))
        self.assertFalse(capture_window_open("1000:1100", 999))
