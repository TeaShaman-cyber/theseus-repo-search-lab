"""Offline response validation for the historical operator transport."""

import io
import json
import unittest
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError

from preview_rpc import MAX_ERROR_RESPONSE_BYTES, MAX_RESPONSE_BYTES, PreviewRPC


class FixtureResponse(io.BytesIO):
    status = 200


class PreviewTransportTests(unittest.TestCase):
    def setUp(self):
        self.opener = self.enterContext(
            patch("urllib.request.build_opener")
        ).return_value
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
        for payload in (
            [],
            {"id": True},
            {"id": 3, "error": {}},
            {"id": 4, "result": []},
        ):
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

    def test_http_error_emits_safe_response_diagnostics(self):
        headers = Message()
        headers["Content-Type"] = "application/json"
        headers["Server"] = "Vercel"
        headers["x-vercel-id"] = "fra1::trace-123"
        headers["set-cookie"] = "session=must-not-leak"
        body = json.dumps(
            {
                "error": {
                    "code": "NOT_FOUND",
                    "message": 'No MCP route fixture token=message-secret Bearer other-secret {"api_key": "private-key-123"}',
                },
                "access_token": "body-secret-must-not-leak",
            }
        ).encode()
        error = HTTPError(self.client.url, 404, "Not Found", headers, io.BytesIO(body))
        self.opener.open.side_effect = error

        with patch("builtins.print") as emit, self.assertRaises(HTTPError):
            self.client.rpc("initialize", {})

        diagnostic = json.dumps(emit.call_args.args)
        self.assertIn("RPC_HTTP_ERROR", diagnostic)
        self.assertIn("fra1::trace-123", diagnostic)
        self.assertIn("NOT_FOUND", diagnostic)
        self.assertNotIn("must-not-leak", diagnostic)
        self.assertNotIn("body-secret", diagnostic)
        self.assertNotIn("fixture", diagnostic)
        self.assertNotIn("message-secret", diagnostic)
        self.assertNotIn("other-secret", diagnostic)
        self.assertNotIn("private-key-123", diagnostic)

    def test_http_error_body_sample_is_bounded(self):
        headers = Message()
        headers["Content-Type"] = "text/plain"
        error = HTTPError(
            self.client.url,
            502,
            "Bad Gateway",
            headers,
            io.BytesIO(b"x" * (MAX_ERROR_RESPONSE_BYTES + 100)),
        )
        self.opener.open.side_effect = error

        with patch("builtins.print") as emit, self.assertRaises(HTTPError):
            self.client.rpc("initialize", {})

        diagnostic = json.loads(emit.call_args.args[1])
        self.assertEqual(diagnostic["body"]["sample_bytes"], MAX_ERROR_RESPONSE_BYTES)
        self.assertTrue(diagnostic["body"]["truncated"])
        self.assertLessEqual(len(diagnostic["body"]["preview"]), 160)
