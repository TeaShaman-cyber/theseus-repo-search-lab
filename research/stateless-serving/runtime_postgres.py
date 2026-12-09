"""Explicit operator-owned Neon read configuration, never supplied by MCP callers."""
import re
import urllib.parse
from contextlib import contextmanager

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.json_contract import strict_json_loads
from theseus_repo_search.pg_generation import generation_schema


def connection_options(dsn):
    if not dsn:
        raise RepoSearchError("UNAVAILABLE_POSTGRES_AUTH", "PostgreSQL reader not configured")
    try:
        u = urllib.parse.urlsplit(dsn)
        query = urllib.parse.parse_qsl(u.query, strict_parsing=True)
        options = dict(query)
        database = urllib.parse.unquote(u.path[1:])
        if (u.scheme not in ("postgres", "postgresql")
                or not re.fullmatch(r"ep-[a-z0-9-]+(?:\.[a-z0-9-]+)*\.neon\.tech", u.hostname or "")
                or u.port not in (None, 5432) or not u.username or not u.password
                or not u.path.startswith("/") or not database or "/" in database or u.fragment
                or len(options) != len(query)
                or set(options) - {"sslmode", "channel_binding"}
                or options.get("sslmode", "verify-full") not in ("require", "verify-full")
                or options.get("channel_binding", "prefer") not in ("prefer", "require")):
            raise ValueError("unexpected data-plane configuration")
        return {"host": u.hostname, "port": u.port or 5432, "dbname": database,
                "user": urllib.parse.unquote(u.username), "password": urllib.parse.unquote(u.password),
                "sslmode": "verify-full", "channel_binding": options.get("channel_binding", "prefer")}
    except (ValueError, TypeError):
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "invalid PostgreSQL reader configuration") from None


def build_reader(catalog, pins, options):
    try:
        import certifi
        import psycopg
        from pg_reader.federated_reader import PostgresFederatedReader
    except ImportError:
        raise RepoSearchError("UNAVAILABLE_POSTGRES_AUTH", "locked PostgreSQL driver unavailable") from None

    @contextmanager
    def connect(_):
        try:
            with psycopg.connect(**options, sslrootcert=certifi.where(),
                                 autocommit=True, prepare_threshold=None, connect_timeout=8) as conn:
                yield conn
        except psycopg.Error:
            raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "generation connection failed") from None

    return PostgresFederatedReader(catalog, pins, connect)


def configured_postgres(catalog, env):
    options = connection_options(env.get("REPO_SEARCH_POSTGRES_READ_DSN"))
    raw = env.get("REPO_SEARCH_POSTGRES_GENERATIONS")
    if not raw:
        raise RepoSearchError("UNAVAILABLE_POSTGRES_AUTH", "generation routing not configured")
    try:
        pins = strict_json_loads(raw)
        allowed = {item.source_id for item in catalog.corpora}
        if (not isinstance(pins, dict) or not pins or set(pins) - allowed
                or any(not isinstance(value, str) for value in pins.values())):
            raise ValueError("invalid generation routing map")
        for identity in pins.values():
            generation_schema(identity)
    except (ValueError, TypeError, RecursionError):
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "invalid PostgreSQL generation routing") from None
    return build_reader(catalog, pins, options)
