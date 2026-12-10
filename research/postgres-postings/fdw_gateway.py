"""Publish verified remote generations into the one PostgreSQL reader gateway."""
from __future__ import annotations

import json
import os
import re
from contextlib import suppress
from pathlib import Path
from typing import Any

from hosted_materialize import LoaderFailure, read_loader_uri
from materialize import READER_ROLE
from psycopg import sql
from psycopg.types.json import Jsonb
from runtime_postgres import (
    connection_options,
    discover_generation_pins,
    select_generation_pins,
)
from shard_plan import shard_config

from theseus_repo_search.accepted_catalog import (
    AcceptedCatalog,
    AcceptedCorpus,
    load_accepted_catalog,
)
from theseus_repo_search.pg_generation import TABLES, generation_schema

_DATABASE = "repo_search"
_GATEWAY_SHARD = "01"
_REMOTE_SHARD = re.compile(r"0[2-9]|[1-9][0-9]")


def gateway_server_name(shard_id: str) -> str:
    if not _REMOTE_SHARD.fullmatch(shard_id):
        raise ValueError("invalid remote shard")
    shard_config(shard_id)
    return f"repo_search_shard_{shard_id}"


def validate_remote_options(shard_id: str, options: dict[str, Any]) -> dict[str, Any]:
    config = shard_config(shard_id)
    expected = {
        "host": config["host"],
        "port": 5432,
        "dbname": _DATABASE,
        "user": READER_ROLE,
    }
    if any(options.get(field) != value for field, value in expected.items()):
        raise LoaderFailure("FDW_REMOTE_IDENTITY", "unexpected remote reader configuration")
    if not options.get("password"):
        raise LoaderFailure("FDW_REMOTE_IDENTITY", "remote reader credential missing")
    return options


def _server_options(conn, server: str) -> dict[str, str] | None:
    row = conn.execute(
        "SELECT s.srvoptions FROM pg_foreign_server s WHERE s.srvname=%s",
        (server,),
    ).fetchone()
    if row is None:
        return None
    return dict(conn.execute(
        "SELECT option_name,option_value FROM pg_options_to_table(%s::text[])",
        (row[0],),
    ).fetchall())


def _expected_server_options(options: dict[str, Any]) -> dict[str, str]:
    sslmode = "disable" if options.get("sslmode") == "disable" else "require"
    return {
        "host": str(options["host"]),
        "port": str(options["port"]),
        "dbname": str(options["dbname"]),
        "sslmode": sslmode,
        "channel_binding": "disable" if sslmode == "disable" else str(
            options.get("channel_binding", "prefer")
        ),
    }


def verified_remote_records(
    catalog: AcceptedCatalog,
    conn,
    assigned_sources: tuple[str, ...],
) -> list[tuple[AcceptedCorpus, str, dict[str, object]]]:
    pins, ambiguous = discover_generation_pins(catalog, conn)
    if ambiguous.intersection(assigned_sources):
        raise LoaderFailure("FDW_REMOTE_AMBIGUOUS", "ambiguous remote generation")
    by_name = {item.source_id: item for item in catalog.corpora}
    records: list[tuple[AcceptedCorpus, str, dict[str, object]]] = []
    for source_id in assigned_sources:
        identity = pins.get(source_id)
        item = by_name.get(source_id)
        if identity is None or item is None:
            raise LoaderFailure("FDW_REMOTE_MISSING", "assigned remote generation unavailable")
        schema = generation_schema(identity)
        row = conn.execute(
            sql.SQL("SELECT generation_id,manifest,status FROM {}").format(
                sql.Identifier(schema, "generation_receipt")
            )
        ).fetchone()
        if row is None:
            raise LoaderFailure("FDW_REMOTE_MISSING", "remote generation receipt missing")
        selected, conflicts = select_generation_pins(catalog, [(schema, *row)])
        if conflicts or selected.get(source_id) != identity:
            raise LoaderFailure("FDW_REMOTE_INTEGRITY", "remote generation receipt mismatch")
        manifest = row[1]
        if not isinstance(manifest, dict):
            raise LoaderFailure("FDW_REMOTE_INTEGRITY", "remote generation manifest invalid")
        records.append((item, identity, manifest))
    return records


