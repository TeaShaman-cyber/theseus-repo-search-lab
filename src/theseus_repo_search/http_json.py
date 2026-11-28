"""Shared fail-closed JSON/HTTP boundary; no automatic retries."""
from __future__ import annotations

import http.client
import urllib.error
import urllib.request

from .errors import RepoSearchError
from .json_contract import strict_json_loads


def request_json(
    request: urllib.request.Request, *, timeout: float,
    transport_code: str, invalid_code: str, service: str,
    allow_not_found: bool = False, allow_empty: bool = False,
) -> object:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        if allow_not_found and code == 404:
            return None
        raise RepoSearchError(transport_code, f"{service} HTTP {code}") from None
    except (OSError, http.client.HTTPException):
        raise RepoSearchError(transport_code, f"{service} transport failure") from None
    if not body and allow_empty:
        return {}
    try:
        value = strict_json_loads(body.decode("utf-8"))
        if value is None:
            raise ValueError("unexpected null response")
        return value
    except (UnicodeError, ValueError, RecursionError):
        raise RepoSearchError(invalid_code, f"{service} invalid JSON response") from None
