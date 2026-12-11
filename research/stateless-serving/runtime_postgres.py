"""Explicit operator-owned Neon read configuration, never supplied by MCP callers."""
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from pg_reader.pressure import parse_pressure

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.pg_generation import TABLES, generation_id, generation_schema
from theseus_repo_search.query_stage_events import measured, observe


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


MAX_GENERATIONS = 256
_SCHEMA = re.compile(r"rs_pg_[a-z2-7]{52}")
_HEX = re.compile(r"[0-9a-f]{64}")


def _valid_manifest_files(manifest):
    files = manifest.get("files")
    if not isinstance(files, dict) or set(files) != {table + ".csv" for table in TABLES}:
        return False
    return all(isinstance(entry, dict) and set(entry) == {"bytes", "sha256"}
               and type(entry["bytes"]) is int and entry["bytes"] >= 0
               and isinstance(entry["sha256"], str) and _HEX.fullmatch(entry["sha256"])
               for entry in files.values())


def select_generation_pins(catalog, rows):
    """Select only exact accepted identities; never choose an ambiguous match."""
    items = {item.source_id: item for item in catalog.corpora}
    pins: dict[str, str] = {}
    ambiguous: set[str] = set()
    for schema, identity, manifest, status in rows:
        try:
            if (not isinstance(manifest, dict) or status != "VERIFIED"
                    or manifest.get("profile") != "repo-search-postings-generation-v1"
                    or not isinstance(identity, str) or generation_schema(identity) != schema
                    or generation_id(manifest) != identity
                    or not isinstance(manifest.get("source_id"), str)
                    or not _valid_manifest_files(manifest)
                    or any(not isinstance(manifest.get(k), str) or not _HEX.fullmatch(manifest[k])
                           for k in ("artifact_identity", "split_pin", "layout_sha256"))):
                raise ValueError("invalid generation receipt")
        except (ValueError, TypeError, RecursionError):
            raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "invalid PostgreSQL generation receipt") from None
        name = manifest["source_id"]
        item = items.get(name)
        if (item is None or manifest["artifact_identity"] != item.artifact_identity
                or manifest["split_pin"] != item.split_projection_sha256):
            continue  # Unselected or old generations cannot enter the request snapshot.
        if name in ambiguous:
            continue
        if name in pins:
            del pins[name]
            ambiguous.add(name)
        else:
            pins[name] = identity
    return pins, frozenset(ambiguous)


def physical_locations(pins, rows):
    """Derive physical placement from observed local/FDW relation metadata."""
    by_schema: dict[str, dict[str, tuple[str, str | None]]] = {}
    for schema, table, kind, server in rows:
        by_schema.setdefault(schema, {})[table] = (kind, server)
    result = {}
    for source, identity in pins.items():
        tables = by_schema.get(generation_schema(identity), {})
        if set(tables) != set(TABLES):
            continue
        shapes = set(tables.values())
        if shapes == {("r", None)}:
            result[source] = "shard-01"
        elif len(shapes) == 1:
            kind, server = next(iter(shapes))
            if kind == "f" and isinstance(server, str) and re.fullmatch(r"repo_search_shard_(0[2-9]|[1-9][0-9])", server):
                result[source] = "shard-" + server[-2:]
    return result


@measured("postgres.inventory")
def discover_generation_pins(catalog, conn, *, locations=None):
    """Bounded two-query inventory in one read-only database snapshot."""
    from pg_reader.observations import active_deadline
    from psycopg import sql

    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        deadline = active_deadline()
        if deadline is not None:
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "Inventory deadline exhausted",
                                      transport_class="DEADLINE")
            conn.execute("SELECT set_config('transaction_timeout', %s, true)", (f"{remaining}ms",))
        conn.execute("SET LOCAL search_path = pg_catalog, pg_temp")
        schemas = [row[0] for row in conn.execute(
            """SELECT n.nspname FROM pg_catalog.pg_namespace n
               JOIN pg_catalog.pg_class c ON c.relnamespace=n.oid
               WHERE n.nspname ~ '^rs_pg_[a-z2-7]{52}$'
                 AND c.relname='generation_receipt' AND c.relkind='r'
                 AND pg_catalog.has_schema_privilege(n.oid,'USAGE')
                 AND pg_catalog.has_table_privilege(c.oid,'SELECT')
               ORDER BY n.nspname LIMIT %s""", (MAX_GENERATIONS + 1,)).fetchall()]
        if len(schemas) > MAX_GENERATIONS:
            raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "generation inventory exceeds bound")
        if not schemas:
            return {}, frozenset()
        if any(not _SCHEMA.fullmatch(schema) for schema in schemas):
            raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "invalid generation receipt schema")
        statement = sql.SQL(" UNION ALL ").join(
            sql.SQL("(SELECT {} AS schema, generation_id, CASE WHEN octet_length(manifest::text)<=8192 "
                    "THEN manifest END, status FROM {} LIMIT 2)").format(
                sql.Literal(schema), sql.Identifier(schema, "generation_receipt"))
            for schema in schemas)
        rows = conn.execute(statement).fetchall()
        if len(rows) != len(schemas) or {row[0] for row in rows} != set(schemas):
            raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "invalid generation receipt cardinality")
        pins, ambiguous = select_generation_pins(catalog, rows)
        if locations is not None:
            relation_rows = conn.execute(
                """SELECT n.nspname,c.relname,c.relkind,s.srvname
                   FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                   LEFT JOIN pg_foreign_table f ON f.ftrelid=c.oid
                   LEFT JOIN pg_foreign_server s ON s.oid=f.ftserver
                   WHERE n.nspname=ANY(%s) AND c.relname=ANY(%s)""",
                (schemas, list(TABLES))).fetchall()
            locations.update(physical_locations(pins, relation_rows))
        return pins, ambiguous