def install_gateway(
    conn,
    remote_options: dict[str, Any],
    shard_id: str,
    records: list[tuple[AcceptedCorpus, str, dict[str, object]]],
) -> dict[str, object]:
    """Atomically expose foreign data tables plus local verified receipts."""
    server = gateway_server_name(shard_id)
    expected_server = _expected_server_options(remote_options)
    created = 0
    with conn.transaction():
        conn.execute("SET LOCAL statement_timeout = '90s'")
        conn.execute("SET LOCAL search_path = pg_catalog, pg_temp")
        extension = conn.execute(
            "SELECT 1 FROM pg_extension WHERE extname='postgres_fdw'"
        ).fetchone()
        allowed = conn.execute(
            "SELECT has_foreign_data_wrapper_privilege(current_user,'postgres_fdw','USAGE')"
        ).fetchone()
        if extension is None or allowed != (True,):
            raise LoaderFailure("FDW_BOOTSTRAP_MISSING", "gateway FDW bootstrap missing")
        observed = _server_options(conn, server)
        if observed is None:
            conn.execute(sql.SQL(
                "CREATE SERVER {} FOREIGN DATA WRAPPER postgres_fdw "
                "OPTIONS (host {},port {},dbname {},sslmode {},channel_binding {})"
            ).format(
                sql.Identifier(server),
                sql.Literal(expected_server["host"]),
                sql.Literal(expected_server["port"]),
                sql.Literal(expected_server["dbname"]),
                sql.Literal(expected_server["sslmode"]),
                sql.Literal(expected_server["channel_binding"]),
            ))
        elif observed != expected_server:
            raise LoaderFailure("FDW_SERVER_MISMATCH", "existing foreign server differs")

        local_user = conn.execute("SELECT current_user").fetchone()[0]
        if local_user != "repo_search_loader":
            raise LoaderFailure("FDW_GATEWAY_IDENTITY", "unexpected FDW installer role")
        for mapped_role in (local_user, READER_ROLE):
            conn.execute(sql.SQL("DROP USER MAPPING IF EXISTS FOR {} SERVER {}").format(
                sql.Identifier(mapped_role), sql.Identifier(server)))
            conn.execute(sql.SQL(
                "CREATE USER MAPPING FOR {} SERVER {} OPTIONS (user {},password {})"
            ).format(
                sql.Identifier(mapped_role),
                sql.Identifier(server),
                sql.Literal(str(remote_options["user"])),
                sql.Literal(str(remote_options["password"])),
            ))
        conn.execute(sql.SQL("GRANT USAGE ON FOREIGN SERVER {} TO {}").format(
            sql.Identifier(server), sql.Identifier(READER_ROLE)))

        for item, identity, manifest in records:
            schema = generation_schema(identity)
            existing = conn.execute(
                "SELECT oid FROM pg_namespace WHERE nspname=%s", (schema,)
            ).fetchone()
            if existing is None:
                conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
                table_list = sql.SQL(",").join(sql.Identifier(table) for table in TABLES)
                conn.execute(sql.SQL(
                    "IMPORT FOREIGN SCHEMA {} LIMIT TO ({}) FROM SERVER {} INTO {}"
                ).format(
                    sql.Identifier(schema), table_list,
                    sql.Identifier(server), sql.Identifier(schema),
                ))
                receipt = sql.Identifier(schema, "generation_receipt")
                conn.execute(sql.SQL(
                    "CREATE TABLE {}(generation_id text PRIMARY KEY,manifest jsonb NOT NULL,"
                    "status text NOT NULL CHECK(status='VERIFIED'))"
                ).format(receipt))
                conn.execute(sql.SQL("INSERT INTO {} VALUES (%s,%s,'VERIFIED')").format(receipt),
                             (identity, Jsonb(manifest)))
                created += 1
            kinds = dict(conn.execute(
                """SELECT c.relname,c.relkind FROM pg_class c
                   JOIN pg_namespace n ON n.oid=c.relnamespace
                   WHERE n.nspname=%s AND c.relname=ANY(%s)""",
                (schema, [*TABLES, "generation_receipt"]),
            ).fetchall())
            if kinds.get("generation_receipt") != "r" or any(
                kinds.get(table) != "f" for table in TABLES
            ):
                raise LoaderFailure("FDW_SCHEMA_MISMATCH", "gateway generation shape differs")
            receipt_row = conn.execute(sql.SQL(
                "SELECT generation_id,manifest,status FROM {}"
            ).format(sql.Identifier(schema, "generation_receipt"))).fetchall()
            if receipt_row != [(identity, manifest, "VERIFIED")]:
                raise LoaderFailure("FDW_RECEIPT_MISMATCH", "gateway generation receipt differs")
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                sql.Identifier(schema), sql.Identifier(READER_ROLE)))
            for table in (*TABLES, "generation_receipt"):
                conn.execute(sql.SQL("GRANT SELECT ON TABLE {} TO {}").format(
                    sql.Identifier(schema, table), sql.Identifier(READER_ROLE)))
        conn.execute(sql.SQL("DROP USER MAPPING FOR {} SERVER {}").format(
            sql.Identifier(local_user), sql.Identifier(server)))
    return {
        "status": "VERIFIED",
        "shard_id": shard_id,
        "server": server,
        "sources": [item.source_id for item, _, _ in records],
        "generations": [identity for _, identity, _ in records],
        "created": created,
    }


