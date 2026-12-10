"""Hosted Actions only: accepted generation rollback, import and replay."""
import asyncio
import copy
import json
import os
import sqlite3
import tempfile
from pathlib import Path

import psycopg
from hosted_materialize import reconcile, verify_existing
from materialize import GenerationValidationError, materialize, stage_manifest
from mcp_canary import verify_data_transition, verify_mcp
from prepare_accepted import prepare_accepted
from reader_canary import verify_reader

from theseus_repo_search.pg_generation import generation_id, generation_schema


def connection(database="repo_search_ci"):
    if database not in ("repo_search_ci", "repo_search_ci_shard02"):
        raise ValueError("unknown disposable fixture database")
    return psycopg.connect(host="127.0.0.1", hostaddr="127.0.0.1", port=os.environ["PGPORT"],
                           dbname=database, user="postgres",
                           password=os.environ["PGPASSWORD"], sslmode="disable",
                           connect_timeout=5, autocommit=True)


def verify_fdw_gateway(catalog, local_item, local_generation, remote_item, remote_generation, remote_connect):
    """Serve a remote accepted generation through one gateway DB connection."""
    from contextlib import closing, contextmanager

    from pg_reader.reader import _ranked_statement, open_generation
    from psycopg import sql
    from psycopg.types.json import Jsonb
    from runtime_postgres import published_reader

    from theseus_repo_search.pg_postings import tokenize_phrases

    schema = generation_schema(remote_generation)
    server = "repo_search_fdw_shard02"
    remote_role = "repo_search_fdw_remote"
    remote_password = os.environ["PGPASSWORD"]
    with connection() as conn:
        host, port = conn.execute(
            "SELECT host(inet_server_addr()),inet_server_port()"
        ).fetchone()
        if not host or not port:
            raise AssertionError("gateway PostgreSQL address unavailable")
        if conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (remote_role,)).fetchone() is None:
            conn.execute(sql.SQL(
                "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE"
            ).format(sql.Identifier(remote_role), sql.Literal(remote_password)))
        conn.execute("CREATE EXTENSION IF NOT EXISTS postgres_fdw")
        conn.execute(sql.SQL(
            "CREATE SERVER {} FOREIGN DATA WRAPPER postgres_fdw "
            "OPTIONS (host {}, port {}, dbname {}, sslmode {})"
        ).format(sql.Identifier(server), sql.Literal(host), sql.Literal(str(port)),
                 sql.Literal("repo_search_ci_shard02"), sql.Literal("disable")))
        for local_role in ("postgres", "repo_search_reader"):
            conn.execute(sql.SQL(
                "CREATE USER MAPPING FOR {} SERVER {} OPTIONS (user {}, password {})"
            ).format(sql.Identifier(local_role), sql.Identifier(server),
                     sql.Literal(remote_role), sql.Literal(remote_password)))
        conn.execute(sql.SQL("GRANT USAGE ON FOREIGN SERVER {} TO repo_search_reader").format(
            sql.Identifier(server)))
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        conn.execute(sql.SQL("IMPORT FOREIGN SCHEMA {} FROM SERVER {} INTO {}").format(
            sql.Identifier(schema), sql.Identifier(server), sql.Identifier(schema)))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO repo_search_reader").format(
            sql.Identifier(schema)))
        conn.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO repo_search_reader").format(
            sql.Identifier(schema)))

    with remote_connect() as conn:
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
            sql.Identifier(schema), sql.Identifier(remote_role)))
        conn.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
            sql.Identifier(schema), sql.Identifier(remote_role)))
        if conn.execute("SELECT has_database_privilege(%s,current_database(),'CREATE')",
                        (remote_role,)).fetchone() != (False,):
            raise AssertionError("FDW remote reader has database CREATE")

    routes = {"schema": "theseus.repo-search.published-routes.v1", "routes": [
        {"source_id": corpus.source_id, "artifact_identity": corpus.artifact_identity,
         "split_pin": corpus.split_projection_sha256, "generation_id": identity,
         "shard_id": shard}
        for corpus, identity, shard in (
            (local_item, local_generation, "shard-01"),
            (remote_item, remote_generation, "shard-02"),
        )
    ]}

    @contextmanager
    def gateway_connect(_route):
        with connection() as conn:
            conn.execute("SET ROLE repo_search_reader")
            yield conn

    try:
        reader = published_reader(catalog, routes, gateway_connect)
        result = reader.search_catalog(catalog, query="readBytesLE", mode="evidence", limit=5)
        if result.searched_corpora != 2 or result.unavailable_corpora or not result.hits:
            raise AssertionError("single-DSN FDW gateway search did not preserve corpus coverage")
        remote_result = reader.search_catalog(
            catalog,
            query="lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero",
            source_id=remote_item.source_id,
            mode="evidence",
            limit=1,
        )
        if (remote_result.searched_corpora != 1 or remote_result.unavailable_corpora
                or len(remote_result.hits) != 1
                or remote_result.hits[0].source_id != remote_item.source_id
                or remote_result.hits[0].hit.declaration_id
                   != "lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero"):
            raise AssertionError("remote FDW generation did not return its positive witness")

        with gateway_connect(None) as conn, open_generation(conn, remote_item, remote_generation):
            with closing(sqlite3.connect(":memory:")) as tokenizer:
                phrases = tokenize_phrases(tokenizer, ["readBytesLE"])
            plan = conn.execute(
                sql.SQL("EXPLAIN (VERBOSE,COSTS OFF) ") + sql.SQL(_ranked_statement()),
                (Jsonb(phrases), "OR", 10),
            ).fetchall()
        plan_text = "\n".join(str(row[0]) for row in plan)
        remote_sql = [
            line.split("Remote SQL:", 1)[1].strip()
            for line in plan_text.splitlines()
            if "Remote SQL:" in line
        ]
        postings_sql = [statement for statement in remote_sql if ".postings" in statement]
        if (not postings_sql or any(" WHERE " not in statement.upper() for statement in postings_sql)
                or not any(".lengths" in statement for statement in remote_sql)
                or not any(".sources" in statement for statement in remote_sql)):
            raise AssertionError("FDW scorer has an unfiltered postings scan or missing remote tables")
        return {"single_gateway_dsn": True, "searched_corpora": result.searched_corpora,
                "hits": len(result.hits), "remote_hits": len(remote_result.hits),
                "remote_sql_pushdown": True,
                "plan_sha256": __import__("hashlib").sha256(plan_text.encode()).hexdigest()}
    finally:
        with connection() as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
            conn.execute(sql.SQL("DROP USER MAPPING IF EXISTS FOR repo_search_reader SERVER {}").format(
                sql.Identifier(server)))
            conn.execute(sql.SQL("DROP USER MAPPING IF EXISTS FOR postgres SERVER {}").format(
                sql.Identifier(server)))
            conn.execute(sql.SQL("DROP SERVER IF EXISTS {}").format(sql.Identifier(server)))



