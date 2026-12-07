"""Shared transport for explicit historical Preview acceptance, never on import."""

import hashlib
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_ERROR_RESPONSE_BYTES = 2048
SAFE_ERROR_HEADERS = (
    "server",
    "content-type",
    "x-vercel-id",
    "x-vercel-error",
    "x-vercel-mitigated",
    "x-vercel-cache",
    "x-matched-path",
    "cache-control",
)


_SECRET_ASSIGNMENT_KEY = (
    r"(?:access[_-]?token|refresh[_-]?token|token|client[_-]?secret|secret|"
    r"password|private[_-]?key|api[_-]?key|cookie|authorization)"
)
_QUOTED_SECRET_ASSIGNMENT = re.compile(
    r"""(?ix)
    (?P<prefix>(?:\\?["'])?"""
    + _SECRET_ASSIGNMENT_KEY
    + r"""(?:\\?["'])?\s*[:=]\s*)
    (?P<quote>\\?["'])
    .*?
    (?P=quote)
    """
)
_UNQUOTED_SECRET_ASSIGNMENT = re.compile(
    r"""(?ix)
    (?P<prefix>(?:\\?["'])?"""
    + _SECRET_ASSIGNMENT_KEY
    + r"""(?:\\?["'])?\s*[:=]\s*)
    (?!\\?["'])
    (?P<value>[^,;\r\n}\]]+)
    """
)


def _safe_error_text(value, token):
    text = str(value)
    if token:
        text = text.replace(token, "[REDACTED]")
    text = re.sub(
        r"(?i)\b(Bearer|Basic)\s+[^,\s\"']+",
        r"\1 [REDACTED]",
        text,
    )
    text = re.sub(
        r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+",
        "[JWT_REDACTED]",
        text,
    )
    text = _QUOTED_SECRET_ASSIGNMENT.sub(
        lambda match: (
            match.group("prefix")
            + match.group("quote")
            + "[REDACTED]"
            + match.group("quote")
        ),
        text,
    )
    text = _UNQUOTED_SECRET_ASSIGNMENT.sub(
        lambda match: match.group("prefix") + "[REDACTED]",
        text,
    )
    return text[:160]


def _http_error_diagnostic(error, method, elapsed_ms, token):
    read_error = False
    try:
        raw = error.read(MAX_ERROR_RESPONSE_BYTES + 1)
    except http.client.IncompleteRead as exc:
        raw = exc.partial or b""
        read_error = True
    except (OSError, ValueError, http.client.HTTPException):
        raw = b""
        read_error = True
    if not isinstance(raw, bytes):
        raw = b""
    raw = raw[: MAX_ERROR_RESPONSE_BYTES + 1]
    truncated = len(raw) > MAX_ERROR_RESPONSE_BYTES
    raw = raw[:MAX_ERROR_RESPONSE_BYTES]
    content_type = error.headers.get("content-type", "") if error.headers else ""
    body = {
        "sample_bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "truncated": truncated,
    }
    if read_error:
        body["read_error"] = True
    if "json" in content_type.lower():
        try:
            payload = json.loads(raw)
        except (RecursionError, TypeError, ValueError):
            body["kind"] = "invalid-json"
        else:
            body["kind"] = "json"
            if isinstance(payload, dict):
                detail = payload.get("error")
                if isinstance(detail, dict):
                    body["error"] = {
                        key: _safe_error_text(detail[key], token)
                        for key in ("code", "message")
                        if isinstance(detail.get(key), str)
                    }
                elif isinstance(detail, str):
                    body["error"] = _safe_error_text(detail, token)
                for key in ("code", "message", "detail", "status"):
                    if isinstance(payload.get(key), str):
                        body[key] = _safe_error_text(payload[key], token)
                protection = payload.get("protection")
                if isinstance(protection, dict):
                    flags = {
                        key: protection[key]
                        for key in ("vercel_auth_enabled", "password_enabled")
                        if isinstance(protection.get(key), bool)
                    }
                    if flags:
                        body["protection"] = flags
    elif "html" in content_type.lower():
        body["kind"] = "html"
    else:
        body["kind"] = "text"
        body["preview"] = _safe_error_text(raw.decode("utf-8", "replace"), token)

    headers = {}
    if error.headers:
        headers = {
            name: _safe_error_text(error.headers.get(name), token)
            for name in SAFE_ERROR_HEADERS
            if error.headers.get(name) is not None
        }
    return {
        "method": method,
        "status": error.code,
        "reason": _safe_error_text(error.reason, token),
        "elapsed_ms": elapsed_ms,
        "headers": headers,
        "body": body,
    }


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
            self.url,
            method="POST",
            headers=self.headers,
            data=json.dumps(
                {"jsonrpc": "2.0", "id": self.count, "method": method, "params": params}
            ).encode(),
        )
        started = time.monotonic()
        try:
            with self.opener.open(request, timeout=35) as response:
                data = response.read(MAX_RESPONSE_BYTES + 1)
                print(
                    "RPC",
                    method,
                    response.status,
                    round((time.monotonic() - started) * 1000),
                    flush=True,
                )
        except urllib.error.HTTPError as error:
            diagnostic = _http_error_diagnostic(
                error,
                method,
                round((time.monotonic() - started) * 1000),
                self.headers.get("x-vercel-trusted-oidc-idp-token", ""),
            )
            print("RPC_HTTP_ERROR", json.dumps(diagnostic, sort_keys=True), flush=True)
            raise
        if len(data) > MAX_RESPONSE_BYTES:
            raise ValueError("RPC response too large")
        payload = json.loads(data)
        if (
            not isinstance(payload, dict)
            or type(payload.get("id")) is not int
            or payload["id"] != self.count
            or "error" in payload
            or not isinstance(payload.get("result"), dict)
        ):
            raise ValueError("RPC rejected")
        return payload["result"]

    def initialize(self, name):
        result = self.rpc(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": name, "version": "1"},
            },
        )
        self.headers["MCP-Protocol-Version"] = result["protocolVersion"]
        return result

    def call(self, name, args):
        result = self.rpc("tools/call", {"name": name, "arguments": args})
        if result.get("isError"):
            raise ValueError("MCP tool rejected: " + name)
        if "structuredContent" in result:
            return result["structuredContent"]
        return json.loads(result["content"][0]["text"])
