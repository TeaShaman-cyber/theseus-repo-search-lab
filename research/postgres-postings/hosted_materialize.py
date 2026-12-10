"""Fixed GitHub-hosted direct SQL loader; no management API or serving activation."""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import certifi
import psycopg
from materialize import (
    GenerationValidationError,
    materialize,
    stage_manifest,
    verify_data,
)
from psycopg import sql
from runtime_postgres import connection_options
from shard_plan import CAPACITY_BYTES, SHARD_SOURCES, reserve_bytes

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.pg_generation import generation_id, generation_schema

# This first shard is an operator-owned fixed routing boundary, not a workflow input.
HOST = "ep-solitary-bonus-bhhptjtr.c-10.eu-central-1.aws.neon.tech"
ROLE = "repo_search_loader"
DATABASE = "repo_search"
RETRYABLE = frozenset(("08000", "08003", "08006", "40001", "40P01", "57P01", "57P02", "57P03"))


class LoaderFailure(ValueError):
    """Fixed diagnostic code; never copy connection or provider error text."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def failure_receipt(exc: Exception, context: dict[str, Any]) -> dict[str, Any]:
    frames = [
        {"file": Path(frame.f_code.co_filename).name, "function": frame.f_code.co_name,
         "line": line}
        for frame, line in traceback.walk_tb(exc.__traceback__)
    ]
    return {**context, "frames": frames[-12:], "status": "FAILED_OR_UNKNOWN", "error_class": type(exc).__name__,
            "error_code": exc.code if isinstance(exc, (LoaderFailure, GenerationValidationError)) else "UNCLASSIFIED",
            "sqlstate": exc.sqlstate if isinstance(exc, psycopg.Error) else None}


def reconcile(mode, verify, apply, pause):
    if mode not in ("verify", "materialize"):
        raise LoaderFailure("INVALID_OPERATION", "invalid operation")
    observed = verify()
    if observed is not None:
        return observed
    if mode == "verify":
        raise LoaderFailure("GENERATION_MISSING", "generation missing")
    for attempt in range(1, 4):
        try:
            result = apply()
        except psycopg.Error as exc:
            if exc.sqlstate not in RETRYABLE:
                raise
            # A fresh transaction must establish the postcondition before retry.
            observed = verify()
            if observed is not None:
                return observed
            if attempt == 3:
                raise
            pause(attempt)
        else:
            observed = verify()
            if observed is None or {**result, "created": False} != observed:
                raise LoaderFailure("POST_COMMIT_MISMATCH", "post-commit verification mismatch")
            return result
    raise AssertionError("unreachable retry state")


def verify_existing(conn, stage, item, baseline):
    manifest = stage_manifest(stage, item)
    identity = generation_id(manifest)
    schema = generation_schema(identity)
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '90s'")
        conn.execute("SET LOCAL search_path = pg_catalog, pg_temp")
        if conn.execute("SELECT oid FROM pg_namespace WHERE nspname=%s", (schema,)).fetchone() is None:
            return None
        rows = conn.execute(sql.SQL("SELECT generation_id,manifest,status FROM {}").format(
            sql.Identifier(schema, "generation_receipt"))).fetchall()
        if rows != [(identity, manifest, "VERIFIED")]:
            raise LoaderFailure("RECEIPT_MISMATCH", "existing generation receipt mismatch")
        counts, parity = verify_data(conn, stage, schema, baseline)
        if stage_manifest(stage, item) != manifest:
            raise LoaderFailure("STAGE_CHANGED", "stage changed during verification")
    return {"generation_id": identity, "schema": schema, "status": "VERIFIED",
            "created": False, "rows": counts, "search": parity, "manifest": manifest}


def loader_options(dsn: str) -> dict[str, Any]:
    try:
        options = connection_options(dsn)
    except RepoSearchError:
        raise LoaderFailure("LOADER_DSN_INVALID", "invalid loader connection configuration") from None
    for field, expected, code in (
        ("host", HOST, "LOADER_HOST_MISMATCH"),
        ("dbname", DATABASE, "LOADER_DATABASE_MISMATCH"),
        ("user", ROLE, "LOADER_ROLE_MISMATCH"),
    ):
        if options[field] != expected:
            raise LoaderFailure(code, "unexpected loader connection target")
    return options


def mark_phase(context: dict[str, Any], phase: str) -> None:
    context["phase"] = phase
    print(json.dumps({"phase": phase, "event": "ENTER", "timestamp": time.time()},
                     sort_keys=True), file=sys.stderr, flush=True)


def ensure_capacity(conn, sqlite_bytes: int) -> int:
    row = conn.execute("SELECT pg_database_size(current_database())").fetchone()
    if row is None or not isinstance(row[0], int) or row[0] < 0:
        raise LoaderFailure("CAPACITY_UNKNOWN", "database capacity unavailable")
    if row[0] + reserve_bytes(sqlite_bytes) > CAPACITY_BYTES:
        raise LoaderFailure("CAPACITY_LIMIT", "shard capacity reservation exceeded")
    return row[0]


def main(context: dict[str, Any]):
    mark_phase(context, "HOSTED_AUTHORITY")
    if (os.environ.get("GITHUB_ACTIONS"), os.environ.get("RUNNER_ENVIRONMENT"),
            os.environ.get("GITHUB_REF")) != ("true", "github-hosted", "refs/heads/main"):
        raise LoaderFailure("HOSTED_AUTHORITY_REQUIRED", "authorized hosted main workflow required")
    context.update(git_revision=os.environ["GITHUB_SHA"], run_id=os.environ["GITHUB_RUN_ID"],
                   run_attempt=os.environ["GITHUB_RUN_ATTEMPT"])
    mark_phase(context, "PREPARE_STAGE")
    root = Path(__file__).resolve().parents[2]
    work = Path.cwd()
    source = (work / "source-id.txt").read_text(encoding="utf-8").strip()
    if source not in SHARD_SOURCES:
        raise LoaderFailure("UNASSIGNED_SOURCE", "source not assigned to shard 01")
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    item = next((entry for entry in catalog.corpora if entry.source_id == source), None)
    if item is None or item.split_projection_sha256 is None:
        raise LoaderFailure("UNACCEPTED_SOURCE", "source is not a split-pinned accepted corpus")
    stage = work / "stage"
    baseline = json.loads((work / "baseline.json").read_text(encoding="utf-8"))
    context.update(source_id=source, generation_id=generation_id(stage_manifest(stage, item)))
    mark_phase(context, "CONFIGURATION")
    options = loader_options(os.environ.get("REPO_SEARCH_POSTGRES_LOAD_DSN", ""))

    @contextmanager
    def connect():
        mark_phase(context, "CONNECT")
        with psycopg.connect(**options, sslrootcert=certifi.where(),
                             autocommit=True, connect_timeout=12) as conn:
            mark_phase(context, "IDENTITY")
            actual = conn.execute(
                "SELECT current_user,current_database(),"
                "pg_has_role(current_user,'neon_superuser','MEMBER'),"
                "rolsuper,rolcreatedb,rolcreaterole,rolbypassrls "
                "FROM pg_roles WHERE rolname=current_user"
            ).fetchone()
            if actual != (ROLE, DATABASE, False, False, False, False, False):
                raise LoaderFailure("LOADER_IDENTITY_MISMATCH", "unexpected loader identity or privileges")
            yield conn

    def verify():
        with connect() as conn:
            mark_phase(context, "VERIFY_GENERATION")
            return verify_existing(conn, stage, item, baseline)

    def apply():
        with connect() as conn:
            mark_phase(context, "CAPACITY")
            context["database_bytes_before"] = ensure_capacity(
                conn, (work / "split/search.sqlite").stat().st_size)
            mark_phase(context, "MATERIALIZE")
            return materialize(conn, stage, item, baseline, grant_reader=True)

    result = reconcile(os.environ["RS_LOAD_MODE"], verify, apply, time.sleep)
    print(json.dumps({**result, "git_revision": os.environ["GITHUB_SHA"],
                      "run_id": os.environ["GITHUB_RUN_ID"],
                      "run_attempt": os.environ["GITHUB_RUN_ATTEMPT"],
                      "operation": os.environ["RS_LOAD_MODE"]}, sort_keys=True))


if __name__ == "__main__":
    diagnostic_context: dict[str, Any] = {}
    try:
        main(diagnostic_context)
    except Exception as exc:  # noqa: BLE001 -- redact all terminal diagnostics at the secret-bearing CLI boundary
        # Never publish provider diagnostics or the connection configuration.
        print(json.dumps(failure_receipt(exc, diagnostic_context), sort_keys=True))
        raise SystemExit(1) from None
