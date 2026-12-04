"""Shared transport for explicit historical Preview acceptance, never on import."""
import json
import os
import time
import urllib.request

MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PreviewRPC:
    def __init__(self, url, token):
        if not token:
            raise ValueError("Preview token required")
        self.url = url
        self.headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "x-vercel-trusted-oidc-idp-token": token,
        }
        self.opener = urllib.request.build_opener(NoRedirect())
        self.count = 0

    @classmethod
    def from_environment(cls, url):
        return cls(url, os.environ["VERCEL_OIDC_TOKEN"])

    def rpc(self, method, params):
        self.count += 1
        request = urllib.request.Request(
            self.url, method="POST", headers=self.headers,
            data=json.dumps({"jsonrpc": "2.0", "id": self.count,
                             "method": method, "params": params}).encode(),
        )
        started = time.monotonic()
        with self.opener.open(request, timeout=35) as response:
            data = response.read(MAX_RESPONSE_BYTES + 1)
            print("RPC", method, response.status, round((time.monotonic() - started) * 1000), flush=True)
        if len(data) > MAX_RESPONSE_BYTES:
            raise ValueError("RPC response too large")
        payload = json.loads(data)
        if (not isinstance(payload, dict) or type(payload.get("id")) is not int
                or payload["id"] != self.count or "error" in payload
                or not isinstance(payload.get("result"), dict)):
            raise ValueError("RPC rejected")
        return payload["result"]

    def initialize(self, name):
        result = self.rpc("initialize", {
            "protocolVersion": "2025-11-25", "capabilities": {},
            "clientInfo": {"name": name, "version": "1"},
        })
        self.headers["MCP-Protocol-Version"] = result["protocolVersion"]
        return result

    def call(self, name, args):
        result = self.rpc("tools/call", {"name": name, "arguments": args})
        if result.get("isError"):
            raise ValueError("MCP tool rejected: " + name)
        if "structuredContent" in result:
            return result["structuredContent"]
        return json.loads(result["content"][0]["text"])