def verify_generation(work: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    item = prepare_accepted(root, work, "bignum-memory")
    stage = work / "stage"
    baseline = json.loads((work / "baseline.json").read_text(encoding="utf-8"))
    schema = generation_schema(generation_id(stage_manifest(stage, item)))
    bad = copy.deepcopy(baseline)
    bad["controls"][0]["count"] += 1
    with connection() as conn:
        conn.execute("CREATE ROLE repo_search_reader NOLOGIN")
        try:
            materialize(conn, stage, item, bad, grant_reader=True)
        except GenerationValidationError as exc:
            if exc.code != "SCORER_MISMATCH":
                raise
        else:
            raise AssertionError("incorrect search oracle accepted")
        if conn.execute("SELECT oid FROM pg_namespace WHERE nspname=%s", (schema,)).fetchone() is not None:
            raise AssertionError("failed generation was not rolled back")
    def hosted_verify():
        with connection() as conn:
            return verify_existing(conn, stage, item, baseline)

    def hosted_apply():
        with connection() as conn:
            return materialize(conn, stage, item, baseline, grant_reader=True)

    first = reconcile("materialize", hosted_verify, hosted_apply, lambda _: None)
    with connection() as conn:
        before = conn.execute("SELECT oid FROM pg_namespace WHERE nspname=%s", (schema,)).fetchone()
        replay = materialize(conn, stage, item, baseline)
        after = conn.execute("SELECT oid FROM pg_namespace WHERE nspname=%s", (schema,)).fetchone()
    if not first["created"] or replay["created"] or before is None or before != after:
        raise AssertionError("generation replay not idempotent")

    def unexpected_write():
        raise AssertionError("existing generation must not be written")

    if reconcile("verify", hosted_verify, unexpected_write, lambda _: None) != replay:
        raise AssertionError("hosted read-only verification differs")
    if reconcile("materialize", hosted_verify, unexpected_write, lambda _: None) != replay:
        raise AssertionError("hosted idempotent readback differs")
    if {**first, "created": False} != replay:
        raise AssertionError("generation readback differs after restart")
    with connection() as conn:
        conn.execute("SET ROLE repo_search_reader")
        if conn.execute("SELECT has_database_privilege(current_user,current_database(),'CREATE')").fetchone() != (False,):
            raise AssertionError("reader has database CREATE")
        reader = verify_reader(conn, item, str(first["generation_id"]), work / "split/search.sqlite", baseline)
    mcp = asyncio.run(verify_mcp(root, work, item, str(first["generation_id"]), connection))
    second_work = work / "second"
    second_work.mkdir()
    selected = prepare_accepted(root, second_work, "theseus-digamma")
    second_baseline = json.loads((second_work / "baseline.json").read_text())

    def second_connection():
        return connection("repo_search_ci_shard02")

    def publish(expected, factory):
        if selected != expected:
            raise AssertionError("second catalog entry differs")
        with factory() as conn:
            result = materialize(conn, second_work / "stage", selected, second_baseline, grant_reader=True)
        if not result["created"] or result["status"] != "VERIFIED":
            raise AssertionError("second generation was not published")

    with connection() as conn:
        conn.execute("CREATE DATABASE repo_search_ci_shard02")
    multi = asyncio.run(verify_data_transition(
        root, item, connection, lambda expected: publish(expected, second_connection),
        second_connect=second_connection))
    if multi != {"same_app": True, "before": 1, "pending_unavailable": 1,
                 "after": 2, "frozen_snapshot": True}:
        raise AssertionError("cross-shard transition failed")
    from contextlib import contextmanager
    from dataclasses import replace

    from runtime_postgres import discovered_shard_reader

    from theseus_repo_search.accepted_catalog import load_accepted_catalog

    def restricted(factory):
        @contextmanager
        def connect(_):
            with factory() as conn:
                conn.execute("SET ROLE repo_search_reader")
                yield conn
        return connect

    accepted = load_accepted_catalog(root / "producer/accepted-corpora.json")
    catalog = replace(accepted, corpora=(item, selected))
    # The published placement identifies one verified location per accepted
    # source. The unused duplicate from the earlier fixture must not dictate
    # availability of the authoritative placement.
    from runtime_postgres import published_reader

    routes = {"schema": "theseus.repo-search.published-routes.v1", "routes": [
        {"source_id": corpus.source_id, "artifact_identity": corpus.artifact_identity,
         "split_pin": corpus.split_projection_sha256, "generation_id": identity,
         "shard_id": shard}
        for corpus, identity, shard in (
            (item, first["generation_id"], "shard-01"),
            (selected, generation_id(stage_manifest(second_work / "stage", selected)), "shard-02"),
        )
    ]}
    healthy_connections = {"shard-01": restricted(connection),
                           "shard-02": restricted(second_connection)}

    def route_connection(route):
        return healthy_connections[route.shard_id](None)

    routed = published_reader(catalog, routes, route_connection)
    healthy = routed.search_catalog(catalog, query="readBytesLE", mode="evidence", limit=5)
    if healthy.searched_corpora != 2 or healthy.unavailable_corpora:
        raise AssertionError("published placement healthy coverage differs")
    if not healthy.hits:
        raise AssertionError("positive healthy search witness missing")

    @contextmanager
    def unavailable_connection(route):
        if route.shard_id == "shard-02":
            raise psycopg.errors.ConnectionFailure()
        with route_connection(route) as conn:
            yield conn

    degraded = published_reader(catalog, routes, unavailable_connection).search_catalog(
        catalog, query="readBytesLE", mode="evidence", limit=5)
    if (degraded.searched_corpora != 1 or len(degraded.unavailable_corpora) != 1
            or degraded.unavailable_corpora[0].source_id != selected.source_id
            or not degraded.hits or any(h.source_id != item.source_id for h in degraded.hits)):
        raise AssertionError("published placement did not preserve healthy hits")
    multi["published_route_healthy_coverage"] = 2
    multi["published_route_degraded_coverage"] = 1
    multi["published_route_healthy_hits_preserved"] = True
    fdw = verify_fdw_gateway(catalog, item, str(first["generation_id"]), selected,
                             generation_id(stage_manifest(second_work / "stage", selected)),
                             second_connection)
    multi["fdw_gateway"] = fdw
    transition = asyncio.run(verify_data_transition(
        root, item, connection, lambda expected: publish(expected, connection)))
    multi_reader = discovered_shard_reader(catalog, (restricted(connection), restricted(second_connection)))
    # Digamma is now genuinely present on both fixture databases.
    result = multi_reader.search_catalog(catalog, query="readBytesLE", mode="evidence", limit=5)
    if (result.searched_corpora != 1 or len(result.unavailable_corpora) != 1
            or result.unavailable_corpora[0].source_id != selected.source_id
            or result.unavailable_corpora[0].code != "BLOCKED_PROJECTION_INTEGRITY"):
        raise AssertionError("cross-shard duplicate was not explicitly denied")
    multi["duplicate_denied"] = True
    print(json.dumps({**first, "reader": reader, "mcp": mcp, "transition": transition, "multi_shard_transition": multi,
                      "rollback_verified": True, "replay_verified": True,
                      "git_revision": os.environ["EXPECTED_SHA"]}, sort_keys=True))


def main() -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise RuntimeError("hosted Actions fixture service required")
    with tempfile.TemporaryDirectory(prefix="rs-generation-") as directory:
        verify_generation(Path(directory))


if __name__ == "__main__":
    main()
