"""Local ASGI lifecycle contract; never uses a deployed service."""
import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call, patch

import httpx2 as httpx


class PreviewEntrypointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        bundle = Mock()
        bundle.scope.return_value = {"scope": "EXPLICIT_RESEARCH_SUBSET", "available": ["fixture"]}
        path = Path(__file__).with_name("preview_app.py")
        spec = importlib.util.spec_from_file_location("fixture_preview_entrypoint", path)
        assert spec is not None
        assert spec.loader is not None
        self.module = importlib.util.module_from_spec(spec)
        with (
            patch.dict(os.environ, {"VERCEL_URL": "fixture.vercel.app"}, clear=True),
            patch.object(sys, "path", list(sys.path)),
            patch("canary.Bundle", return_value=bundle),
            patch("runtime_federation.configured_federation", return_value=None),
        ):
            spec.loader.exec_module(self.module)

    async def test_host_lifespan_startup_and_shutdown(self):
        receive = AsyncMock(side_effect=[
            {"type": "lifespan.startup"}, {"type": "lifespan.shutdown"},
        ])
        send = AsyncMock()
        await self.module.app({"type": "lifespan"}, receive, send)
        self.assertEqual(send.await_args_list, [
            call({"type": "lifespan.startup.complete"}),
            call({"type": "lifespan.shutdown.complete"}),
        ])

    async def test_independent_http_invocations(self):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.module.app),
            base_url="https://fixture.vercel.app",
            headers={"Accept": "application/json, text/event-stream"},
        ) as client:
            for number in (1, 2):
                response = await client.post("/mcp", json={
                    "jsonrpc": "2.0", "id": number, "method": "tools/call",
                    "params": {"name": "portable_scope", "arguments": {}},
                })
                response.raise_for_status()
                result = response.json()
                self.assertEqual(result["id"], number)
                payload = result["result"]
                self.assertFalse(payload.get("isError"), payload)
                scope = payload.get("structuredContent") or json.loads(payload["content"][0]["text"])
                self.assertEqual(scope["available"], ["fixture"])

    async def test_hosted_catalog_failure_is_explicit_and_never_uses_bundle(self):
        from theseus_repo_search.errors import RepoSearchError

        with patch.object(
            self.module, "request_federation", side_effect=RepoSearchError("UNAVAILABLE_CATALOG", "offline")
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.module.app),
                base_url="https://fixture.vercel.app",
            ) as client:
                response = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "UNAVAILABLE", "code": "UNAVAILABLE_CATALOG"})
