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
