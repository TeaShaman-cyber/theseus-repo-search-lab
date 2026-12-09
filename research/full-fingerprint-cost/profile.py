"""Existing full projection: phase attribution and physical-byte check cost.
No modification of verification or accepted caches.
"""
from __future__ import annotations

import json
import os
import resource
import sqlite3
import sys
import time
from hashlib import file_digest
from pathlib import Path
from statistics import median
from unittest.mock import patch

from theseus_repo_search import projection
from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.split_projection import split_projection_sha256

PILOTS = ("bignum-memory", "fixing-the-fixpoint", "provenance-lean", "mathlib-foundations")


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read_only(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def locate(source):
    if source not in PILOTS:
        raise ValueError("not a selected accepted corpus")
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    item = next(i for i in catalog.corpora if i.source_id == source)
    cache = Path.home() / ".cache/theseus-repo-search"
    matches = []
    for p in (cache / "split-v1" / item.artifact_identity).glob("*/receipt.json"):
        receipt = json.loads(p.read_text())
        if split_projection_sha256(receipt) == item.split_projection_sha256:
            matches.append(receipt)
    paths = list(cache.glob(f"*/repo-search-sqlite-v1/{item.source_id}/{item.artifact_identity}/index.sqlite"))
    if len(matches) != 1 or len(paths) != 1:
        raise ValueError("expected one existing pinned full and split pair")
    return paths[0], matches[0], item


def measure(source):
    path, receipt, item = locate(source)
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    before = digest(path)
    phases = {}
    active = "context_and_open"
    start = mark = time.perf_counter_ns()
    cpu = time.process_time_ns()
    orig = projection._hash_json_member

    def member(d, key, *, first):
        nonlocal active, mark
        now = time.perf_counter_ns()
        phases[active] = (now - mark) / 1e6
        active, mark = key, now
        orig(d, key, first=first)

    with patch.object(projection, "_hash_json_member", member), read_only(path) as conn:
        actual = projection._fingerprint_rows(
            conn,
            conn.execute("SELECT source_id,target_id,relation,evidence_grade,producer FROM edges ORDER BY source_id,target_id,relation,producer"),
            conn.execute("SELECT key,value FROM meta ORDER BY key"),
        )
    end = time.perf_counter_ns()
    phases[active] = (end - mark) / 1e6
    elapsed = (end - start) / 1e6
    cpu_ms = (time.process_time_ns() - cpu) / 1e6
    assert actual == receipt["full_projection_fingerprint"]
    assert item.artifact_identity == receipt["artifact_identity"]
    physical = []
    quick = []
    for _ in range(3):
        t = time.perf_counter_ns()
        assert digest(path) == before
        physical.append((time.perf_counter_ns() - t) / 1e6)
        t = time.perf_counter_ns()
        with read_only(path) as conn:
            assert conn.execute("PRAGMA quick_check").fetchone() == ("ok",)
        quick.append((time.perf_counter_ns() - t) / 1e6)
    assert digest(path) == before
    return {"source": source, "artifact_identity": item.artifact_identity,
            "full_logical_fingerprint": actual, "split_pin": item.split_projection_sha256,
            "bytes": path.stat().st_size, "wall_ms": elapsed, "cpu_ms": cpu_ms,
            "phases_ms": phases, "physical_sha_samples_ms": physical, "quick_check_samples_ms": quick,
            "physical_sha_median_ms": median(physical), "quick_check_median_ms": median(quick),
            "process_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "logical_pin_equal": True, "source_file_unchanged": True}


if __name__ == "__main__":
    result = measure(sys.argv[1])
    print(json.dumps(result, indent=2, sort_keys=True))
