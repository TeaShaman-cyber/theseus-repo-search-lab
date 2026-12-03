"""Research gate: no external service, real prepared projections and MCP."""
import tempfile
import unittest
from pathlib import Path

from canary import Bundle


class BoundaryTests(unittest.TestCase):
    def test_missing_manifest_is_not_recovered_at_query_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises((ValueError, FileNotFoundError)):
                Bundle(Path(tmp), Path("/missing/duckdb"))

    def test_unknown_scope_is_not_silently_substituted(self):
        bundle = Bundle.__new__(Bundle)
        bundle.rows = {}
        with self.assertRaises(ValueError):
            bundle.paths("not-accepted")


class PreviewHostTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_deployment_host_is_accepted(self):
        from canary import create_app, preview_security
        import httpx2 as httpx
        host = "theseus-repo-search-preview-test-semyon-s-nakama.vercel.app"
        app = create_app(None, transport_security=preview_security(host))
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                base_url="https://" + host,
                headers={"Accept": "application/json, text/event-stream"}) as client:
                request = {"jsonrpc":"2.0","id":1,"method":"initialize","params":{
                    "protocolVersion":"2025-11-25","capabilities":{},
                    "clientInfo":{"name":"preview-test","version":"1"}}}
                self.assertEqual((await client.post("/mcp", json=request)).status_code, 200)
                self.assertEqual((await client.post("/mcp", json=request,
                    headers={"Host":"unexpected.invalid"})).status_code, 421)
                self.assertEqual((await client.post("/mcp", json=request,
                    headers={"Origin":"https://unexpected.invalid"})).status_code, 403)

    def test_missing_or_non_deployment_host_fails_closed(self):
        from canary import preview_security
        for host in ("", "*.vercel.app", "https://example.vercel.app", "example.invalid"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                preview_security(host)


class JournalToolsTests(unittest.IsolatedAsyncioTestCase):
    async def test_search_reference_and_feedback_survive_fresh_app(self):
        import sys
        from unittest.mock import Mock
        import httpx2 as httpx
        from canary import create_app
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "gateway"))
        from adapter import Journal
        bundle = Mock()
        bundle.search.return_value = {"status":"UNKNOWN", "hits":[], "source_id":"theseus-digamma",
                                      "artifact_identity":"a"*64, "catalog_sha256":"b"*64}
        with tempfile.TemporaryDirectory() as tmp:
            journal = Journal(Path(tmp)/"events.sqlite")
            async def call(name, args):
                app = create_app(bundle, journal=journal, revision="a"*40)
                async with app.router.lifespan_context(app):
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                        base_url="http://127.0.0.1:8000",headers={"Accept":"application/json, text/event-stream"}) as client:
                        r = await client.post("/mcp",json={"jsonrpc":"2.0","id":1,"method":"tools/call",
                             "params":{"name":name,"arguments":args}})
                        r.raise_for_status()
                        result = r.json()["result"]
                        self.assertFalse(result.get("isError"), name)
                        return result.get("structuredContent") or __import__("json").loads(result["content"][0]["text"])
            result = await call("portable_search", {"source":"theseus-digamma","query":"SYNTHETIC_QUERY"})
            self.assertEqual(result["journal_status"], "RECORDED")
            ref = result["request_ref"]
            row = await call("repo_request_get", {"request_ref":ref})
            self.assertEqual(row["record"]["status"], "UNKNOWN")
            self.assertNotIn("SYNTHETIC_QUERY",str(row))
            args = {"baseline_request_ref":ref,"failure_class":"NO_HIT","outcome":"UNKNOWN","notes":"SYNTHETIC_NOTE"}
            first = await call("repo_feedback",args)
            second = await call("repo_feedback",args)
            self.assertEqual(first["status"],"RECORDED")
            self.assertEqual(second,{"status":"UNCHANGED","feedback_ref":first["feedback_ref"]})
            read = await call("repo_feedback_get", {"feedback_ref":first["feedback_ref"]})
            self.assertEqual(read["record"]["notes"],"SYNTHETIC_NOTE")
            self.assertNotIn("SYNTHETIC_NOTE",str(await call("repo_review",{})))

    async def test_feedback_descriptor_describes_actual_journal_write(self):
        from unittest.mock import Mock
        import httpx2 as httpx
        from canary import create_app
        app = create_app(Mock(), journal=Mock(), revision="a"*40)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                base_url="http://127.0.0.1:8000",
                headers={"Accept":"application/json, text/event-stream"}) as client:
                response=await client.post("/mcp",json={"jsonrpc":"2.0","id":1,
                    "method":"tools/list","params":{}})
                response.raise_for_status()
                tools={tool["name"]:tool for tool in response.json()["result"]["tools"]}
        tool=tools["repo_feedback"]
        self.assertIn("Append a retrieval assessment",tool["description"])
        self.assertIn("operational journal",tool["description"])
        self.assertIn("optional notes",tool["description"])
        self.assertIn("write status",tool["description"])
        self.assertFalse(tool["annotations"]["readOnlyHint"])
        self.assertTrue(tool["annotations"]["idempotentHint"])
        self.assertFalse(tool["annotations"]["destructiveHint"])
        self.assertFalse(tool["annotations"]["openWorldHint"])
        self.assertEqual(set(tool["inputSchema"]["properties"]),{
            "baseline_request_ref","failure_class","outcome","result_request_ref","notes"})
        self.assertEqual(set(tool["inputSchema"]["required"]),{
            "baseline_request_ref","failure_class","outcome"})
        self.assertTrue(tools["repo_feedback_get"]["annotations"]["readOnlyHint"])
