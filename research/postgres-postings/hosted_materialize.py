"""Fixed GitHub-hosted direct SQL loader; no management API or serving activation."""
from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import certifi
import psycopg
from materialize import _readback, _search_controls, materialize, stage_manifest
from psycopg import sql
from runtime_postgres import connection_options

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.pg_generation import generation_id, generation_schema

# This first shard is an operator-owned fixed routing boundary, not a workflow input.
HOST = "ep-solitary-bonus-bhhptjtr.c-10.eu-central-1.aws.neon.tech"
SHARD_SOURCES = frozenset(("bignum-memory", "zeta23"))
ROLE = "repo_search_loader"
DATABASE = "repo_search"
RETRYABLE = frozenset(("08000", "08003", "08006", "40001", "40P01", "57P01", "57P02", "57P03"))


def reconcile(mode, verify, apply, pause):
    if mode not in ("verify", "materialize"):
        raise ValueError("invalid operation")
    observed = verify()
    if observed is not None:
        return observed
    if mode == "verify":
        raise ValueError("generation missing")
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
                raise ValueError("post-commit verification mismatch")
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
            raise ValueError("existing generation receipt mismatch")
        counts = _readback(conn, stage, schema)
        parity = _search_controls(conn, schema, baseline)
        if stage_manifest(stage, item) != manifest:
            raise ValueError("stage changed during verification")
    return {"generation_id": identity, "schema": schema, "status": "VERIFIED",
            "created": False, "rows": counts, "search": parity, "manifest": manifest}


def loader_options(dsn: str) -> dict[str, Any]:
    options = connection_options(dsn)
    if (options["host"], options["dbname"], options["user"]) != (HOST, DATABASE, ROLE):
        raise ValueError("unexpected loader connection target")
    return options


def main():
    if (os.environ.get("GITHUB_ACTIONS"), os.environ.get("RUNNER_ENVIRONMENT"),
            os.environ.get("GITHUB_REF")) != ("true", "github-hosted", "refs/heads/main"):
        raise ValueError("authorized hosted main workflow required")
    root = Path(__file__).resolve().parents[2]
    work = Path.cwd()
    source = (work / "source-id.txt").read_text(encoding="utf-8").strip()
    if source not in SHARD_SOURCES:
        raise ValueError("source not assigned to shard 01")
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    item = next((entry for entry in catalog.corpora if entry.source_id == source), None)
    if item is None or item.split_projection_sha256 is None:
        raise ValueError("source is not a split-pinned accepted corpus")
    stage = work / "stage"
    baseline = json.loads((work / "baseline.json").read_text(encoding="utf-8"))
    options = loader_options(os.environ["REPO_SEARCH_POSTGRES_LOAD_DSN"])

    @contextmanager
    def connect():
        with psycopg.connect(**options, sslrootcert=certifi.where(),
                             autocommit=True, connect_timeout=12) as conn:
            actual = conn.execute(
                "SELECT current_user,current_database(),"
                "pg_has_role(current_user,'neon_superuser','MEMBER'),"
                "rolsuper,rolcreatedb,rolcreaterole,rolbypassrls "
                "FROM pg_roles WHERE rolname=current_user"
            ).fetchone()
            if actual != (ROLE, DATABASE, False, False, False, False, False):
                raise ValueError("unexpected loader identity or privileges")
            yield conn

    def verify():
        with connect() as conn:
            return verify_existing(conn, stage, item, baseline)

    def apply():
        with connect() as conn:
            return materialize(conn, stage, item, baseline)

    result = reconcile(os.environ["RS_LOAD_MODE"], verify, apply, time.sleep)
    print(json.dumps({**result, "git_revision": os.environ["GITHUB_SHA"],
                      "run_id": os.environ["GITHUB_RUN_ID"],
                      "run_attempt": os.environ["GITHUB_RUN_ATTEMPT"],
                      "operation": os.environ["RS_LOAD_MODE"]}, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 -- redact all terminal diagnostics at the secret-bearing CLI boundary
        # Never publish provider diagnostics or the connection configuration.
        print(json.dumps({"status": "FAILED_OR_UNKNOWN", "error_class": type(exc).__name__,
                          "sqlstate": getattr(exc, "sqlstate", None)}))
        raise SystemExit(1) from None
