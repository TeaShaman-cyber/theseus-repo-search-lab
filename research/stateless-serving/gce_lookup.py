"""Remote exact read adapter; only predeclared operations and bound values."""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.request
from itertools import islice

from pg_reader.lookup_contract import LOOKUPS

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.turso_query import ReadCursor

ENDPOINT = "https://theseus-repo-reserve.taila635.ts.net/v2/lookup"
MAX_ROWS = 2000
SPECIALS = frozenset({
    "SELECT key, value FROM meta",
    "SELECT value FROM meta WHERE key = 'artifact_identity'",
    "PRAGMA table_info(nodes)", "PRAGMA table_info(sources)",
})
OPERATIONS = {hashlib.sha256(s.encode()).hexdigest(): s for s in set(LOOKUPS) | SPECIALS}


def blocked():
    return RepoSearchError("BLOCKED_QUERY_PROFILE", "unsupported GCE lookup operation or parameters")


def operation_for(statement):
    key = hashlib.sha256(statement.encode()).hexdigest()
    if OPERATIONS.get(key) != statement:
        raise blocked()
    return key


def valid_parameter(value):
    return ((type(value) is int and 0 <= value <= 2147483647)
            or (isinstance(value, str) and len(value) <= 2048 and "\x00" not in value))


def lookup_options(catalog, routes, raw):
    if not isinstance(raw, dict) or set(raw) != {
            "source_id", "catalog_sha256", "generation_id", "operation", "parameters"}:
        raise blocked()
    source, op, params = raw["source_id"], raw["operation"], raw["parameters"]
    if (not isinstance(source, str) or source not in routes
            or raw["catalog_sha256"] != accepted_catalog_sha256(catalog)
            or raw["generation_id"] != routes[source][0].generation_id):
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "GCE lookup identity differs")
    if not isinstance(op, str) or op not in OPERATIONS or not isinstance(params, list):
        raise blocked()
    statement = OPERATIONS[op]
    if (len(params) != statement.count("?") or len(params) > 100
            or not all(valid_parameter(p) for p in params)):
        raise blocked()
    if statement.endswith("LIMIT 2000 OFFSET ?") and (
            type(params[0]) is not int or not 0 <= params[0] <= 100000):
        raise blocked()
    return raw


def _width(statement):
    if statement.startswith("PRAGMA "):
        return 2
    return statement.split(" FROM ", 1)[0].count(",") + 1


def decode_rows(request, payload):
    if (not isinstance(payload, dict) or set(payload) != {"request", "rows"}
            or payload["request"] != request or not isinstance(payload["rows"], list)
            or len(payload["rows"]) > MAX_ROWS):
        raise RepoSearchError("UNAVAILABLE_RESERVE_RESPONSE", "GCE lookup response contract differs")
    width = _width(OPERATIONS[request["operation"]])
    rows = []
    for row in payload["rows"]:
        if (not isinstance(row, list) or len(row) != width
                or any(v is not None and type(v) not in (str, int) for v in row)):
            raise RepoSearchError("UNAVAILABLE_RESERVE_RESPONSE", "GCE lookup row contract differs")
        rows.append(tuple(row))
    return rows


class LookupReader:
    """An identity-bound context view, with one total read budget and local memoization."""

    def __init__(self, catalog, routes, source, token, read):
        self.catalog, self.routes, self.source = catalog, routes, source
        self.token, self.read = token, read
        self.deadline = time.monotonic() + 22
        self.cache = {}

    def execute(self, statement, parameters=(), /):
        options = lookup_options(self.catalog, self.routes, {
            "source_id": self.source,
            "catalog_sha256": accepted_catalog_sha256(self.catalog),
            "generation_id": self.routes[self.source][0].generation_id,
            "operation": operation_for(statement), "parameters": list(parameters),
        })
        key = (statement, tuple(parameters))
        if key in self.cache:
            return ReadCursor(self.cache[key])
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise RepoSearchError("UNAVAILABLE_RESERVE_TRANSPORT", "GCE context deadline exhausted",
                                  transport_class="DEADLINE")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", self.token):
            raise RepoSearchError("UNAVAILABLE_RESERVE_AUTH", "GCE reader not configured")
        request = urllib.request.Request(
            ENDPOINT, data=json.dumps(options).encode(), method="POST",
            headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json",
                     "Accept": "application/json"},
        )
        rows = decode_rows(options, self.read(request, budget=min(remaining, 20)))
        # Retain only small repeated identity reads; avoid accumulating source text.
        if statement in SPECIALS:
            self.cache[key] = rows
        return ReadCursor(rows)


def local_lookup(catalog, routes, connect):
    from pg_reader.reader import open_generation

    items = {item.source_id: item for item in catalog.corpora}

    def lookup(options):
        options = lookup_options(catalog, routes, options)
        source = options["source_id"]
        with connect(items[source]) as conn, open_generation(
                conn, items[source], options["generation_id"]) as (reader, _):
            rows = list(islice(reader.execute(
                OPERATIONS[options["operation"]], tuple(options["parameters"])), MAX_ROWS + 1))
        if len(rows) > MAX_ROWS:
            raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "GCE lookup row limit exceeded")
        return {"request": options, "rows": [list(row) for row in rows]}

    return lookup
