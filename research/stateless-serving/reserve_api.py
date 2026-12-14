"""Loopback-only reserve candidate; bounded, source-scoped read-only HTTP."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import re
import time
from argparse import Namespace
from contextlib import nullcontext
from dataclasses import asdict, dataclass
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from theseus_repo_search.accepted_catalog import (
    AcceptedCatalog,
    accepted_catalog_sha256,
)
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.gce_timing import HEADER, encode_timing
from theseus_repo_search.json_contract import strict_json_loads
from theseus_repo_search.lexical_observations import capture_lexical_attempts
from theseus_repo_search.reserve_contract import query_allowed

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


async def read_json(request: Request):
    try:
        raw = bytearray()
        async with asyncio.timeout(5):
            async for chunk in request.stream():
                if len(raw) + len(chunk) > MAX_BODY:
                    return failure(413, "BODY_LIMIT")
                raw.extend(chunk)
        return strict_json_loads(raw.decode("utf-8"))
    except TimeoutError:
        return failure(408, "BODY_TIMEOUT")
    except (ValueError, UnicodeError, RecursionError, ClientDisconnect):
        return failure(400, "REQUEST_JSON")


async def read_request(request: Request, sources: frozenset[str]) -> tuple[str, str, int] | JSONResponse:
    body = await read_json(request)
    if isinstance(body, JSONResponse):
        return body
    if not isinstance(body, dict) or set(body) != {"source_id", "query", "limit"}:
        return failure(400, "REQUEST_SCHEMA")
    source, query, limit = body["source_id"], body["query"], body["limit"]
    if (not isinstance(source, str) or source not in sources
            or not query_allowed(query) or type(limit) is not int or not 1 <= limit <= 5):
        return failure(400, "REQUEST_BOUNDS")
    return source, query, limit


@dataclass(frozen=True)
class CatalogView:
    catalog: AcceptedCatalog
    search: object
    routes: object
    lookup: object


def select_catalog(views, default, request, parsed):
    from gce_catalog import CATALOG_HEADER

    if request.url.path == "/v2/search":
        values = request.headers.getlist(CATALOG_HEADER)
        if len(values) > 1:
            raise ValueError("ambiguous catalog")
        digest = values[0] if values else default
    else:
        digest = parsed.get("catalog_sha256") if isinstance(parsed, dict) else None
    if not isinstance(digest, str) or digest not in views:
        raise ValueError("unknown catalog")
    return views[digest]


def make_app(token_sha256: str, sources: frozenset[str], search, *, catalog=None, catalog_search=None, catalog_lookup=None, catalog_routes=None, cli_token_sha256=None, previous: CatalogView | None = None) -> Starlette:
    if re.fullmatch(r"[a-f0-9]{64}", token_sha256) is None or not sources:
        raise ValueError("invalid reserve configuration")
    if cli_token_sha256 is not None and (
            re.fullmatch(r"[a-f0-9]{64}", cli_token_sha256) is None
            or hmac.compare_digest(token_sha256, cli_token_sha256)):
        raise ValueError("invalid separate CLI reader credential")
    views = {}
    default = None
    if catalog is not None:
        default = accepted_catalog_sha256(catalog)
        views[default] = CatalogView(catalog, catalog_search, catalog_routes, catalog_lookup)
    if previous is not None:
        old = accepted_catalog_sha256(previous.catalog)
        if (old in views or catalog_search is None or catalog_lookup is None
                or catalog_routes is None or previous.search is None or previous.lookup is None
                or previous.routes is None):
            raise ValueError("invalid previous catalog")
        views[old] = previous
        default = old  # Headerless legacy clients retain the pre-cutover generation.
    gate = asyncio.Lock()

    async def lookup(request: Request) -> JSONResponse:
        cli_allowed = (cli_token_sha256 is not None and request.url.path in ("/v2/search", "/v2/lookup")
                       and authorized(request, cli_token_sha256))
        if not authorized(request, token_sha256) and not cli_allowed:
            return failure(401, "AUTH_REQUIRED")
        if gate.locked():
            return failure(503, "BUSY")
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return failure(415, "CONTENT_TYPE")
        async with gate:
            path = request.url.path
            args: tuple[object, ...]
            if path in ("/v2/search", "/v2/lookup"):
                parsed = await read_json(request)
                if isinstance(parsed, JSONResponse):
                    return parsed
                try:
                    view = select_catalog(views, default, request, parsed)
                    if path == "/v2/search":
                        from gce_catalog import request_options

                        args = (request_options(view.catalog, parsed),)
                        handler = view.search
                    else:
                        from gce_lookup import lookup_options

                        args = (lookup_options(view.catalog, view.routes, parsed),)
                        handler = view.lookup
                except (RepoSearchError, ValueError):
                    return failure(400, "REQUEST_BOUNDS")
            else:
                parsed = await read_request(request, sources)
                if isinstance(parsed, JSONResponse):
                    return parsed
                args = parsed
                handler = search
            try:
                started = time.monotonic_ns()
                observations = capture_lexical_attempts(max_http=0) if path == "/v2/search" else nullcontext()
                with observations as capture:
                    result = await run_in_threadpool(handler, *args)
                response = JSONResponse(result, headers=NO_STORE)
                if len(response.body) > MAX_RESPONSE:
                    return failure(503, "RESPONSE_LIMIT")
                if capture is not None:
                    timing = encode_timing(capture.receipt(), (time.monotonic_ns()-started)//1_000_000)
                    if timing is not None:
                        response.headers[HEADER] = timing
                return response
            except Exception:  # noqa: BLE001 - HTTP failure boundary, never serialize driver details
                return failure(503, "READER_UNAVAILABLE")

    routes = [Route("/v1/search", lookup, methods=["POST"])]
    if catalog_search is not None:
        if catalog is None:
            raise ValueError("GCE catalog required")
        routes.append(Route("/v2/search", lookup, methods=["POST"]))
    if catalog_lookup is not None:
        if catalog is None or catalog_routes is None:
            raise ValueError("GCE lookup catalog required")
        routes.append(Route("/v2/lookup", lookup, methods=["POST"]))
    return Starlette(routes=routes)


def local_connection():
    from runtime_postgres import connection_factory

    # This dedicated process must not inherit libpq defaults from another service.
    if any(key.startswith("PG") for key in os.environ):
        raise ValueError("ambient PostgreSQL configuration is not allowed")

    return connection_factory({"host": "/var/run/postgresql", "port": 5432,
                               "dbname": "repo_search", "user": "repo_search_reader",
                               "sslmode": "disable"})


def local_search(catalog):
    from pg_reader.observations import capture_postgres
    from runtime_postgres import discovered_reader

    from theseus_repo_search.cli import agent_search_payload

    connect = local_connection()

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


def selected_native_fts(env):
    engine = env.get("REPO_SEARCH_GCE_LEXICAL_ENGINE","postings")
    if engine not in ("postings","pg_fts"):
        raise RepoSearchError("BLOCKED_QUERY_PROFILE","unknown GCE lexical engine")
    return engine=="pg_fts"


def local_catalog_search(catalog, document=None, *, native_fts=False):
    from gce_catalog import decode_result, encode_result, routes_for
    from pg_reader.local_session import local_read_session
    from pg_reader.observations import capture_postgres
    from runtime_postgres import published_reader

    routes = routes_for(catalog) if document is None else routes_for(catalog, document)
    document = {"schema": "theseus.repo-search.published-routes.v1",
                "routes": [asdict(route) for route, _ in routes.values()]}
    connect = local_connection()

    def search(options):
        # The e2-micro has one shared CPU and 1 GiB RAM. Keep the existing
        # per-request read deadline and limit simultaneous database reads.
        with local_read_session(connect, workers=2) as request_connect, capture_postgres() as capture:
            reader = published_reader(catalog, document, request_connect, workers=2, indexed_phrase=True,
                                      native_fts=native_fts)
            result = reader.search_catalog(catalog, **options)
        payload = encode_result(result, options, capture.receipt())
        decode_result(catalog, routes, options, payload)
        return payload

    return search



def local_previous_view(root, *, native_fts=False):
    from gce_catalog import routes_for
    from gce_lookup import local_lookup

    from theseus_repo_search.accepted_catalog import load_accepted_catalog

    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    document = strict_json_loads((root / "research/stateless-serving/gce_catalog_routes.json").read_text())
    routes = routes_for(catalog, document)
    return CatalogView(catalog, local_catalog_search(catalog, document, native_fts=native_fts), routes,
                       local_lookup(catalog, routes, local_connection()))


def main():
    import uvicorn

    from theseus_repo_search.accepted_catalog import load_accepted_catalog

    root = Path(__file__).resolve().parents[2]
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    if not RESERVE_SOURCES.issubset({item.source_id for item in catalog.corpora}):
        raise ValueError("reserve source not in accepted catalog")
    options = {}
    if os.environ.get("REPO_SEARCH_GCE_CATALOG") == "1":
        from gce_catalog import routes_for
        from gce_lookup import local_lookup

        routes = routes_for(catalog)
        native_fts = selected_native_fts(os.environ)
        options = {"catalog_search": local_catalog_search(catalog, native_fts=native_fts), "catalog_routes": routes,
                   "catalog_lookup": local_lookup(catalog, routes, local_connection())}
        previous = os.environ.get("REPO_SEARCH_GCE_PREVIOUS_SNAPSHOT")
        if previous:
            options["previous"] = local_previous_view(Path(previous), native_fts=native_fts)
    app = make_app(os.environ["REPO_SEARCH_RESERVE_TOKEN_SHA256"], RESERVE_SOURCES,
                   local_search(catalog), catalog=catalog,
                   cli_token_sha256=os.environ.get("REPO_SEARCH_RESERVE_CLI_TOKEN_SHA256"), **options)
    uvicorn.run(app, host="127.0.0.1", port=8081, workers=1, limit_concurrency=4,
                timeout_keep_alive=2, timeout_graceful_shutdown=30, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
