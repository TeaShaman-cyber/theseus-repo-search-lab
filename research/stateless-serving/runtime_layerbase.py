"""Experimental hosted graph runtime; credentials are database-scoped.

The owner accepts write-capable access to rebuildable public projections.
This adapter is a bounded reader, not a provider authorization boundary.
"""
import re
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from remote_frontier import RemoteGraphConnection

from theseus_repo_search.accepted_catalog import parse_accepted_catalog
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.http_json import request_json
from theseus_repo_search.json_contract import strict_json_loads

REPOSITORY = "TeaShaman-cyber/theseus-repo-search-lab"
CATALOG_URL = f"https://raw.githubusercontent.com/{REPOSITORY}/main/producer/accepted-corpora.json"


def load_catalog(read=request_json):
    """One bounded snapshot from the canonical public Git source; no stale fallback."""
    raw = read(urllib.request.Request(CATALOG_URL, headers={"Accept": "application/json"}),
               timeout=5, transport_code="UNAVAILABLE_CATALOG",
               invalid_code="BLOCKED_ACCEPTED_CATALOG", service="accepted catalog",
               follow_redirects=False, max_bytes=1024*1024)
    return validate_catalog(raw)


def validate_catalog(raw):
    try:
        catalog = parse_accepted_catalog(raw)
        if catalog.release_repository != REPOSITORY or any(
                item.split_projection_sha256 is None for item in catalog.corpora):
            raise ValueError("unexpected catalog authority or profile")
    except (ValueError, TypeError, RecursionError):
        raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "invalid hosted catalog") from None
    return catalog



def load_bundled_catalog(path=None):
    """GCE routes and their catalog must belong to the same deployment."""
    try:
        raw = strict_json_loads((path or Path(__file__).with_name("accepted-corpora.json")).read_text())
    except (OSError, ValueError, UnicodeError, RecursionError):
        raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "bundled GCE catalog invalid or missing") from None
    return validate_catalog(raw)


def connection_options(dsn):
    if not dsn:
        raise RepoSearchError("UNAVAILABLE_REMOTE_GRAPH", "database credential not configured")
    try:
        u = urllib.parse.urlsplit(dsn)
        query = urllib.parse.parse_qsl(u.query, strict_parsing=True)
        if (u.scheme not in ("postgres", "postgresql")
                or not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.cloud\.layerbase\.dev", u.hostname or "")
                or u.port not in (None, 5432) or not u.username or not u.password
                or not u.path.startswith("/") or len(u.path) < 2 or u.fragment
                or any(k not in ("sslmode", "application_name")
                       or (k == "sslmode" and v not in ("require", "verify-full"))
                       for k,v in query)
                or len({k for k,v in query}) != len(query)):
            raise ValueError("unexpected connection target")
        return {"host": u.hostname, "port": u.port or 5432,
                "user": urllib.parse.unquote(u.username), "password": urllib.parse.unquote(u.password),
                "dbname": urllib.parse.unquote(u.path[1:])}
    except (ValueError, TypeError):
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "invalid Layerbase connection configuration") from None


@contextmanager
def connect_database(**options):
    try:
        import certifi
        import psycopg
    except ImportError:
        raise RepoSearchError("UNAVAILABLE_REMOTE_GRAPH", "locked database driver unavailable") from None
    try:
        with psycopg.connect(**options, sslrootcert=certifi.where()) as conn:
            yield conn
    except psycopg.Error:
        raise RepoSearchError("UNAVAILABLE_REMOTE_GRAPH", "Layerbase query or connection failed") from None


def layerbase_connection(dsn):
    options = connection_options(dsn)

    @contextmanager
    def open_connection(item, search):
        with connect_database(**options, sslmode="verify-full", connect_timeout=8,
                              autocommit=True, prepare_threshold=None) as conn:
            yield RemoteGraphConnection(search, item, lambda sql, params: conn.execute(sql, params).fetchall(),
                                        graph_backend="layerbase")
    return open_connection