def connection_factory(options):
    try:
        import certifi
        import psycopg
    except ImportError:
        raise RepoSearchError("UNAVAILABLE_POSTGRES_AUTH", "locked PostgreSQL driver unavailable") from None

    @contextmanager
    def connect(_):
        from pg_reader.observations import active_deadline, pg_failure

        deadline = active_deadline()
        timeout = min(8, int(deadline - time.monotonic())) if deadline is not None else 8
        if timeout < 2:
            raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "Connection budget exhausted",
                                  transport_class="DEADLINE")
        try:
            with observe("postgres.connect"):
                conn = psycopg.connect(**options, sslrootcert=certifi.where(),
                                       autocommit=True, prepare_threshold=None, connect_timeout=timeout)
        except psycopg.Error as exc:
            raise pg_failure(exc, "CONNECT") from None
        with conn:
            yield conn

    return connect


def build_reader(catalog, options, *, pressure=None):
    return discovered_reader(catalog, connection_factory(options), pressure=pressure)


def discovered_reader(catalog, connect, *, pressure=None):
    from pg_reader.federated_reader import PostgresFederatedReader

    locations: dict[str, str] = {}

    def discover():
        with connect(None) as conn:
            return discover_generation_pins(catalog, conn, locations=locations)

    return PostgresFederatedReader(catalog, None, connect, discover=discover, locations=locations, gateway_connect=True, pressure=pressure)


def merge_shard_pins(inventories):
    """No arbitrary selection, including identical receipts on two shards."""
    pins: dict[str, str] = {}
    locations: dict[str, int] = {}
    ambiguous: set[str] = set()
    for shard, (local, conflicts) in enumerate(inventories):
        ambiguous.update(conflicts)
        for name, identity in local.items():
            if name in pins:
                ambiguous.add(name)
            else:
                pins[name] = identity
                locations[name] = shard
    for name in ambiguous:
        pins.pop(name, None)
        locations.pop(name, None)
    return pins, frozenset(ambiguous), locations


def discovered_shard_reader(catalog, connections):
    from pg_reader.federated_reader import PostgresFederatedReader

    locations: dict[str, int] = {}

    def inventory(connect):
        with connect(None) as conn:
            return discover_generation_pins(catalog, conn)

    def discover():
        # No global uniqueness claim is possible with an unreadable shard.
        # Fail closed rather than silently accepting a potentially ambiguous pin.
        try:
            with ThreadPoolExecutor(max_workers=min(len(connections), 4)) as pool:
                observed = tuple(pool.map(inventory, connections))
        except RepoSearchError as exc:
            raise RepoSearchError(exc.code, "PostgreSQL shard inventory failed") from None
        pins, ambiguous, selected = merge_shard_pins(observed)
        locations.update(selected)
        return pins, ambiguous

    def connect(item):
        return connections[locations[item.source_id]](item)

    return PostgresFederatedReader(catalog, None, connect, discover=discover)


def build_shard_reader(catalog, options):
    return discovered_shard_reader(catalog, tuple(connection_factory(o) for o in options))


def published_reader(catalog, document, connect):
    """Use one accepted placement per source; do not inventory unrelated shards.

    Transport is supplied by the hosting adapter. The published document never
    contains connection credentials or a caller-selected endpoint.
    """
    from pg_reader.federated_reader import PostgresFederatedReader

    from theseus_repo_search.shard_routes import parse_published_routes

    try:
        routes = parse_published_routes(catalog, document)
    except (ValueError, TypeError):
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "invalid published placement") from None
    pins = {name: route.generation_id for name, route in routes.items()}

    def open_selected(item):
        return connect(routes[item.source_id])

    return PostgresFederatedReader(catalog, pins, open_selected,
                                   locations={name: route.shard_id for name, route in routes.items()})


def configured_postgres(catalog, env):
    options = connection_options(env.get("REPO_SEARCH_POSTGRES_READ_DSN"))
    if "REPO_SEARCH_POSTGRES_GENERATIONS" in env:
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "remove legacy static generation routing")
    prefix = "REPO_SEARCH_POSTGRES_READ_DSN_"
    shards = [options]
    targets = {(options["host"].replace("-pooler.", "."), options["dbname"])}
    for key in sorted(k for k in env if k.startswith(prefix)):
        if not re.fullmatch(r"0[2-9]|1[0-6]", key[len(prefix):]):
            raise RepoSearchError("BLOCKED_QUERY_PROFILE", "invalid PostgreSQL shard slot")
        additional = connection_options(env[key])
        target = (additional["host"].replace("-pooler.", "."), additional["dbname"])
        if target in targets:
            raise RepoSearchError("BLOCKED_QUERY_PROFILE", "duplicate PostgreSQL shard target")
        targets.add(target)
        shards.append(additional)
    pressure = parse_pressure(env.get("REPO_SEARCH_POSTGRES_READ_PRESSURE"))
    if len(shards) == 1:
        return build_reader(catalog, options, **({"pressure": pressure} if pressure is not None else {}))
    if pressure is not None:
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "read pressure policy requires gateway placement")
    return build_shard_reader(catalog, tuple(shards))
