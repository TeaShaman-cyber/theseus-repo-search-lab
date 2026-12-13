"""Opt-in, exact source-scoped reserve transport for the Preview reader."""
import asyncio
import json
import re
import time
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import PurePosixPath
from urllib.parse import urlsplit

import httpx2 as httpx

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.gce_timing import HEADER, parse_timing
from theseus_repo_search.json_contract import strict_json_loads
from theseus_repo_search.reserve_contract import query_allowed

SOURCE = "openai-euler"
ENDPOINT = "https://theseus-repo-reserve.taila635.ts.net/v1/search"
ROUTE = "gce-reserve"
SOURCE_COMMIT = "f9e8bc5b38b6e212696e8a30e3e91517af887bbd"
HTTP_BUDGET = 20
MAX_RESPONSE = 262144


_observations: ContextVar[dict[str, int] | None] = ContextVar("gce_transport_observations", default=None)


@contextmanager
def capture_reserve():
    """Request-local timing totals; no query, token, body or source IDs."""
    counts: dict[str, int] = {}
    token = _observations.set(counts)
    try:
        yield counts
    finally:
        _observations.reset(token)


async def _read_stream(client, request, budget):
    async with client.stream(
            "POST", request.full_url, content=request.data, timeout=budget,
            headers={**dict(request.header_items()), "Accept-Encoding": "identity"}) as response:
        if response.status_code != 200:
            code = "UNAVAILABLE_RESERVE_AUTH" if response.status_code in (401, 403) else "UNAVAILABLE_RESERVE_TRANSPORT"
            raise RepoSearchError(code, "reserve HTTP request unavailable", http_status=response.status_code)
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise RepoSearchError("UNAVAILABLE_RESERVE_RESPONSE", "unexpected reserve encoding")
        raw = bytearray()
        async for chunk in response.aiter_bytes(chunk_size=8192):
            if len(raw) + len(chunk) > MAX_RESPONSE:
                raise RepoSearchError("UNAVAILABLE_RESERVE_RESPONSE", "reserve response too large")
            raw.extend(chunk)
        result = strict_json_loads(raw.decode("utf-8"))
        _record_search_timing(request, response.headers.get(HEADER))
        return result


def _record_search_timing(request, raw):
    counts = _observations.get()
    if counts is None or urlsplit(request.full_url).path != "/v2/search":
        return
    timing = parse_timing(raw)
    if timing is not None:
        counts["gce_search_timing_calls"] = counts.get("gce_search_timing_calls", 0) + 1
        for key, value in timing.items():
            name = "gce_search_" + key
            counts[name] = counts.get(name, 0) + value


