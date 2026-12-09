"""Hosted Actions only: accepted generation rollback, import and replay."""
import asyncio
import copy
import json
import os
import tempfile
from pathlib import Path

import psycopg
from delivery import apply_delivery, export_delivery, verify_delivery
from materialize import materialize, stage_manifest
from mcp_canary import verify_mcp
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
        try:
            materialize(conn, stage, item, bad)
        except ValueError as exc:
            if "search membership/order mismatch" not in str(exc):
                raise
        else:
            raise AssertionError("incorrect search oracle accepted")
        if conn.execute("SELECT oid FROM pg_namespace WHERE nspname=%s", (schema,)).fetchone() is not None:
            raise AssertionError("failed generation was not rolled back")
        first = materialize(conn, stage, item, baseline)
        before = conn.execute("SELECT oid FROM pg_namespace WHERE nspname=%s", (schema,)).fetchone()
    with connection() as conn:
        replay = materialize(conn, stage, item, baseline)
        after = conn.execute("SELECT oid FROM pg_namespace WHERE nspname=%s", (schema,)).fetchone()
    if not first["created"] or replay["created"] or before is None or before != after:
        raise AssertionError("generation replay not idempotent")
    if {**first, "created": False} != replay:
        raise AssertionError("generation readback differs after restart")
    with connection() as conn:
        reader = verify_reader(conn, item, str(first["generation_id"]), work / "split/search.sqlite", baseline)
    mcp = asyncio.run(verify_mcp(root, work, item, str(first["generation_id"]), connection))
    receipt = {**first, "reader": reader, "mcp": mcp, "rollback_verified": True,
               "replay_verified": True, "git_revision": os.environ["EXPECTED_SHA"]}
    delivery = work / "delivery"
    export_delivery(work, receipt, delivery)
    identity = str(first["generation_id"])
    with connection() as conn:
        delivered = apply_delivery(conn, delivery, item, os.environ["EXPECTED_SHA"], identity)
    if delivered != replay:
        raise AssertionError("delivery replay differs")
    baseline_file = delivery / "baseline.json"
    original = baseline_file.read_bytes()
    baseline_file.write_bytes(original + b" ")
    try:
        verify_delivery(delivery, item, os.environ["EXPECTED_SHA"], identity)
    except ValueError:
        pass
    else:
        raise AssertionError("altered delivery baseline accepted")
    baseline_file.write_bytes(original)
    if os.environ.get("RS_EXPORT_PUBLIC_BIGNUM_STAGE") == "1":
        import shutil

        shutil.copytree(delivery, Path(os.environ["RUNNER_TEMP"]) / "pg-bignum-delivery")
    print(json.dumps({**receipt, "delivery_verified": True}, sort_keys=True))



def main() -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise RuntimeError("hosted Actions fixture service required")
    with tempfile.TemporaryDirectory(prefix="rs-generation-") as directory:
        verify_generation(Path(directory))


if __name__ == "__main__":
    main()
