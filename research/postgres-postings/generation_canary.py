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
from materialize import (
    GenerationValidationError,
    _readback,
    materialize,
    stage_manifest,
)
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


def verify_pressure_admission(catalog, restricted, local_item, remote_item):
    """Exercise operator policy against real discovered FDW placements."""
    from contextlib import contextmanager

    from pg_reader.observations import capture_postgres
    from pg_reader.pressure import ReadPressure
    from runtime_postgres import discovered_reader

    # The real gateway inventory remains complete, but only admitted
    # generations open query connections. No provider outage is inferred.
    pressure_receipts = {}
    for label, policy in (
            ("blocked", ReadPressure(frozenset({"shard-02"}), frozenset())),
            ("scoped", ReadPressure(frozenset(), frozenset({"shard-02"})))):
        opened: list[str | None] = []
        @contextmanager
        def tracked(target, opened=opened):
            opened.append(target.source_id if target else None)
            with restricted(target) as conn:
                yield conn
        with capture_postgres() as observed:
            limited = discovered_reader(catalog, tracked, pressure=policy)
            broad = limited.search_catalog(catalog, query="readBytesLE", mode="evidence", limit=5)
            if (broad.searched_corpora != 1 or not broad.hits
                    or [x.source_id for x in broad.unavailable_corpora] != [remote_item.source_id]
                    or opened != [None, local_item.source_id]):
                raise AssertionError("pressure did not preserve roster and avoid remote connection")
            scoped = limited.search_catalog(catalog,
                query="lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero",
                source_id=remote_item.source_id, mode="evidence", limit=1)
            if label == "scoped":
                if scoped.searched_corpora != 1 or not scoped.hits or opened[-1] != remote_item.source_id:
                    raise AssertionError("scoped pressure recovery failed")
            elif scoped.searched_corpora != 0 or opened != [None, local_item.source_id]:
                raise AssertionError("blocked shard attempted scoped query")
            rows = observed.receipt()
            if rows["retry_count"] != 0 or not any(a["error_class"] ==
                    ("SHARD_PRESSURE_VETO" if label == "blocked" else "SHARD_PRESSURE_SCOPED_ONLY")
                    and a["outcome"] == "SKIPPED" for a in rows["attempts"]):
                raise AssertionError("pressure admission not visible")
        pressure_receipts[label] = {"broad_searched": broad.searched_corpora,
                                   "scoped_searched": scoped.searched_corpora, "observation":rows}
    return pressure_receipts



