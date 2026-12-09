"""Read-only hosted query route, using the same retrieval semantics as SQLite.

The workbench obtains short-lived database tokens. The future serving frontend
must use separately provisioned least-privilege credentials, not platform admin.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from functools import partial
from typing import Protocol

from .accepted_catalog import AcceptedCatalog, AcceptedCorpus, accepted_catalog_sha256
from .errors import RepoSearchError, transport_phase
from .fts_retry import ADMISSION_BUDGET_SECONDS, PILOT_SOURCE, FtsRetry
from .generated_source_links import SourceLinks
from .graph import GraphResult, path_connection, traverse_connection
from .lexical_observations import active_capture
from .multicorpus import MultiCorpusResult, federate_search
from .projection import QueryConnection
from .query_stage_events import measured
from .retrieval import (
    ROOT_CONTEXT_MAX_TOKENS,
    SearchHit,
    SearchMode,
    context_connection,
    search_connection,
)
from .split_projection import PROFILE
from .split_turso import split_database_name
from .turso_materializer import (
    TursoHttpClient,
    _database_hostname,
    derive_database_name,
)


class ReadCursor:
    def __init__(self, rows: list[tuple[object, ...]]):
        self._rows = iter(rows)

    def __iter__(self) -> Iterator[tuple[object, ...]]:
        return self._rows

    def fetchone(self) -> tuple[object, ...] | None:
        return next(self._rows, None)

    def fetchall(self) -> list[tuple[object, ...]]:
        return list(self._rows)


class QueryRows(Protocol):
    def query_rows(self, hostname: str, token: str, sql: str,
                   parameters: tuple[object, ...] = ()) -> list[tuple[object, ...]]: ...


class ReadConnection:
    def __init__(self, client: QueryRows, hostname: str, token: str):
        self._client, self._hostname, self._token = client, hostname, token

    @measured("turso.query")
    def execute(self, sql: str, parameters: tuple[object, ...] = (), /) -> ReadCursor:
        return ReadCursor(self._client.query_rows(self._hostname, self._token, sql, parameters))


@measured("turso.connect")
@transport_phase("CONNECT_IDENTITY")
def connect_corpus(item: AcceptedCorpus, client: TursoHttpClient) -> ReadConnection:
    name = split_database_name(item) if item.split_projection_sha256 is not None else derive_database_name(item.source_id, item.artifact_identity)
    db = client.get_database(name)
    if db is None:
        raise RepoSearchError("UNAVAILABLE_TURSO_CORPUS", "identity-bound database not found")
    token = client.mint_database_token(name, expiration="5m", authorization="read-only")
    return verify_corpus_connection(item, ReadConnection(client, _database_hostname(db), token))


def verify_corpus_connection(item: AcceptedCorpus, conn: ReadConnection) -> ReadConnection:
    """Bind any externally resolved read connection to the accepted artifact."""
    if item.split_projection_sha256 is None:
        row = conn.execute("SELECT value FROM meta WHERE key='artifact_identity'").fetchone()
        if row != (item.artifact_identity,):
            raise RepoSearchError("TURSO_DATABASE_IDENTITY_MISMATCH", "database does not match accepted artifact")
        return conn
    rows = conn.execute(
        "SELECT key,value FROM meta WHERE key IN ('artifact_identity','projection_profile','split_projection_sha256') ORDER BY key"
    ).fetchall()
    identities = [row for row in rows if row and row[0] == "artifact_identity"]
    if identities != [("artifact_identity", item.artifact_identity)]:
        raise RepoSearchError("TURSO_DATABASE_IDENTITY_MISMATCH", "database does not match accepted artifact")
    if rows != [
        ("artifact_identity", item.artifact_identity),
        ("projection_profile", PROFILE),
        ("split_projection_sha256", item.split_projection_sha256),
    ]:
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "split projection receipt or profile mismatch")
    return conn


def _search_one(item: AcceptedCorpus, client: TursoHttpClient, query: str, limit: int, mode: SearchMode) -> list[SearchHit]:
    return search_connection(connect_corpus(item, client), query, limit=limit, mode=mode)


def search_turso_catalog(catalog: AcceptedCatalog, client: TursoHttpClient, *, query: str, limit: int = 20, mode: SearchMode = "discovery", source_id: str | None = None, workers: int = 4, grouped: bool = False, prefer_graph: bool = False, ranking: str = "local-rank", snapshot_budget: int | None = None) -> MultiCorpusResult:
    return _search_catalog(catalog, partial(_search_one, client=client), route="per-database", query=query, limit=limit,
                           mode=mode, source_id=source_id, workers=workers, grouped=grouped,
                           prefer_graph=prefer_graph, ranking=ranking, snapshot_budget=snapshot_budget)


def search_reader_catalog(catalog: AcceptedCatalog, reader: Callable[[AcceptedCorpus], ReadConnection], *,
                          query: str, limit: int = 20, mode: SearchMode = "discovery",
                          source_id: str | None = None, workers: int = 4,
                          grouped: bool = False, prefer_graph: bool = False, ranking: str = "local-rank", snapshot_budget: int | None = None,
                          retry_timeout: bool = False) -> MultiCorpusResult:
    """Research entry point with caller-supplied data-plane-only reader.

    The provider must enforce actual read permissions; this does not issue
    credentials or change ACLs. Identity checks remain mandatory here.
    """
    @measured("turso.connect")
    @transport_phase("CONNECT_IDENTITY")
    def connect_reader(item: AcceptedCorpus) -> ReadConnection:
        return verify_corpus_connection(item, reader(item))

    retry = FtsRetry(time.monotonic() + ADMISSION_BUDGET_SECONDS) if retry_timeout else None

    def search_one(item, *, query, limit, mode):
        conn = connect_reader(item)
        return search_connection(conn, query, limit=limit, mode=mode,
                                 fts_retry=retry if item.source_id == PILOT_SOURCE else None)

    result = _search_catalog(catalog, search_one, route="reader", query=query, limit=limit, mode=mode,
                           source_id=source_id, workers=workers, grouped=grouped,
                           prefer_graph=prefer_graph, ranking=ranking, snapshot_budget=snapshot_budget)
    return replace(result, lexical_retry=retry.receipt) if retry is not None and retry.receipt is not None else result


def search_bound_catalog(catalog: AcceptedCatalog, search_one, *, route: str,
                         query: str, limit: int = 20, mode: SearchMode = "discovery",
                         source_id: str | None = None, workers: int = 4,
                         grouped: bool = False, prefer_graph: bool = False,
                         ranking: str = "local-rank", snapshot_budget: int | None = None) -> MultiCorpusResult:
    """Shared federation for independently verified provider-specific retrieval."""
    return _search_catalog(catalog, search_one, route=route, query=query, limit=limit,
                           mode=mode, source_id=source_id, workers=workers, grouped=grouped,
                           prefer_graph=prefer_graph, ranking=ranking, snapshot_budget=snapshot_budget)


def _search_budgets(limit: int, grouped: bool, ranking: str,
                    snapshot_budget: int | None, corpus_count: int) -> tuple[int, int]:
    candidate_limit = min(50, 3 * limit) if grouped else limit
    if ranking == "coverage":
        candidate_limit = max(candidate_limit, 20)
    roster_limit = limit
    if snapshot_budget is not None:
        candidate_limit = snapshot_budget
        roster_limit = candidate_limit * corpus_count
        if roster_limit > 10000:
            raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "snapshot exceeds 10000 candidate slots")
    return candidate_limit, roster_limit


def _search_catalog(catalog, search_one, *, route, query, limit, mode, source_id, workers, grouped, prefer_graph, ranking, snapshot_budget):
    if not 1 <= limit <= 50 or not 1 <= len(query) <= 512:
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "query length 1..512 and limit 1..50 required")
    if ranking not in ("local-rank", "coverage") or (ranking == "coverage" and mode != "discovery"):
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "coverage ranking requires discovery mode")
    if snapshot_budget is not None and (type(snapshot_budget) is not int or not 1 <= snapshot_budget <= 50):
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "snapshot candidate budget must be 1..50")
    selected = tuple(item for item in catalog.corpora if source_id is None or item.source_id == source_id)
    if not selected:
        raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "source not in accepted catalog")
    candidate_limit, roster_limit = _search_budgets(
        limit, grouped, ranking, snapshot_budget, len(selected),
    )
    capture = active_capture()

    def observed_search(item):
        if capture is None:
            return search_one(item, query=query, limit=candidate_limit, mode=mode)
        with capture.attempt(item.source_id, item.artifact_identity, route):
            return search_one(item, query=query, limit=candidate_limit, mode=mode)

    result = federate_search(
        tuple((item.source_id, partial(observed_search, item)) for item in selected),
        (), catalog_sha256=accepted_catalog_sha256(catalog), limit=roster_limit, workers=workers, grouped=grouped, prefer_graph=prefer_graph,
        coverage_query=query if ranking == "coverage" else None,
    )
    return replace(result, ranking=ranking, candidate_limit_per_corpus=candidate_limit) if ranking == "coverage" or snapshot_budget is not None else result


def query_graph(conn: QueryConnection, operation: str, name: str, *, target: str | None = None,
                depth: int = 1, max_edges: int = 200, token_budget: int = 4000,
                source_links: SourceLinks | None = None,
                source_links_loader: Callable[[frozenset[str]], SourceLinks | None] | None = None) -> GraphResult | dict[str, object]:
    if not 1 <= len(name) <= 512 or not 0 <= depth <= 5 or not 1 <= max_edges <= 500:
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "invalid graph query bounds")
    if (source_links is not None or source_links_loader is not None) and operation != "context":
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "source links are supported only for context")
    if operation == "path":
        if target is None or not 1 <= len(target) <= 512:
            raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "path requires target of length 1..512")
        return path_connection(conn, name, target, max_depth=depth, max_edges=max_edges)
    if operation not in {"deps", "rdeps", "context"} or target is not None:
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "invalid graph operation or unexpected target")
    if operation == "context":
        ceiling = ROOT_CONTEXT_MAX_TOKENS if depth == 0 else 4000
        if type(token_budget) is not int or not 1 <= token_budget <= ceiling:
            raise RepoSearchError("BLOCKED_QUERY_BOUNDS", f"context token budget must be 1..{ceiling}")
        graph = traverse_connection(conn, name, depth=depth, reverse=False, max_edges=min(max_edges, 50))
        return context_connection(
            conn, name, graph_result=graph, token_budget=token_budget,
            source_links=source_links,
            source_links_loader=source_links_loader,
        )
    return traverse_connection(conn, name, depth=depth, reverse=operation == "rdeps", max_edges=max_edges)
