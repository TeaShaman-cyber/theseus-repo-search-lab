"""Transactional import of a verified, private PostgreSQL generation stage.

The caller supplies an accepted item and a stage made by the verified exporter.
The connection is operator-controlled; no database URL or credential is stored.
There is no catalog activation or production permission change here.
"""
from __future__ import annotations

import csv
import hashlib
import io
import tempfile
from pathlib import Path
from typing import Any

from block_readback import verify_blocks, verify_local_rows
from physical_indexes import ensure_local_indexes
from psycopg import Connection, sql
from psycopg.types.json import Jsonb
from shard_plan import POINCARE_CAPACITY_BYTES, compact_layout
from verify import compare_case

from theseus_repo_search.accepted_catalog import AcceptedCorpus
from theseus_repo_search.pg_generation import (
    TABLES,
    build_manifest,
    generation_id,
    generation_schema,
)

HERE = Path(__file__).resolve().parent
ORDERS = {
    "meta": 'key COLLATE "C"', "nodes": 'id COLLATE "C"', "sources": "doc",
    "lengths": "doc", "postings": 'term COLLATE "C",doc,field',
}


def layout_files(item: AcceptedCorpus) -> tuple[Path, Path]:
    if compact_layout(item):
        return HERE / "schema-compact.sql", HERE / "finish-compact.sql"
    return HERE / "schema.sql", HERE / "finish.sql"


def statement_timeout(item: AcceptedCorpus, *, local_copy: bool = False) -> str:
    compact = compact_layout(item)
    if local_copy:
        return "900s"
    return "300s" if compact else "90s"


def check_compact_size(conn: Connection[Any], item: AcceptedCorpus) -> None:
    if compact_layout(item):
        row = conn.execute("SELECT pg_database_size(current_database())").fetchone()
        if row is None or type(row[0]) is not int or not 0 <= row[0] <= POINCARE_CAPACITY_BYTES:
            raise GenerationValidationError("CAPACITY_LIMIT", "compact database size exceeds qualification")


def check_shared_size(conn: Connection[Any], item: AcceptedCorpus, schema: str,
                      limit: int) -> None:
    """Shared database ceiling plus the existing exact compact-generation ceiling."""
    if type(limit) is not int or limit <= 0:
        raise ValueError("invalid shared database limit")
    row = conn.execute("SELECT pg_database_size(current_database())").fetchone()
    if row is None or type(row[0]) is not int or not 0 <= row[0] <= limit:
        raise GenerationValidationError("CAPACITY_LIMIT", "shared database size exceeds budget")
    if compact_layout(item):
        row = conn.execute(
            "SELECT COALESCE(sum(pg_total_relation_size(c.oid)),0)::bigint "
            "FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname=%s AND c.relkind IN ('r','m')", (schema,)
        ).fetchone()
        if row is None or type(row[0]) is not int or not 0 < row[0] <= POINCARE_CAPACITY_BYTES:
            raise GenerationValidationError("CAPACITY_LIMIT", "compact generation size exceeds qualification")


