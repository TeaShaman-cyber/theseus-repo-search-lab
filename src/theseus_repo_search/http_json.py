"""Shared fail-closed JSON/HTTP boundary; no automatic retries."""
from __future__ import annotations

import http.client
import socket
import ssl
import urllib.error
import urllib.request

from .errors import RepoSearchError
from .json_contract import strict_json_loads


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def http_failure_class(status: int) -> str:
    if status in (401, 403):
        return "HTTP_AUTH"
    if status == 429:
        return "HTTP_RATE_LIMIT"
    if 500 <= status <= 599:
        return "HTTP_SERVER"
    return "HTTP_OTHER"


def io_failure_class(exc: OSError | http.client.HTTPException) -> str:
    # Only types, never messages or arbitrary reason text. HTTPError is
    # handled separately. RemoteDisconnected inherits ConnectionResetError.
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    for kind, label in (
        (TimeoutError, "TIMEOUT"),
        (socket.gaierror, "DNS"),
        (ssl.SSLError, "TLS"),
        (http.client.RemoteDisconnected, "HTTP_DISCONNECTED"),
        (ConnectionRefusedError, "CONNECTION_REFUSED"),
        (ConnectionResetError, "CONNECTION_RESET"),
        (http.client.HTTPException, "HTTP_PROTOCOL"),
    ):
        if isinstance(reason, kind):
            return label
    return "OTHER_IO"


def request_json(
    request: urllib.request.Request, *, timeout: float,
    transport_code: str, invalid_code: str, service: str,
    allow_not_found: bool = False, allow_empty: bool = False,
    follow_redirects: bool = True, max_bytes: int | None = None,
    auth_code: str | None = None,
) -> object:
    try:
        open_request = (urllib.request.urlopen if follow_redirects else
                        urllib.request.build_opener(_NoRedirect()).open)
        with open_request(request, timeout=timeout) as response:
            body = response.read() if max_bytes is None else response.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        if allow_not_found and code == 404:
            return None
        error_code = auth_code if auth_code is not None and code in (401, 403) else transport_code
        raise RepoSearchError(error_code, f"{service} HTTP {code}",
                              transport_class=http_failure_class(code), http_status=code) from None
    except (OSError, http.client.HTTPException) as exc:
        raise RepoSearchError(transport_code, f"{service} transport failure",
                              transport_class=io_failure_class(exc)) from None
    if max_bytes is not None and len(body) > max_bytes:
        raise RepoSearchError(invalid_code, f"{service} response too large")
    if not body and allow_empty:
        return {}
    try:
        value = strict_json_loads(body.decode("utf-8"))
        if value is None:
            raise ValueError("unexpected null response")
        return value
    except (UnicodeError, ValueError, RecursionError):
        raise RepoSearchError(invalid_code, f"{service} invalid JSON response") from None
