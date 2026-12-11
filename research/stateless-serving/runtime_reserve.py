"""Opt-in, exact source-scoped reserve transport for the Preview reader."""
import json
import re
import urllib.request

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.http_json import request_json

SOURCE = "openai-euler"
ENDPOINT = "https://theseus-repo-reserve.taila635.ts.net/v1/search"
ROUTE = "gce-reserve"


def validate_response(result, item, digest, query, limit):
    def invalid():
        return RepoSearchError("UNAVAILABLE_RESERVE_RESPONSE", "reserve response contract differs")

    if not isinstance(result, dict):
        raise invalid()
    expected = {"backend": "postgres", "source_filter": SOURCE, "query": query,
                "query_mode": "evidence", "catalog_sha256": digest}
    if any(result.get(key) != value for key, value in expected.items()):
        raise invalid()
    if result.get("status") == "UNAVAILABLE":
        raise RepoSearchError("UNAVAILABLE_RESERVE_CORPUS", "reserve generation unavailable")
    counts = (result.get("searched_corpora"), result.get("unavailable_corpora"))
    if not all(type(count) is int for count in counts) or counts != (1, 0) or result.get("unavailable") != []:
        raise invalid()
    hits = result.get("hits")
    if not isinstance(hits, list) or len(hits) > limit:
        raise invalid()
    if result.get("status") != ("FOUND" if hits else "UNKNOWN"):
        raise invalid()
    for hit in hits:
        if (not isinstance(hit, dict) or hit.get("source_id") != SOURCE
                or hit.get("artifact_identity") != item.artifact_identity):
            raise invalid()
        name = hit.get("declaration_id") or hit.get("source_row_id")
        if not isinstance(name, str) or hit.get("candidate_id") != SOURCE + "::" + name:
            raise invalid()
    return {**result, "backend": "postgres-reserve", "lexical_route": ROUTE,
            "artifact_identity": item.artifact_identity}


def configured_reserve(catalog, env):
    if env.get("VERCEL_ENV") != "preview" or env.get("REPO_SEARCH_RESERVE_SOURCE") != SOURCE:
        return None
    item = next((entry for entry in catalog.corpora if entry.source_id == SOURCE), None)
    digest = accepted_catalog_sha256(catalog)
    token = env.get("REPO_SEARCH_RESERVE_TOKEN", "")

    def search(query, limit):
        if item is None:
            raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "reserve source absent")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", token):
            raise RepoSearchError("UNAVAILABLE_RESERVE_AUTH", "reserve client not configured")
        if not isinstance(query, str) or not query.strip() or len(query) > 512 or type(limit) is not int or not 1 <= limit <= 5:
            raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "reserve requires bounded evidence query")
        request = urllib.request.Request(
            ENDPOINT, data=json.dumps({"source_id": SOURCE, "query": query, "limit": limit}).encode(),
            method="POST", headers={"Authorization": "Bearer " + token,
                                    "Content-Type": "application/json", "Accept": "application/json"},
        )
        result = request_json(request, timeout=25, transport_code="UNAVAILABLE_RESERVE_TRANSPORT",
                              invalid_code="UNAVAILABLE_RESERVE_RESPONSE", service="reserve reader",
                              follow_redirects=False, max_bytes=262144, auth_code="UNAVAILABLE_RESERVE_AUTH")
        return validate_response(result, item, digest, query, limit)

    return search
