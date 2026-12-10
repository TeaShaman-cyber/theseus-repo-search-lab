"""Hosted Actions only: accepted generation rollback, import and replay."""
import asyncio
import copy
import json
import os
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
    transition = asyncio.run(verify_data_transition(
        root, item, connection, lambda expected: publish(expected, connection)))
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
    multi_reader = discovered_shard_reader(catalog, (restricted(connection), restricted(second_connection)))
    # Digamma is now genuinely present on both fixture databases.
    result = multi_reader.search_catalog(catalog, query="readBytesLE", mode="evidence", limit=5)
    if (result.searched_corpora != 1 or len(result.unavailable_corpora) != 1
            or result.unavailable_corpora[0].source_id != selected.source_id
            or result.unavailable_corpora[0].code != "BLOCKED_PROJECTION_INTEGRITY"):
        raise AssertionError("cross-shard duplicate was not explicitly denied")
    multi["duplicate_denied"] = True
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