def _connect(options: dict[str, Any]):
    import certifi
    import psycopg

    return psycopg.connect(
        **options,
        sslrootcert=certifi.where(),
        autocommit=True,
        prepare_threshold=None,
        connect_timeout=8,
    )


def main() -> None:
    shard_id = os.environ["RS_SHARD_ID"]
    if shard_id == _GATEWAY_SHARD:
        raise LoaderFailure("FDW_LOCAL_SHARD", "gateway publication requires remote shard")
    root = Path(__file__).resolve().parents[2]
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    config = shard_config(shard_id)
    gateway_path = os.environ["REPO_SEARCH_GATEWAY_LOAD_DSN_FILE"]
    remote_path = os.environ["REPO_SEARCH_REMOTE_READ_DSN_FILE"]
    try:
        gateway_dsn = read_loader_uri(gateway_path)
        remote_dsn = read_loader_uri(remote_path)
    finally:
        with suppress(OSError):
            Path(gateway_path).unlink()
        with suppress(OSError):
            Path(remote_path).unlink()
    gateway_options = connection_options(gateway_dsn)
    gateway_cfg = shard_config(_GATEWAY_SHARD)
    if (
        gateway_options["host"] != gateway_cfg["host"]
        or gateway_options["dbname"] != _DATABASE
        or gateway_options["user"] != "repo_search_loader"
    ):
        raise LoaderFailure("FDW_GATEWAY_IDENTITY", "unexpected gateway loader configuration")
    remote_options = validate_remote_options(shard_id, connection_options(remote_dsn))
    with _connect(remote_options) as remote:
        identity = remote.execute(
            """SELECT current_user,current_database(),
                      has_database_privilege(current_user,current_database(),'CREATE'),
                      pg_has_role(current_user,'neon_superuser','MEMBER')"""
        ).fetchone()
        if identity != (READER_ROLE, _DATABASE, False, False):
            raise LoaderFailure("FDW_REMOTE_IDENTITY", "unexpected remote reader privileges")
        records = verified_remote_records(catalog, remote, config["sources"])
    with _connect(gateway_options) as gateway:
        identity = gateway.execute(
            """SELECT current_user,current_database(),
                      has_database_privilege(current_user,current_database(),'CREATE'),
                      pg_has_role(current_user,'neon_superuser','MEMBER')"""
        ).fetchone()
        if identity != ("repo_search_loader", _DATABASE, True, False):
            raise LoaderFailure("FDW_GATEWAY_IDENTITY", "unexpected gateway loader privileges")
        result = install_gateway(gateway, remote_options, shard_id, records)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - never leak secret-bearing diagnostics
        code = exc.code if isinstance(exc, LoaderFailure) else "FDW_GATEWAY_FAILED"
        print(json.dumps({"status": "FAILED", "error_code": code}, sort_keys=True))
        raise SystemExit(1) from None
