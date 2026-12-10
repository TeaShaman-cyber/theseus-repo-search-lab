"""Operator-configured generation routing, not an MCP caller configuration."""
from contextlib import contextmanager
from threading import Lock
from types import MappingProxyType

from psycopg import Error

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.pg_generation import generation_schema
from theseus_repo_search.turso_query import search_bound_catalog

from .reader import open_generation, search_generation


class PostgresFederatedReader:
    def __init__(self, catalog, pins, connect, *, discover=None):
        self._catalog = catalog
        self._connect = connect
        self._discover = discover
        self._lock = Lock()
        self._failure: tuple[str, str] | None = None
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

    def _pin(self, item):
        # The reader is created per request. Concurrent search workers share
        # exactly one inventory, including a failed refresh; never reuse stale pins.
        with self._lock:
            if self._pins is None and self._failure is None:
                try:
                    pins, self._ambiguous = self._discover()
                    self._pins = self._bind(pins)
                except RepoSearchError as exc:
                    self._failure = (exc.code, str(exc))
                except Error:
                    self._failure = ("UNAVAILABLE_POSTGRES_CORPUS", "generation inventory failed")
            if self._failure is not None:
                raise RepoSearchError(*self._failure)
            if item.source_id in self._ambiguous:
                raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "ambiguous accepted generation")
            if self._pins is None or item not in self._pins:
                raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "accepted generation not configured")
            return self._pins[item]

    def _search(self, item, *, query, limit, mode):
        identity = self._pin(item)
        try:
            with self._connect(item) as conn:
                return search_generation(conn, item, identity, query, limit=limit, mode=mode)
        except Error:
            raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "generation connection failed") from None

    @contextmanager
    def open(self, item):
        identity = self._pin(item)
        try:
            with self._connect(item) as conn, open_generation(conn, item, identity) as (reader, _):
                yield reader
        except Error:
            raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "generation connection failed") from None

    def search_catalog(self, catalog, **kwargs):
        if catalog != self._catalog:
            raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "reader catalog snapshot differs")
        return search_bound_catalog(catalog, self._search, route="postgres", workers=8, **kwargs)
