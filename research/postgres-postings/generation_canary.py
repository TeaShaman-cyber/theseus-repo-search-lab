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
from packed_trial import verify_packed_trial
from prepare_accepted import prepare_accepted
from reader_canary import verify_reader

from theseus_repo_search.pg_generation import generation_id, generation_schema


def connection():
    return psycopg.connect(host="127.0.0.1", hostaddr="127.0.0.1", port=os.environ["PGPORT"],
                           dbname="repo_search_ci", user="postgres",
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
    trials = {}
    with connection() as conn:
        trials[item.source_id] = verify_packed_trial(conn, schema, work)

    def publish_second(expected):
        second_work = work / "second"
        second_work.mkdir()
        selected = prepare_accepted(root, second_work, expected.source_id)
        if selected != expected:
            raise AssertionError("second catalog entry differs")
        second_baseline = json.loads((second_work / "baseline.json").read_text())
        with connection() as conn:
            result = materialize(conn, second_work / "stage", selected, second_baseline, grant_reader=True)
        if not result["created"] or result["status"] != "VERIFIED":
            raise AssertionError("second generation was not published")
        with connection() as conn:
            trials[selected.source_id] = verify_packed_trial(conn, str(result["schema"]), second_work)

    transition = asyncio.run(verify_data_transition(root, item, connection, publish_second))
    print(json.dumps({**first, "reader": reader, "mcp": mcp, "transition": transition,
                      "packed_trials": trials, "rollback_verified": True, "replay_verified": True,
                      "git_revision": os.environ["EXPECTED_SHA"]}, sort_keys=True))


def main() -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise RuntimeError("hosted Actions fixture service required")
    with tempfile.TemporaryDirectory(prefix="rs-generation-") as directory:
        verify_generation(Path(directory))


if __name__ == "__main__":
    main()
