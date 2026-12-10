"""Bounded canonical postings serialization comparison; stable local read-only inputs."""
from __future__ import annotations

import json
import os
import random
import sys
import time
from contextlib import closing
from hashlib import sha256
from itertools import islice
from pathlib import Path
from statistics import median

from theseus_repo_search import projection

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "full-fingerprint-cost"))
from profile import digest, locate, read_only

VOCAB = ("CREATE VIRTUAL TABLE IF NOT EXISTS temp.sources_fts_vocab "
         "USING fts5vocab(main, sources_fts, 'instance')")
ORDERED = """
SELECT s.id,v.term,v.col,v.offset FROM temp.sources_fts_vocab v
JOIN sources s ON s.rowid=v.doc ORDER BY s.id,v.term,v.col,v.offset
"""
NATIVE = """
SELECT json_array(s.id,v.term,v.col,v.offset) FROM temp.sources_fts_vocab v
JOIN sources s ON s.rowid=v.doc ORDER BY s.id,v.term,v.col,v.offset
"""


def native_hash(rows):
    h = sha256(b"[")
    for i, batch in enumerate(iter(lambda: list(islice(rows, 256)), [])):
        if i:
            h.update(b",")
        h.update(",".join(row[0] for row in batch).encode("utf-8"))
    h.update(b"]")
    return h.hexdigest()


def posting_hash(conn, mode):
    if mode == "native":
        return native_hash(conn.execute(NATIVE))
    h = sha256()
    projection._hash_json_rows(h, conn.execute(ORDERED), batch_size=int(mode))
    return h.hexdigest()


def drain(conn, ordered):
    sql = ORDERED if ordered else ORDERED.split("ORDER BY")[0]
    return sum(1 for _ in conn.execute(sql))


def measure(source, blocks):
    path, receipt, item = locate(source)
    before = digest(path)
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    with closing(read_only(path)) as conn:
        actual = projection._fingerprint_rows(
            conn,
            conn.execute("SELECT source_id,target_id,relation,evidence_grade,producer FROM edges ORDER BY source_id,target_id,relation,producer"),
            conn.execute("SELECT key,value FROM meta ORDER BY key"))
        assert actual == receipt["full_projection_fingerprint"]
        conn.execute(VOCAB)
        expected = posting_hash(conn, "256")
        count = drain(conn, True)
        assert count == drain(conn, False)
        modes = ("256", "1024", "4096", "native", "ordered_drain", "unordered_drain")

        def run(mode):
            if mode.endswith("_drain"):
                assert drain(conn, mode == "ordered_drain") == count
            else:
                assert posting_hash(conn, mode) == expected

        for mode in modes:
            run(mode)
        rng = random.Random(4258)
        samples = []
        for _ in range(blocks):
            order = list(modes)
            rng.shuffle(order)
            for seq in (order, order[::-1]):
                results = {}
                for mode in seq:
                    t = time.perf_counter_ns()
                    c = time.process_time_ns()
                    run(mode)
                    results[mode] = {"wall_ms": (time.perf_counter_ns()-t)/1e6,
                                     "cpu_ms": (time.process_time_ns()-c)/1e6}
                samples.append({"order": seq, "results": results})
    assert digest(path) == before
    return {"source": source, "artifact_identity": item.artifact_identity,
            "full_pin": actual, "postings_sha256": expected, "rows": count,
            "source_unchanged": True, "sqlite_version": sqlite3_version(),
            "samples": samples,
            "median": {m: {k: median(s["results"][m][k] for s in samples)
                            for k in ("wall_ms","cpu_ms")}
                       for m in modes}}


def sqlite3_version():
    import sqlite3
    return sqlite3.sqlite_version


if __name__ == "__main__":
    result = measure(sys.argv[1], int(sys.argv[2]))
    Path(sys.argv[3]).write_text(json.dumps(result, indent=2, sort_keys=True)+"\n")
    print(json.dumps({k:result[k] for k in ("source","rows","median")}), flush=True)
