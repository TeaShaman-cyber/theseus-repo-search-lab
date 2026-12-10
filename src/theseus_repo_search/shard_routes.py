"""Immutable public placement metadata, independent of transport configuration."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from .accepted_catalog import AcceptedCatalog
from .json_contract import require_fields

_SCHEMA = "theseus.repo-search.published-routes.v1"
_HEX = re.compile(r"[0-9a-f]{64}")
_SHARD = re.compile(r"shard-[0-9]{2,3}")
_MAX_ROUTES = 1024


@dataclass(frozen=True)
class PublishedRoute:
    source_id: str
    artifact_identity: str
    split_pin: str
    generation_id: str
    shard_id: str


def _text(value: object, field: str, pattern: re.Pattern[str] | None = None) -> str:
    if (not isinstance(value, str) or not value or len(value) > 256
            or (pattern is not None and not pattern.fullmatch(value))):
        raise ValueError(f"invalid published route {field}")
    return value


def parse_published_routes(catalog: AcceptedCatalog, document: object) -> Mapping[str, PublishedRoute]:
    """Bind the one published route for each current accepted source.

    A stale route cannot authorize a different accepted artifact or split.
    Missing publication is explicit unavailability, never a search miss.
    """
    header = require_fields(document, "published routes", {"schema", "routes"})
    rows = header["routes"]
    if header["schema"] != _SCHEMA or not isinstance(rows, list) or len(rows) > _MAX_ROUTES:
        raise ValueError("invalid published route catalog")
    accepted = {item.source_id: item for item in catalog.corpora}
    seen: set[str] = set()
    routes: dict[str, PublishedRoute] = {}
    for raw in rows:
        row = require_fields(raw, "route", {"source_id", "artifact_identity", "split_pin",
                                            "generation_id", "shard_id"})
        route = PublishedRoute(
            _text(row["source_id"], "source_id"),
            _text(row["artifact_identity"], "artifact_identity", _HEX),
            _text(row["split_pin"], "split_pin", _HEX),
            _text(row["generation_id"], "generation_id", _HEX),
            _text(row["shard_id"], "shard_id", _SHARD),
        )
        if route.source_id in seen:
            raise ValueError("duplicate published source route")
        seen.add(route.source_id)
        item = accepted.get(route.source_id)
        if (item is not None and item.artifact_identity == route.artifact_identity
                and item.split_projection_sha256 == route.split_pin):
            routes[route.source_id] = route
    return MappingProxyType(routes)
