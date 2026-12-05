"""Catalog-bound data-plane reader; no platform management methods.

The runtime supplies a provider-enforced read-only group credential.
Neither the destination nor credential comes from an MCP caller.
"""
from __future__ import annotations

import json
import re
import urllib.request

from .accepted_catalog import AcceptedCatalog, AcceptedCorpus
from .errors import RepoSearchError
from .fts_retry import SOCKET_TIMEOUT_SECONDS
from .http_json import request_json
from .split_turso import split_database_name
from .turso_materializer import TursoHttpClient, query_pipeline
from .turso_query import ReadConnection


class TursoGroupReader:
    def __init__(self, catalog: AcceptedCatalog, *, hostname_suffix: str, token: str):
        if not re.fullmatch(r"-[a-z0-9-]+\.[a-z0-9-]+\.turso\.io", hostname_suffix):
            raise RepoSearchError("BLOCKED_QUERY_PROFILE", "invalid Turso hostname suffix")
        if not token or any(c.isspace() for c in token):
            raise RepoSearchError("UNAVAILABLE_TURSO_AUTH", "missing reader authorization")
        self._hosts = {item: split_database_name(item) + hostname_suffix
                       for item in catalog.corpora}
        self._allowed = frozenset(self._hosts.values())
        self._token = token

    def __call__(self, item: AcceptedCorpus) -> ReadConnection:
        if item not in self._hosts:
            raise RepoSearchError("UNAVAILABLE_TURSO_CORPUS", "corpus not in configured catalog")
        return ReadConnection(self, self._hosts[item], self._token)

    def query_rows(self, hostname: str, token: str, sql: str,
                   parameters: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
        if hostname not in self._allowed or token != self._token:
            raise RepoSearchError("BLOCKED_QUERY_PROFILE", "reader target not configured")
        request = urllib.request.Request(
            f"https://{hostname}/v2/pipeline",
            data=json.dumps(query_pipeline(sql, parameters), separators=(",", ":")).encode(),
            headers={"Authorization": "Bearer " + token,
                     "Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        payload = request_json(
            request, timeout=SOCKET_TIMEOUT_SECONDS, transport_code="TURSO_HTTP_ERROR",
            invalid_code="TURSO_API_INVALID_RESPONSE", service="Turso",
            follow_redirects=False, max_bytes=4*1024*1024,
            auth_code="UNAVAILABLE_TURSO_AUTH",
            observe_hrana_stats=True,
        )
        return TursoHttpClient._decode_pipeline(payload, 1)[0]
