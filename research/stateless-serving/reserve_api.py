"""Loopback-only reserve candidate; bounded, source-scoped read-only HTTP."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import re
from argparse import Namespace
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.json_contract import strict_json_loads

MAX_BODY = 8192
MAX_RESPONSE = 262144
RESERVE_SOURCES = frozenset({"openai-euler"})
NO_STORE = {"Cache-Control": "no-store"}


def failure(status: int, code: str) -> JSONResponse:
    return JSONResponse({"status": "UNAVAILABLE" if status >= 500 else "BLOCKED",
                         "code": code}, status_code=status, headers=NO_STORE)


def authorized(request: Request, token_sha256: str) -> bool:
    values = request.headers.getlist("authorization")
    if len(values) != 1 or not values[0].startswith("Bearer "):
        return False
    token = values[0][7:]
    return 1 <= len(token) <= 128 and hmac.compare_digest(
        hashlib.sha256(token.encode("latin-1")).hexdigest(), token_sha256)


def query_allowed(query: object) -> bool:
    return (isinstance(query, str) and bool(query.strip()) and len(query) <= 512
            and len(query.encode("utf-8")) <= 2048 and "\x00" not in query
            and len(query.split()) <= 16)


async def read_request(request: Request, sources: frozenset[str]) -> tuple[str, str, int] | JSONResponse:
    try:
        raw = bytearray()
        async with asyncio.timeout(5):
            async for chunk in request.stream():
                if len(raw) + len(chunk) > MAX_BODY:
                    return failure(413, "BODY_LIMIT")
                raw.extend(chunk)
        body = strict_json_loads(raw.decode("utf-8"))
        if not isinstance(body, dict) or set(body) != {"source_id", "query", "limit"}:
            return failure(400, "REQUEST_SCHEMA")
        source, query, limit = body["source_id"], body["query"], body["limit"]
        if (not isinstance(source, str) or source not in sources
                or not query_allowed(query) or type(limit) is not int or not 1 <= limit <= 5):
            return failure(400, "REQUEST_BOUNDS")
        return source, query, limit
    except TimeoutError:
        return failure(408, "BODY_TIMEOUT")
    except (ValueError, UnicodeError, RecursionError, ClientDisconnect):
        return failure(400, "REQUEST_JSON")


def make_app(token_sha256: str, sources: frozenset[str], search) -> Starlette:
    if re.fullmatch(r"[a-f0-9]{64}", token_sha256) is None or not sources:
        raise ValueError("invalid reserve configuration")
    gate = asyncio.Lock()

    async def lookup(request: Request) -> JSONResponse:
        if not authorized(request, token_sha256):
            return failure(401, "AUTH_REQUIRED")
        if gate.locked():
            return failure(503, "BUSY")
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return failure(415, "CONTENT_TYPE")
        async with gate:
            parsed = await read_request(request, sources)
            if isinstance(parsed, JSONResponse):
                return parsed
            try:
                result = await run_in_threadpool(search, *parsed)
                response = JSONResponse(result, headers=NO_STORE)
                if len(response.body) > MAX_RESPONSE:
                    return failure(503, "RESPONSE_LIMIT")
                return response
            except Exception:  # noqa: BLE001 - HTTP failure boundary, never serialize driver details
                return failure(503, "READER_UNAVAILABLE")

    return Starlette(routes=[Route("/v1/search", lookup, methods=["POST"])])


def local_search(catalog):
    from pg_reader.observations import capture_postgres
    from runtime_postgres import connection_factory, discovered_reader

    from theseus_repo_search.cli import agent_search_payload

    # This dedicated process must not inherit libpq defaults from another service.
    if any(key.startswith("PG") for key in os.environ):
        raise ValueError("ambient PostgreSQL configuration is not allowed")

    connect = connection_factory({"host": "/var/run/postgresql", "port": 5432,
                                  "dbname": "repo_search", "user": "repo_search_reader",
                                  "sslmode": "disable"})

    def no_graph():
        raise RepoSearchError("UNAVAILABLE_LOCAL_GRAPH", "reserve lexical only")

    def search(source, query, limit):
        args = Namespace(operation="search", query=query, source_id=source, limit=limit,
                         mode="evidence", grouped=False)
        with capture_postgres() as capture:
            payload = agent_search_payload(args, catalog,
                                           search_catalog=discovered_reader(catalog, connect).search_catalog,
                                           graph_client=no_graph, lexical_backend="postgres")
        if payload["status"] in ("FOUND", "UNKNOWN"):
            rows = capture.receipt()
            generations = {row["generation_id"] for row in rows["attempts"]
                           if row["source_id"] == source and row["outcome"] == "OK"
                           and row["stage"] == "QUERY"}
            if rows["status"] != "COMPLETE" or len(generations) != 1:
                raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "reserve read generation not observed")
            identity = next(iter(generations))
            if not isinstance(identity, str) or re.fullmatch(r"[a-f0-9]{64}", identity) is None:
                raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "invalid reserve read generation")
            payload["generation_id"] = identity
        return payload

    return search


def main():
    import uvicorn

    from theseus_repo_search.accepted_catalog import load_accepted_catalog

    root = Path(__file__).resolve().parents[2]
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    if not RESERVE_SOURCES.issubset({item.source_id for item in catalog.corpora}):
        raise ValueError("reserve source not in accepted catalog")
    app = make_app(os.environ["REPO_SEARCH_RESERVE_TOKEN_SHA256"], RESERVE_SOURCES, local_search(catalog))
    uvicorn.run(app, host="127.0.0.1", port=8081, workers=1, limit_concurrency=4,
                timeout_keep_alive=2, timeout_graceful_shutdown=30, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
