"""One accepted generation per local operator invocation; no remote DB credentials."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

import psycopg
from materialize import materialize, stage_manifest

from theseus_repo_search.accepted_catalog import (
    AcceptedCatalog,
    AcceptedCorpus,
    accepted_catalog_sha256,
    load_accepted_catalog,
)
from theseus_repo_search.intake_candidate import load_intake_candidate
from theseus_repo_search.json_contract import strict_json_loads
from theseus_repo_search.pg_generation import generation_id

DATABASE_LIMIT = 16 * 1024**3
DISK_HEADROOM = 8 * 1024**3
LOAD_LOCK = 0x525350474C4F4144


def validate_stage(catalog: AcceptedCatalog, item: AcceptedCorpus, stage: Path,
                   baseline: dict[str, Any], receipt: dict[str, Any], revision: str) -> str:
    manifest = stage_manifest(stage, item)
    identity = generation_id(manifest)
    controls = baseline.get("controls")
    if (re.fullmatch(r"[a-f0-9]{40}", revision) is None or item not in catalog.corpora
            or receipt.get("revision") != revision
            or receipt.get("catalog_sha256") != accepted_catalog_sha256(catalog)
            or receipt.get("release_tag") != item.release_tag
            or receipt.get("manifest") != manifest or receipt.get("generation_id") != identity
            or not isinstance(controls, list) or not controls
            or type(receipt.get("controls")) is not int or receipt["controls"] != len(controls)):
        raise ValueError("reserve stage receipt differs from accepted inputs")
    return identity


def check_disk(data: Path, manifest: dict[str, Any]) -> None:
    sizes = [entry["bytes"] for entry in manifest["files"].values()]
    if any(type(size) is not int or size < 0 for size in sizes):
        raise ValueError("invalid stage size")
    # Conservative admission estimate, not a proof of peak WAL/temp usage.
    if shutil.disk_usage(data).free < DISK_HEADROOM + 4 * sum(sizes):
        raise ValueError("insufficient reserve disk headroom")


def select_load_catalog(root: Path, source_id: str, *, candidate: bool = False) -> tuple[AcceptedCatalog, AcceptedCorpus]:
    if candidate:
        pending = load_intake_candidate(root, source_id)
        if pending.shard_id != "01":
            raise ValueError("GCE candidate requires explicit local placement 01")
        return pending.catalog, pending.item
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    return catalog, next(x for x in catalog.corpora if x.source_id == source_id)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("source_id")
    parser.add_argument("prepare_revision")
    parser.add_argument("--candidate", action="store_true", help="load reviewed inactive generation only")
    args = parser.parse_args()
    if any(key.startswith("PG") for key in os.environ):
        raise ValueError("ambient PostgreSQL configuration is not allowed")
    root = Path(__file__).resolve().parents[2]
    catalog, item = select_load_catalog(root, args.source_id, candidate=args.candidate)
    stage = args.work / "stage"
    baseline = strict_json_loads((args.work / "baseline.json").read_text())
    receipt = strict_json_loads((args.work / "receipt.json").read_text())
    if not isinstance(baseline, dict) or not isinstance(receipt, dict):
        raise TypeError("invalid reserve stage documents")
    identity = validate_stage(catalog, item, stage, baseline, receipt, args.prepare_revision)
    start = time.monotonic()
    with psycopg.connect(host="/var/run/postgresql", port=5432, user="postgres",
                         dbname="repo_search", autocommit=True, connect_timeout=5) as conn:
        target = conn.execute("SELECT current_user,current_database(),inet_server_addr() IS NULL").fetchone()
        if target != ("postgres", "repo_search", True):
            raise ValueError("unexpected local loader connection")
        lock = conn.execute("SELECT pg_try_advisory_lock(%s)", (LOAD_LOCK,)).fetchone()
        if lock != (True,):
            raise ValueError("another reserve load is active")
        row = conn.execute("SHOW data_directory").fetchone()
        if row is None:
            raise ValueError("local data directory unavailable")
        data = Path(row[0])
        check_disk(data, receipt["manifest"])
        before = conn.execute("SELECT pg_database_size(current_database())").fetchone()
        if before is None or not 0 <= before[0] <= DATABASE_LIMIT:
            raise ValueError("shared database exceeds budget")
        conn.execute("SET ROLE repo_search_owner")
        result = materialize(conn, stage, item, baseline, grant_reader=True,
                             shared_database_limit=DATABASE_LIMIT, local_copy=True)
        if result["generation_id"] != identity:
            raise ValueError("unexpected generation returned")
        after = conn.execute("SELECT pg_database_size(current_database())").fetchone()
        free = shutil.disk_usage(data).free
        print(json.dumps({**result, "source_id": item.source_id, "prepare_revision": args.prepare_revision,
                          "catalog_sha256": accepted_catalog_sha256(catalog),
                          "candidate": args.candidate,
                          "database_bytes_before": before[0], "database_bytes_after": after[0] if after else None,
                          "disk_free_bytes": free, "disk_headroom_ok": free >= DISK_HEADROOM,
                          "elapsed_s": round(time.monotonic()-start, 3)}, sort_keys=True))


if __name__ == "__main__":
    main()
