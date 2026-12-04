"""Offline response validation for the historical operator transport."""
import io
import json
import unittest
from unittest.mock import patch

from preview_rpc import MAX_RESPONSE_BYTES, PreviewRPC


class FixtureResponse(io.BytesIO):
    status = 200


class PreviewTransportTests(unittest.TestCase):
    def setUp(self):
        self.opener = self.enterContext(patch("urllib.request.build_opener")).return_value
        self.client = PreviewRPC("https://fixture.invalid/mcp", "fixture")
        self.enterContext(patch("builtins.print"))

    def reply(self, payload):
        self.opener.open.return_value = FixtureResponse(json.dumps(payload).encode())

    def test_initialize_then_structured_result(self):
        self.reply({"id": 1, "result": {"protocolVersion": "2025-11-25"}})
        self.client.initialize("fixture")
        self.reply({"id": 2, "result": {"structuredContent": {"status": "FOUND"}}})
        self.assertEqual(self.client.call("fixture", {}), {"status": "FOUND"})
        request = self.opener.open.call_args.args[0]
        self.assertEqual(json.loads(request.data)["id"], 2)
        self.assertEqual(self.client.count, 2)

    def test_legacy_text_result(self):
        self.reply({"id": 1, "result": {"content": [{"text": '{"status":"UNKNOWN"}'}]}})
        self.assertEqual(self.client.call("fixture", {}), {"status": "UNKNOWN"})

    def test_wrong_response_id_rejected(self):
        self.reply({"id": 99, "result": {}})
        with self.assertRaisesRegex(ValueError, "RPC rejected"):
            self.client.rpc("fixture", {})

    def test_invalid_response_envelope_rejected(self):
        for payload in ([], {"id": True}, {"id": 3, "error": {}},
                        {"id": 4, "result": []}):
            with self.subTest(payload=payload):
                self.reply(payload)
                with self.assertRaisesRegex(ValueError, "RPC rejected"):
                    self.client.rpc("fixture", {})

    def test_response_bound(self):
        self.opener.open.return_value = FixtureResponse(b" " * (MAX_RESPONSE_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "too large"):
            self.client.rpc("fixture", {})

    def test_tool_error_is_not_an_empty_success(self):
        self.reply({"id": 1, "result": {"isError": True}})
        with self.assertRaisesRegex(ValueError, "MCP tool rejected"):
            self.client.call("fixture", {})
