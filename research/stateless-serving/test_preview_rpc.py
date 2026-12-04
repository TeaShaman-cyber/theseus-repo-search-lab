"""Offline contracts for the historical Preview verifiers."""
import importlib
import os
import unittest
from unittest.mock import patch

MODULES = (
    'verify_full_preview', 'verify_graph_trace_preview',
    'verify_journal_preview', 'verify_preview', 'verify_trace_preview',
)


class PreviewImportTests(unittest.TestCase):
    def test_import_neither_requires_credentials_nor_opens_network(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch('urllib.request.build_opener', side_effect=AssertionError('no transport on import')),
            patch('urllib.request.urlopen', side_effect=AssertionError('no network')),
        ):
            for name in MODULES:
                with self.subTest(name=name):
                    module = importlib.import_module(name)
                    self.assertTrue(callable(module.verify))
                    self.assertTrue(callable(module.main))


class FixtureClient:
    """Strictly in-memory scenario; no HTTP client or external service."""

    def __init__(self, replies, tools=()):
        self.replies = list(replies)
        self.tools = tools
        self.count = 0

    def initialize(self, name):
        self.count += 1
        return {"serverInfo": {"name": "Repo Search prepared-split research canary"}}

    def rpc(self, method, params):
        if method != "tools/list" or params:
            raise AssertionError("unexpected method")
        self.count += 1
        return {"tools": [{"name": name} for name in self.tools]}

    def call(self, name, args):
        expected, result = self.replies.pop(0)
        if name != expected:
            raise AssertionError("unexpected scenario call")
        self.count += 1
        return result