def stage_manifest(stage: Path, item: AcceptedCorpus) -> dict[str, object]:
    if item.split_projection_sha256 is None:
        raise ValueError("unaccepted split")
    schema_file, finish_file = layout_files(item)
    layout = hashlib.sha256(schema_file.read_bytes() + b"\0" + finish_file.read_bytes()).hexdigest()
    manifest = build_manifest(stage, source_id=item.source_id,
                              artifact_identity=item.artifact_identity,
                              split_pin=item.split_projection_sha256, layout_sha256=layout)
    with (stage / "meta.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    meta = dict(rows)
    if len(meta) != len(rows) or (
        meta.get("artifact_identity"), meta.get("split_projection_sha256"),
        meta.get("projection_profile")
    ) != (item.artifact_identity, item.split_projection_sha256, "repo-search-split-v1"):
        raise ValueError("stage metadata identity mismatch")
    return manifest


def _template(text: str, schema: str) -> sql.Composed:
    # Only checked-in SQL templates are used. The generation name is an Identifier.
    return sql.SQL(text.replace("rs_postings_candidate", "{schema}")).format(
        schema=sql.Identifier(schema))


def _table(schema: str, table: str) -> sql.Identifier:
    if table not in TABLES:
        raise ValueError("unknown projection table")
    return sql.Identifier(schema, table)


def _apply(conn: Connection[Any], path: Path, schema: str) -> None:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            conn.execute(_template(line, schema))


def _copy_in(conn: Connection[Any], stage: Path, schema: str) -> None:
    for table in TABLES:
        statement = sql.SQL(r"COPY {} FROM STDIN WITH (FORMAT csv,NULL '\N')").format(
            _table(schema, table))
        with (stage / (table + ".csv")).open("rb") as stream, conn.cursor().copy(statement) as copy:
            while chunk := stream.read(1024 * 1024):
                copy.write(chunk)


def _readback(conn: Connection[Any], stage: Path, schema: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    # Corpus rows can be long; comparison remains streaming and exact at CSV-value level.
    csv.field_size_limit(2**31 - 1)
    for table in TABLES:
        statement = sql.SQL(
            r"COPY (SELECT * FROM {} ORDER BY {}) TO STDOUT WITH (FORMAT csv,NULL '\N')"
        ).format(_table(schema, table), sql.SQL(ORDERS[table]))
        with tempfile.TemporaryFile(mode="w+b") as observed:
            with conn.cursor().copy(statement) as copy:
                for chunk in copy:
                    observed.write(chunk)
            observed.seek(0)
            with (stage / (table + ".csv")).open(newline="", encoding="utf-8") as expected, \
                    io.TextIOWrapper(observed, encoding="utf-8", newline="") as decoded:
                count = 0
                for a, b in zip(csv.reader(expected), csv.reader(decoded), strict=True):
                    if a != b:
                        raise ValueError(f"{table} readback mismatch at row {count}")
                    count += 1
                counts[table] = count
    return counts


def _search_controls(conn: Connection[Any], schema: str, baseline: dict[str, Any]) -> dict[str, object]:
    controls = baseline["controls"]
    if not controls:
        raise ValueError("empty search baseline")
    text = (HERE.parent / "stateless-serving/pg_reader/scorer.sql").read_text(encoding="utf-8").replace(
        "convert_from(decode(:'phrases_hex','hex'),'UTF8')::jsonb", "%s::jsonb"
    ).replace(":'mode'", "%s")
    statement = _template(text, schema)
    errors = []
    for index, expected in enumerate(controls):
        row = conn.execute(statement, (Jsonb(expected["phrases"]), expected["op"])).fetchone()
        if row is None:
            raise ValueError("missing search result")
        errors.append(compare_case(expected, row[0], index))
    return {"controls": len(controls), "max_abs_error": max(errors)}


class GenerationValidationError(ValueError):
    """Fixed diagnostic classification shared by import and readback."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def verify_data(conn: Connection[Any], stage: Path, schema: str,
                baseline: dict[str, Any], *, compact: bool = False,
                local_copy: bool = False) -> tuple[dict[str, int], dict[str, object]]:
    try:
        counts = (verify_local_rows(conn, stage, schema, compact=compact) if local_copy
                  else verify_blocks(conn, stage, schema, compact=compact)["rows"])
    except ValueError:
        raise GenerationValidationError("ROWS_MISMATCH", "generation readback mismatch") from None
    try:
        parity = _search_controls(conn, schema, baseline)
    except ValueError:
        raise GenerationValidationError("SCORER_MISMATCH", "generation search mismatch") from None
    return counts, parity


READER_ROLE = "repo_search_reader"


def grant_verified_reader(conn: Connection[Any], schema: str) -> None:
    role = sql.Identifier(READER_ROLE)
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), role))
    for table in (*TABLES, "generation_receipt"):
        conn.execute(sql.SQL("GRANT SELECT ON TABLE {} TO {}").format(
            sql.Identifier(schema, table), role))


def materialize(conn: Connection[Any], stage: Path, item: AcceptedCorpus,
                baseline: dict[str, Any], *, grant_reader: bool = False,
                shared_database_limit: int | None = None, local_copy: bool = False) -> dict[str, object]:
    if not conn.autocommit:
        raise ValueError("an independent autocommit connection is required")
    if shared_database_limit is not None and (type(shared_database_limit) is not int or shared_database_limit <= 0):
        raise ValueError("invalid shared database limit")
    if local_copy and (shared_database_limit is None or conn.info.host != "/var/run/postgresql"):
        raise ValueError("local COPY requires the shared local database socket")
    manifest = stage_manifest(stage, item)
    identity = generation_id(manifest)
    schema = generation_schema(identity)
    receipt_table = sql.Identifier(schema, "generation_receipt")
    lock = int.from_bytes(bytes.fromhex(identity)[:8], "big", signed=True)
    with conn.transaction():
        conn.execute("SELECT set_config('statement_timeout', %s, true)", (statement_timeout(item, local_copy=local_copy),))
        conn.execute("SET LOCAL search_path = pg_catalog, pg_temp")
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (lock,))
        exists = conn.execute("SELECT oid FROM pg_namespace WHERE nspname=%s", (schema,)).fetchone()
        if exists is None:
            schema_file, finish_file = layout_files(item)
            _apply(conn, schema_file, schema)
            _copy_in(conn, stage, schema)
            _apply(conn, finish_file, schema)
        else:
            rows = conn.execute(sql.SQL("SELECT generation_id,manifest,status FROM {}").format(
                receipt_table)).fetchall()
            if rows != [(identity, manifest, "VERIFIED")]:
                raise ValueError("existing generation receipt mismatch")
        if local_copy:
            ensure_local_indexes(conn, schema)
        counts, parity = verify_data(conn, stage, schema, baseline, compact=compact_layout(item), local_copy=local_copy)
        if stage_manifest(stage, item) != manifest:
            raise ValueError("stage changed during materialization")
        if exists is None:
            conn.execute(sql.SQL(
                "CREATE TABLE {}(generation_id text PRIMARY KEY,manifest jsonb NOT NULL,"
                "status text NOT NULL CHECK(status='VERIFIED'))"
            ).format(receipt_table))
            conn.execute(sql.SQL("INSERT INTO {} VALUES (%s,%s,'VERIFIED')").format(receipt_table),
                         (identity, Jsonb(manifest)))
            if grant_reader:
                grant_verified_reader(conn, schema)
        if shared_database_limit is None:
            check_compact_size(conn, item)
        else:
            check_shared_size(conn, item, schema, shared_database_limit)
    return {"generation_id": identity, "schema": schema, "status": "VERIFIED",
            "created": exists is None, "rows": counts, "search": parity, "manifest": manifest,
            "readback_profile": "ordered-local-copy-v1" if local_copy else "ordered-sha256-block-v1"}
