"""One-off capacity experiment against the disposable hosted PostgreSQL fixture."""
import json
import os
from pathlib import Path

from generation_canary import connection
from hosted_materialize import verify_existing
from materialize import materialize
from prepare_accepted import prepare_accepted
from reader_canary import verify_reader

from theseus_repo_search.pg_generation import generation_schema


def main():
    root = Path(__file__).resolve().parents[2]
    work = Path.cwd()
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("hosted disposable fixture required")
    item = prepare_accepted(root, work, "poincare-proof-endpoints")
    baseline = json.loads((work / "baseline.json").read_text())
    stage = work / "stage"
    with connection() as conn:
        assert conn.execute("SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'rs_pg_%'").fetchone() == (0,)
        before = conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]
        result = materialize(conn, stage, item, baseline)
    with connection() as conn:
        observed = verify_existing(conn, stage, item, baseline)
        assert observed == {**result, "created": False}
        after = conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]
        relations = conn.execute(
            "SELECT c.relname, pg_total_relation_size(c.oid) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relkind='r' "
            "ORDER BY c.relname",
            (generation_schema(result["generation_id"]),),
        ).fetchall()
        version = conn.execute("SHOW server_version").fetchone()[0]
        reader = verify_reader(conn, item, result["generation_id"], work / "split/search.sqlite", baseline)

    print(json.dumps({
        "status": "VERIFIED", "source_id": item.source_id,
        "git_revision": os.environ["EXPECTED_SHA"], "generation_id": result["generation_id"],
        "artifact_identity": item.artifact_identity, "split_pin": item.split_projection_sha256,
        "postgres_version": version, "sqlite_bytes": (work / "split/search.sqlite").stat().st_size,
        "database_bytes_before": before, "database_bytes_after": after,
        "relation_bytes": dict(relations), "rows": result["rows"], "search": result["search"],
        "independent_readback": True, "reader": reader,
        "under_900_mib": after < 900 * 1024**2,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