class PreviewScenarioTests(unittest.TestCase):
    def setUp(self):
        self.trace = "a" * 32
        self.ref = "b" * 32
        self.record = {
            "journal_status": "RECORDED",
            "request_ref": self.ref,
            "trace_id": self.trace,
            "telemetry_status": "ACCEPTED_NOT_VERIFIED",
        }
        self.tools = ("repo_search", "repo_graph_search", "repo_discover",
                      "repo_context", "repo_request_get")
        self.graph = {
            **self.record, "status": "DEGRADED", "lexical_status": "FOUND",
            "graph_status": "UNAVAILABLE", "hits": [{"name": "fixture"}],
        }

    def run_scenario(self, module, replies, tools=()):
        import contextlib
        import io
        import json

        client = FixtureClient(replies, tools)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            module.verify(client)
        self.assertEqual(client.replies, [])
        self.assertEqual(json.loads(output.getvalue().splitlines()[-1])["status"], "PASS")

    def test_trace_acceptance(self):
        import verify_trace_preview

        self.run_scenario(verify_trace_preview, [
            ("portable_search", {**self.record, "status": "UNKNOWN",
                                 "telemetry_status": "NOT_CONFIGURED"}),
            ("repo_request_get", {"record": {
                "trace_id": self.trace, "status": "UNKNOWN",
                "prepared_query_ns": 10, "cli_revision": "c" * 40,
            }}),
        ])

    def test_graph_trace_acceptance(self):
        import verify_graph_trace_preview

        self.run_scenario(verify_graph_trace_preview, [
            ("repo_graph_search", self.graph),
            ("repo_request_get", {"record": {
                "trace_id": self.trace, "runtime": "federated-preview",
                "status": "DEGRADED", "cli_revision": "c" * 40,
            }}),
        ], self.tools)

    def test_full_acceptance(self):
        import verify_full_preview

        self.run_scenario(verify_full_preview, [
            ("repo_search", {**self.record, "status": "FOUND", "searched_corpora": 46,
                             "unavailable_corpora": 0, "hits": [{"name": "fixture"}]}),
            ("repo_context", {**self.record, "status": "FOUND", "chunks": ["fixture"],
                              "source_id": "annals-challenge-marton"}),
            ("repo_graph_search", self.graph),
            ("repo_request_get", {"record": {
                "trace_id": self.trace, "runtime": "federated-preview",
                "searched_corpora": 46, "cli_revision": "c" * 40, "federated_query_ns": 10,
            }}),
        ], self.tools)

    def test_trace_mismatch_rejected(self):
        import verify_graph_trace_preview

        client = FixtureClient([
            ("repo_graph_search", self.graph),
            ("repo_request_get", {"record": {"trace_id": "d" * 32}}),
        ], self.tools)
        with self.assertRaises(AssertionError):
            verify_graph_trace_preview.verify(client)

    def test_historical_digest_mismatch_rejected(self):
        import verify_preview

        client = FixtureClient([
            ("portable_scope", {"accepted": 46, "available": ["theseus-digamma", "nikolaou-proof-space"]}),
            ("portable_search", {"status": "FOUND", "hits": []}),
            ("portable_context", {"context": {}}),
            ("portable_search", {"status": "UNKNOWN", "hits": []}),
        ], ("portable_scope", "portable_search", "portable_context"))
        with self.assertRaises(AssertionError):
            verify_preview.verify(client)
        self.assertEqual(client.replies, [])

    def test_journal_digest_mismatch_stops_before_feedback(self):
        import verify_journal_preview

        client = FixtureClient([
            ("portable_search", {**self.record, "status": "FOUND", "hits": []}),
            ("portable_context", {**self.record, "context": {}}),
            ("portable_search", {**self.record, "status": "UNKNOWN", "hits": []}),
        ], ("portable_scope", "portable_search", "portable_context", "repo_request_get",
            "repo_feedback", "repo_feedback_get", "repo_review"))
        with self.assertRaises(AssertionError):
            verify_journal_preview.verify(client)
        self.assertEqual(client.replies, [])

    def test_journal_synthetic_acceptance(self):
        import hashlib
        import json

        import verify_journal_preview

        hits = [{"name": "fixture"}]
        context = {"chunks": ["fixture"]}
        digest = hashlib.sha256(json.dumps(
            {"hits": hits, "context": context, "miss": []}, sort_keys=True
        ).encode()).hexdigest()
        note = "SYNTHETIC_ISSUE162_PROTECTED_PREVIEW_ACCEPTANCE"
        tools = ("portable_scope", "portable_search", "portable_context", "repo_request_get",
                 "repo_feedback", "repo_feedback_get", "repo_review")
        replies = [
            ("portable_search", {**self.record, "status": "FOUND", "hits": hits}),
            ("portable_context", {**self.record, "context": context}),
            ("portable_search", {**self.record, "status": "UNKNOWN", "hits": []}),
            ("repo_request_get", {"status": "FOUND", "record": {
                "status": "UNKNOWN", "research_subset": True}}),
            ("repo_feedback", {"status": "RECORDED", "feedback_ref": "fixture-feedback"}),
            ("repo_feedback", {"status": "UNCHANGED", "feedback_ref": "fixture-feedback"}),
            ("repo_feedback_get", {"status": "FOUND", "record": {
                "notes": note, "baseline_request_ref": self.ref}}),
            ("repo_review", {"feedback": [{"feedback_ref": "fixture-feedback"}]}),
        ]
        with patch.object(verify_journal_preview, "EXPECTED_DIGEST", digest):
            self.run_scenario(verify_journal_preview, replies, tools)

    def test_both_portable_sources_are_verified(self):
        import hashlib
        import json

        import verify_preview

        scope = {"accepted": 46, "available": ["theseus-digamma", "nikolaou-proof-space"]}
        replies = [("portable_scope", scope)]
        cases = {}
        for source in scope["available"]:
            hits = [{"name": source}]
            context = {"chunks": [source]}
            digest = hashlib.sha256(json.dumps(
                {"hits": hits, "context": context, "miss": []}, sort_keys=True
            ).encode()).hexdigest()
            cases[source] = ("lean:fixture", digest)
            replies.extend([
                ("portable_search", {"status": "FOUND", "hits": hits}),
                ("portable_context", {"context": context}),
                ("portable_search", {"status": "UNKNOWN", "hits": []}),
            ])
        with patch.object(verify_preview, "CASES", cases):
            self.run_scenario(verify_preview, replies, ("portable_scope", "portable_search", "portable_context"))
