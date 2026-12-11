"""Operator-configured generation routing, not an MCP caller configuration."""
import time
from contextlib import contextmanager
from functools import partial
from threading import Lock
from types import MappingProxyType

from psycopg import Error

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.pg_generation import generation_schema
from theseus_repo_search.turso_query import search_bound_catalog

from .observations import ReadBudget, active_postgres, pg_failure, read_deadline
from .reader import open_generation, search_generation


class PostgresFederatedReader:
    def __init__(self, catalog, pins, connect, *, discover=None, locations=None, gateway_connect=False, pressure=None):
        self._catalog = catalog
        self._connect = connect
        self._discover = discover
        self._locations = locations if locations is not None else {}
        self._gateway_connect = gateway_connect
        self._pressure = pressure
        self._lock = Lock()
        self._failure: tuple[str, str, str | None, str | None] | None = None
        self._ambiguous: frozenset[str] = frozenset()
        self._pins = None if pins is None else self._bind(pins)
        if pins is None and discover is None:
            raise ValueError("generation discovery required")

    def _bind(self, pins):
        items = {item.source_id: item for item in self._catalog.corpora}
        if set(pins) - set(items):
            raise ValueError("unknown source generation mapping")
        for identity in pins.values():
            generation_schema(identity)
        return MappingProxyType({items[name]: identity for name, identity in pins.items()})

    def _pin(self, item, capture=None):
        # The reader is created per request. Concurrent search workers share
        # exactly one inventory, including a failed refresh; never reuse stale pins.
        with self._lock:
            if self._pins is None and self._failure is None:
                started = time.monotonic_ns()
                failure = None
                try:
                    pins, self._ambiguous = self._discover()
                    self._pins = self._bind(pins)
                except RepoSearchError as exc:
                    failure = exc
                    self._failure = (exc.code, str(exc), exc.transport_class, exc.failure_stage)
                except Error as exc:
                    failure = pg_failure(exc, "INVENTORY")
                    self._failure = (failure.code, str(failure), failure.transport_class, failure.failure_stage)
                finally:
                    if capture is not None:
                        capture.add("gateway", None, None, 1, "INVENTORY", started, failure)
            if self._failure is not None:
                code, message, kind, stage = self._failure
                error = RepoSearchError(code, message, transport_class=kind)
                error.failure_stage = stage or "INVENTORY"
                raise error
            if item.source_id in self._ambiguous:
                raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "ambiguous accepted generation")
            if self._pins is None or item not in self._pins:
                raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "accepted generation not configured")
            return self._pins[item]

    def _admit(self, item, identity, *, scoped, capture, budget=None):
        shard = self._locations.get(item.source_id, "unknown")
        skip = self._pressure.reason(shard, scoped=scoped) if self._pressure is not None else None
        if skip is None and budget is not None:
            skip = budget.skip_reason(shard)
        if skip:
            error = RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "PostgreSQL read not attempted",
                                    transport_class=skip)
            error.failure_stage = "ADMISSION"
            error.stage_elapsed_ms = 0
            if capture is not None:
                capture.add(shard, item, identity, 0, "ADMISSION", time.monotonic_ns(), error, skipped=True)
            raise error
        return shard

    def _search(self, item, *, query, limit, mode, budget, capture, scoped):
        try:
            with read_deadline(budget.deadline):
                identity = self._pin(item, capture)
        except RepoSearchError as exc:
            if capture is not None:
                capture.add("unknown", item, None, 0, "PIN", time.monotonic_ns(), exc, skipped=True)
            raise
        shard = self._admit(item, identity, scoped=scoped, capture=capture, budget=budget)
        retry_key = shard
        scope = "gateway" if self._gateway_connect else "direct"
        for attempt in (1, 2):
            started = time.monotonic_ns()
            failure: RepoSearchError | None = None
            try:
                with read_deadline(budget.deadline), self._connect(item) as conn:
                    result = search_generation(conn, item, identity, query, limit=limit, mode=mode,
                                               deadline=budget.deadline)
                if attempt == 2:
                    budget.retry_succeeded(retry_key)
                return result
            except Error as exc:
                failure = pg_failure(exc, "QUERY")
            except RepoSearchError as exc:
                failure = exc
            except Exception:
                failure = RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "Unexpected reader failure")
                raise
            finally:
                if capture is not None:
                    capture.add(shard, item, identity, attempt,
                                failure.failure_stage or "QUERY" if failure else "QUERY",
                                started, failure, connection_scope=scope)
            assert failure is not None
            if failure.transport_class is not None:
                failure.stage_elapsed_ms = (time.monotonic_ns() - started) // 1_000_000
            key = "gateway" if self._gateway_connect and failure.failure_stage == "CONNECT" else shard
            if attempt == 1 and budget.claim_retry(key, failure):
                retry_key = key
                continue
            if attempt == 2 and retry_key != key:
                budget.retry_succeeded(retry_key)
            budget.terminal_failure(key, failure, attempt if key == retry_key else 1)
            raise failure
        raise AssertionError("bounded read attempts")

    @contextmanager
    def open(self, item, *, scoped=True):
        identity = self._pin(item)
        self._admit(item, identity, scoped=scoped, capture=active_postgres())
        try:
            with self._connect(item) as conn, open_generation(conn, item, identity) as (reader, _):
                yield reader
        except Error as exc:
            raise pg_failure(exc, "QUERY") from None

    def search_catalog(self, catalog, **kwargs):
        if catalog != self._catalog:
            raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "reader catalog snapshot differs")
        capture = active_postgres()
        budget = capture.budget if capture is not None else ReadBudget()
        search = partial(self._search, budget=budget, capture=capture, scoped=kwargs.get("source_id") is not None)
        return search_bound_catalog(catalog, search, route="postgres", workers=8, **kwargs)
