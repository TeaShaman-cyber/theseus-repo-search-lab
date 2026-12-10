"""Operator-configured generation routing, not an MCP caller configuration."""
from contextlib import contextmanager
from types import MappingProxyType

from psycopg import Error

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.pg_generation import generation_schema
from theseus_repo_search.turso_query import search_bound_catalog

from .reader import open_generation, search_generation


class PostgresFederatedReader:
    def __init__(self, catalog, pins, connect):
        items = {item.source_id: item for item in catalog.corpora}
        if set(pins) - set(items):
            raise ValueError("unknown source generation mapping")
        for identity in pins.values():
            generation_schema(identity)
        self._pins = MappingProxyType({items[name]: identity for name, identity in pins.items()})
        self._catalog = catalog
        self._connect = connect

    def _pin(self, item):
        if item not in self._pins:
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
