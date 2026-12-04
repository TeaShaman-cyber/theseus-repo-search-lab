"""Offline acceptance of operator parity checks through real ASGI transport."""
import contextlib
import io
import json
import unittest
from unittest.mock import Mock, patch

from probe_federation_mcp import replay


class FederationReplayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.direct = {
            "status": "FOUND", "searched_corpora": 1, "unavailable_corpora": 0,
            "graph_status": "FOUND", "graph_seeds": 1,
            "hits": [{"name": "fixture"}], "graphs": [{"nodes": ["lean:T"]}],
            "graph_unavailable": [],
        }
        self.full = {**self.direct, "searched_corpora": 46}
        self.discovery = {
            "status": "FOUND", "discovery": {"graph_status": "FOUND"},
            "contexts": [{"evidence": {"complete_within_scope": True,
                                       "chunks": [{"text": "True"}],
                                       "omitted_chunks": [{"reason": "TOKEN_BUDGET"}]}}],
        }
        self.service = Mock()
        self.service.query.side_effect = [self.full, self.direct]
        self.service.discover.return_value = self.discovery

    async def test_exact_parity_receipts(self):
        with (
            patch("probe_federation_mcp.subprocess.check_output",
                  side_effect=[json.dumps(self.direct), json.dumps(self.discovery)]) as cli,
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            await replay(self.service)
        receipts = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(receipts[-2]["phase"], "exact_discover_payload_parity")
        self.assertEqual(receipts[-1]["phase"], "exact_graph_payload_parity")
        self.assertEqual([r["status"] for r in receipts], ["FOUND", "PASS", "PASS"])
        self.assertEqual(cli.call_count, 2)

    async def test_graph_mismatch_stops_before_discovery(self):
        with (
            patch("probe_federation_mcp.subprocess.check_output", return_value="{}"),
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaises(ExceptionGroup) as caught,
        ):
            await replay(self.service)
        self.assertEqual(len(caught.exception.exceptions), 1)
        failure = caught.exception.exceptions[0]
        self.assertIsInstance(failure, AssertionError)
        self.assertEqual(str(failure), "canonical CLI result mismatch")
        self.service.discover.assert_not_called()

    async def test_incomplete_corpus_rejected_before_cli(self):
        self.full["unavailable_corpora"] = 1
        with (
            patch("probe_federation_mcp.subprocess.check_output") as cli,
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaises(ExceptionGroup) as caught,
        ):
            await replay(self.service)
        self.assertIsInstance(caught.exception.exceptions[0], AssertionError)
        cli.assert_not_called()
        self.service.discover.assert_not_called()