def _record_transport(request, started, ok):
    counts = _observations.get()
    route = {"/v1/search": "search", "/v2/search": "search", "/v2/lookup": "lookup"}.get(
        urlsplit(request.full_url).path)
    if counts is not None and route is not None:
        for name, value in (("calls", 1), ("elapsed_ms", (time.monotonic_ns() - started) // 1_000_000),
                            ("errors", int(not ok))):
            key = "gce_" + route + "_" + name
            counts[key] = counts.get(key, 0) + value


async def read_response(request, *, budget=None, client=None):
    """Bound the entire exchange even when reusing an existing HTTP client."""
    budget = HTTP_BUDGET if budget is None else budget
    started, ok = time.monotonic_ns(), False
    try:
        async with asyncio.timeout(budget):
            if client is None:
                async with httpx.AsyncClient(timeout=budget, follow_redirects=False, trust_env=False) as fresh:
                    result = await _read_stream(fresh, request, budget)
            else:
                result = await _read_stream(client, request, budget)
        ok = True
        return result
    except (TimeoutError, httpx.TimeoutException):
        raise RepoSearchError("UNAVAILABLE_RESERVE_TRANSPORT", "reserve deadline exhausted",
                              transport_class="TIMEOUT") from None
    except httpx.HTTPError:
        raise RepoSearchError("UNAVAILABLE_RESERVE_TRANSPORT", "reserve HTTP unavailable") from None
    except (ValueError, UnicodeError, RecursionError):
        raise RepoSearchError("UNAVAILABLE_RESERVE_RESPONSE", "reserve response invalid") from None
    finally:
        _record_transport(request, started, ok)


def request_json(request, *, budget=None):
    # Federation tool handlers are synchronous worker-thread calls.
    return asyncio.run(read_response(request, budget=budget))


@contextmanager
def request_session():
    """One HTTP client/event loop per synchronous context, never shared across requests."""
    async def open_client():
        return httpx.AsyncClient(timeout=HTTP_BUDGET, follow_redirects=False, trust_env=False)

    with asyncio.Runner() as runner:
        client = runner.run(open_client())
        try:
            yield lambda request, *, budget=None: runner.run(read_response(request, budget=budget, client=client))
        finally:
            runner.run(client.aclose())


def valid_evidence(hit, item, rank):
    if (not isinstance(hit, dict) or hit.get("source_id") != SOURCE
            or hit.get("artifact_identity") != item.artifact_identity
            or hit.get("source_commit") != SOURCE_COMMIT
            or hit.get("evidence_grade") != "LEXICAL_HIT"
            or hit.get("created_from_authoritative_commit") is not True
            or hit.get("query_mode") != "evidence"
            or hit.get("match_mode") not in ("exact", "single_term", "all_terms", "any_terms")
            or type(hit.get("local_rank")) is not int or hit["local_rank"] != rank):
        return False
    name = hit.get("declaration_id")
    if name is None:
        name = hit.get("source_row_id")
    text, path = hit.get("text"), hit.get("source_path")
    start, end = hit.get("source_start_line"), hit.get("source_end_line")
    if (not isinstance(name, str) or not name or hit.get("candidate_id") != SOURCE + "::" + name
            or not isinstance(text, str) or not text.strip()
            or not isinstance(path, str) or not path or "\x00" in path
            or type(start) is not int or type(end) is not int or not 1 <= start <= end):
        return False
    source_path = PurePosixPath(path)
    return not source_path.is_absolute() and ".." not in source_path.parts


def validate_response(result, item, digest, query, limit, generation):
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
    if result.get("generation_id") != generation:
        raise invalid()
    counts = (result.get("searched_corpora"), result.get("unavailable_corpora"))
    if not all(type(count) is int for count in counts) or counts != (1, 0) or result.get("unavailable") != []:
        raise invalid()
    hits = result.get("hits")
    if not isinstance(hits, list) or len(hits) > limit:
        raise invalid()
    if result.get("status") != ("FOUND" if hits else "UNKNOWN"):
        raise invalid()
    if not all(valid_evidence(hit, item, rank) for rank, hit in enumerate(hits, 1)):
        raise invalid()
    return {**expected, "status": result["status"], "searched_corpora": 1,
            "unavailable_corpora": 0, "unavailable": [], "hits": hits,
            "generation_id": generation, "backend": "postgres-reserve",
            "lexical_route": ROUTE, "artifact_identity": item.artifact_identity}


def configured_reserve(catalog, env):
    if env.get("VERCEL_ENV") != "preview" or env.get("REPO_SEARCH_RESERVE_SOURCE") != SOURCE:
        return None
    item = next((entry for entry in catalog.corpora if entry.source_id == SOURCE), None)
    digest = accepted_catalog_sha256(catalog)
    token = env.get("REPO_SEARCH_RESERVE_TOKEN", "")
    generation = env.get("REPO_SEARCH_RESERVE_GENERATION", "")

    def search(query, limit):
        if item is None:
            raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "reserve source absent")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", token):
            raise RepoSearchError("UNAVAILABLE_RESERVE_AUTH", "reserve client not configured")
        if not re.fullmatch(r"[a-f0-9]{64}", generation):
            raise RepoSearchError("UNAVAILABLE_RESERVE_CORPUS", "reserve generation not configured")
        if not query_allowed(query) or type(limit) is not int or not 1 <= limit <= 5:
            raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "reserve requires bounded evidence query")
        request = urllib.request.Request(
            ENDPOINT, data=json.dumps({"source_id": SOURCE, "query": query, "limit": limit}).encode(),
            method="POST", headers={"Authorization": "Bearer " + token,
                                    "Content-Type": "application/json", "Accept": "application/json"},
        )
        result = request_json(request)
        return validate_response(result, item, digest, query, limit, generation)

    return search