def verify_fdw_gateway(catalog, local_item, local_generation, remote_item, remote_generation, remote_connect, remote_split, remote_baseline):
    """Expose one remote generation through the current single-DSN discovery path."""
    from contextlib import closing, contextmanager

    from fdw_gateway import install_gateway
    from fixture_traffic import measure
    from pg_reader.observations import capture_postgres
    from pg_reader.reader import (
        _ranked_statement,
        _runtime_terms,
        open_generation,
        ranked_hydrated,
    )
    from psycopg import sql
    from psycopg.types.json import Jsonb
    from runtime_postgres import discovered_reader

    from theseus_repo_search.overlap import scan_catalog_overlap
    from theseus_repo_search.pg_postings import tokenize_phrases

    schema = generation_schema(remote_generation)
    password = os.environ["PGPASSWORD"]
    with connection() as conn:
        host, port = conn.execute(
            "SELECT host(inet_server_addr()),inet_server_port()"
        ).fetchone()
        if not host or not port:
            raise AssertionError("gateway PostgreSQL address unavailable")
        conn.execute(sql.SQL("ALTER ROLE repo_search_reader LOGIN PASSWORD {}").format(
            sql.Literal(password)))

    with remote_connect() as remote:
        row = remote.execute(
            sql.SQL("SELECT generation_id,manifest,status FROM {}").format(
                sql.Identifier(schema, "generation_receipt")
            )
        ).fetchone()
        if row is None or row[0] != remote_generation or row[2] != "VERIFIED":
            raise AssertionError("remote generation receipt missing")
        manifest = row[1]

    remote_options = {
        "host": host,
        "port": int(port),
        "dbname": "repo_search_ci_shard02",
        "user": "repo_search_reader",
        "password": password,
        "sslmode": "disable",
        "channel_binding": "disable",
    }
    with connection() as gateway:
        gateway.execute("SET ROLE repo_search_owner")
        published = install_gateway(
            gateway, remote_options, "02", [(remote_item, remote_generation, manifest)]
        )
        if published["created"] != 1 or published["sources"] != [remote_item.source_id]:
            raise AssertionError("FDW gateway publication receipt differs")

    @contextmanager
    def restricted(_):
        with connection() as conn:
            conn.execute("SET ROLE repo_search_reader")
            yield conn

    try:
        reader = discovered_reader(catalog, restricted)
        result = reader.search_catalog(catalog, query="readBytesLE", mode="evidence", limit=5)
        if result.searched_corpora != 2 or result.unavailable_corpora or not result.hits:
            raise AssertionError("current discovery did not preserve two-corpus coverage")
        overlap = scan_catalog_overlap(catalog, reader.open, backend="postgres")
        if overlap["searched_corpora"] != 2 or overlap["unavailable_corpora"] or not overlap["scanned_nodes"]:
            raise AssertionError("CLI overlap reader did not preserve coverage")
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

        with restricted(None) as conn, open_generation(conn, remote_item, remote_generation):
            kinds = dict(conn.execute(
                """SELECT c.relname,c.relkind FROM pg_class c
                   JOIN pg_namespace n ON n.oid=c.relnamespace
                   WHERE n.nspname=%s AND c.relname=ANY(%s)""",
                (schema, ["generation_receipt", "meta", "nodes", "sources", "postings", "lengths"]),
            ).fetchall())
            if kinds.get("generation_receipt") != "r" or any(
                kinds.get(name) != "f" for name in ("meta", "nodes", "sources", "postings", "lengths")
            ):
                raise AssertionError("gateway did not use local receipt plus foreign data tables")
            with closing(sqlite3.connect(":memory:")) as tokenizer:
                phrases = tokenize_phrases(tokenizer, ["readBytesLE"])
            plan = conn.execute(
                sql.SQL("EXPLAIN (VERBOSE,COSTS OFF) ") + sql.SQL(_ranked_statement()),
                (Jsonb(phrases), _runtime_terms(phrases), "OR", 10),
            ).fetchall()
        plan_text = "\n".join(str(row[0]) for row in plan)
        remote_sql = [
            line.split("Remote SQL:", 1)[1].strip()
            for line in plan_text.splitlines()
            if "Remote SQL:" in line
        ]
        postings_sql = [statement for statement in remote_sql if ".postings" in statement]
        # Actual foreign scan row counts/estimated widths, not billed bytes.
        with closing(sqlite3.connect(":memory:")) as tokenizer:
            phrases = tokenize_phrases(tokenizer, ["theorem"])
        params = (Jsonb(phrases), _runtime_terms(phrases), "OR", 10)
        statement = sql.SQL(_ranked_statement())
        with restricted(None) as gateway, open_generation(gateway, remote_item, remote_generation):
            plan_json = gateway.execute(sql.SQL("EXPLAIN (ANALYZE, VERBOSE, FORMAT JSON) ") + statement, params).fetchone()[0]
            gateway_rows = gateway.execute(statement, params).fetchall()
        with remote_connect() as direct, open_generation(direct, remote_item, remote_generation):
            direct_rows = direct.execute(statement, params).fetchall()
        import math
        if not direct_rows or len(direct_rows) != len(gateway_rows) or any(
            a[:-1] != b[:-1] or not math.isclose(a[-1], b[-1], abs_tol=1e-12, rel_tol=1e-12)
            for a,b in zip(direct_rows, gateway_rows, strict=True)
        ):
            raise AssertionError("direct ranking and FDW result differ")
        def scans(node):
            rows = []
            if node.get("Node Type") == "Foreign Scan":
                rows.append({"relation": node.get("Relation Name"), "rows": node["Actual Rows"],
                             "loops": node["Actual Loops"], "estimated_width": node["Plan Width"]})
            for child in node.get("Plans", []):
                rows.extend(scans(child))
            return rows
        traffic = {"query": "theorem", "returned_rows": len(direct_rows),
                   "foreign_scans": scans(plan_json[0]["Plan"]), "direct_parity": True}
        # Observe both paths on the same isolated service, no external traffic.
        traffic["interface_measurements"] = []
        for _ in range(3):
            with restricted(None) as gateway, open_generation(gateway, remote_item, remote_generation):
                g_rows, g_bytes = measure(lambda: gateway.execute(statement, params).fetchall())
            with remote_connect() as direct:
                direct.execute("SET ROLE repo_search_reader")
                with open_generation(direct, remote_item, remote_generation):
                    d_rows, d_bytes = measure(lambda: direct.execute(statement, params).fetchall())
            if len(g_rows) != len(d_rows) or any(a[:-1] != b[:-1] or not math.isclose(a[-1],b[-1],abs_tol=1e-12,rel_tol=1e-12) for a,b in zip(g_rows,d_rows,strict=True)):
                raise AssertionError("measured ranking parity mismatch")
            _, idle = measure(lambda: None)
            traffic["interface_measurements"].append({"fdw":g_bytes,"direct":d_bytes,"idle":idle})
        if not traffic["foreign_scans"]:
            raise AssertionError("foreign scans missing from actual plan")

        narrow_samples = []
        for _ in range(3):
            with restricted(None) as gateway, open_generation(gateway, remote_item, remote_generation):
                narrow_rows, narrow_net = measure(lambda: ranked_hydrated(gateway, phrases, "OR", 10))
            if len(narrow_rows) != len(direct_rows) or any(
                a[:-1] != b[:-1] or not math.isclose(a[-1], b[-1], abs_tol=1e-12, rel_tol=1e-12)
                for a,b in zip(narrow_rows,direct_rows,strict=True)
            ):
                raise AssertionError("narrow hydration parity differs")
            narrow_samples.append(narrow_net)
        checked = 0
        with (restricted(None) as gateway, open_generation(gateway, remote_item, remote_generation),
              closing(sqlite3.connect(":memory:")) as tokenizer):
            for terms in (["theorem"], ["theorem", "proof"], ["theorem", "theorem"],
                          ["readBytesLE"], ["zzzz_no_hit_461"], ["symmetric digamma"]):
                query_phrases = tokenize_phrases(tokenizer, terms)
                for operator in ("AND", "OR"):
                    for limit in (1, 10, 50):
                        want = gateway.execute(statement, (Jsonb(query_phrases), _runtime_terms(query_phrases), operator, limit)).fetchall()
                        got = ranked_hydrated(gateway, query_phrases, operator, limit)
                        if len(got) != len(want) or any(
                            a[:-1] != b[:-1] or not math.isclose(a[-1],b[-1],abs_tol=1e-12,rel_tol=1e-12)
                            for a,b in zip(got,want,strict=True)
                        ):
                            raise AssertionError("narrow ranking matrix differs")
                        checked += 1
        traffic["narrow_hydration"] = {"measurements": narrow_samples, "parity_cases":checked}

        with restricted(None) as gateway:
            remote_reader = verify_reader(gateway, remote_item, remote_generation,
                                          remote_split, remote_baseline)
        traffic["full_remote_reader"] = remote_reader

        traffic["pressure_admission"] = verify_pressure_admission(catalog, restricted, local_item, remote_item)

        # Induce a genuine failure exclusively in the disposable local fixture.
        # The gateway receipt remains intact: only the remote destination is absent.
        with connection() as conn:
            conn.execute("ALTER SERVER repo_search_shard_02 OPTIONS (SET dbname 'repo_search_ci_absent_fixture')")
        try:
            with capture_postgres() as observed:
                degraded = discovered_reader(catalog, restricted).search_catalog(
                    catalog, query="readBytesLE", mode="evidence", limit=5)
            attempts = observed.receipt()
            if (degraded.searched_corpora != 1
                    or [x.source_id for x in degraded.unavailable_corpora] != [remote_item.source_id]
                    or not degraded.hits or any(h.source_id != local_item.source_id for h in degraded.hits)
                    or not any(a["shard_id"] == "shard-02" and a["outcome"] == "ERROR"
                               for a in attempts["attempts"])):
                raise AssertionError("FDW unavailable-shard isolation or telemetry mismatch")
        finally:
            with connection() as conn:
                conn.execute("ALTER SERVER repo_search_shard_02 OPTIONS (SET dbname 'repo_search_ci_shard02')")

        # A real PostgreSQL statement timeout on the first read attempt, then
        # a new connection and the same exact accepted generation.
        first_timeout = True

        @contextmanager
        def transient(target):
            nonlocal first_timeout
            with restricted(target) as conn:
                if target == remote_item and first_timeout:
                    first_timeout = False
                    with conn.transaction():
                        conn.execute("SET LOCAL statement_timeout='5ms'")
                        conn.execute("SELECT pg_sleep(0.05)")
                    raise AssertionError("expected fixture statement timeout")
                yield conn

        with capture_postgres() as observed:
            recovered = discovered_reader(catalog, transient).search_catalog(
                catalog, query="lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero",
                source_id=remote_item.source_id, mode="evidence", limit=1)
        retry_receipt = observed.receipt()
        retry_rows = [a for a in retry_receipt["attempts"] if a["source_id"] == remote_item.source_id]
        if (recovered.searched_corpora != 1 or recovered.unavailable_corpora or not recovered.hits
                or retry_receipt["retry_count"] != 1
                or [a["outcome"] for a in retry_rows] != ["ERROR", "OK"]
                or retry_rows[0]["error_class"] != "TIMEOUT"
                or any(a["generation_id"] != remote_generation or a["shard_id"] != "shard-02"
                       for a in retry_rows)):
            raise AssertionError("PostgreSQL timeout recovery or exact pin mismatch")
        return {
            "failure_matrix": {"remote_unavailable": attempts, "timeout_recovered": retry_receipt,
                               "healthy_hits_preserved": True, "recovery_verified": True},
            "workbench_overlap": {"searched_corpora": overlap["searched_corpora"], "scanned_nodes": overlap["scanned_nodes"]},
            "single_gateway_dsn": True,
            "current_discovery": True,
            "searched_corpora": result.searched_corpora,
            "hits": len(result.hits),
            "remote_hits": len(remote_result.hits),
            "remote_sql_observed": bool(remote_sql),
            "postings_predicate_pushdown_observed": bool(postings_sql) and all(
                " WHERE " in statement.upper() for statement in postings_sql
            ),
            "plan_sha256": __import__("hashlib").sha256(plan_text.encode()).hexdigest(),
            "traffic_candidate": traffic,
        }
    finally:
        with connection() as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
            conn.execute(sql.SQL(
                "DROP USER MAPPING IF EXISTS FOR repo_search_reader SERVER repo_search_shard_02"
            ))
            conn.execute("DROP SERVER IF EXISTS repo_search_shard_02")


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
        conn.execute("CREATE ROLE repo_search_owner NOLOGIN")
        conn.execute("GRANT CREATE ON DATABASE repo_search_ci TO repo_search_owner")
        conn.execute("CREATE EXTENSION postgres_fdw")
        conn.execute("GRANT USAGE ON FOREIGN DATA WRAPPER postgres_fdw TO repo_search_owner")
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

    # Candidate only: compare exact ordered block hashes with the unchanged
    # CSV oracle on the same fixture, then prove a changed value is detected.
    from block_readback import verify_blocks
    from psycopg import sql

    with connection() as conn, conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        compact = verify_blocks(conn, stage, schema)
        if compact["rows"] != first["rows"] or _readback(conn, stage, schema) != compact["rows"]:
            raise AssertionError("block versus CSV row counts differ")
    with connection() as conn, conn.transaction(force_rollback=True):
        conn.execute(sql.SQL("UPDATE {} SET value=value||'fixture' WHERE key='artifact_identity'").format(sql.Identifier(schema,"meta")))
        try:
            verify_blocks(conn, stage, schema)
        except ValueError as exc:
            if str(exc) != "meta block digest mismatch":
                raise
        else:
            raise AssertionError("changed row passed compact verification")
    compact["mutation_rejected"] = True
    from egress_scale_canary import verify_scale

    with connection() as conn:
        scale = verify_scale(conn, work)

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
                             second_connection, second_work / "split/search.sqlite", second_baseline)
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
                      "rollback_verified": True, "replay_verified": True, "block_readback_candidate": compact, "egress_scale": scale,
                      "git_revision": os.environ["EXPECTED_SHA"]}, sort_keys=True))


def main() -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise RuntimeError("hosted Actions fixture service required")
    with tempfile.TemporaryDirectory(prefix="rs-generation-") as directory:
        verify_generation(Path(directory))


if __name__ == "__main__":
    main()
