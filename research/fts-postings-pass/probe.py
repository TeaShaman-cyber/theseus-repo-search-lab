"""Compare two posting passes against one, without changing accepted files."""
from __future__ import annotations

import json
import os
import random
import sys
import time
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from statistics import median

from theseus_repo_search import projection

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "full-fingerprint-cost"))
from profile import digest, locate, read_only

VOCAB = ("CREATE VIRTUAL TABLE IF NOT EXISTS temp.sources_fts_vocab "
         "USING fts5vocab(main, sources_fts, 'instance')")
ORPHANS = """
SELECT DISTINCT v.doc FROM temp.sources_fts_vocab v
LEFT JOIN sources s ON s.rowid=v.doc WHERE s.rowid IS NULL
ORDER BY v.doc LIMIT 1
"""
BASE = """
SELECT s.id,v.term,v.col,v.offset FROM temp.sources_fts_vocab v
JOIN sources s ON s.rowid=v.doc ORDER BY s.id,v.term,v.col,v.offset
"""
FUSED = """
SELECT s.id,v.term,v.col,v.offset,CASE WHEN s.rowid IS NULL THEN v.doc END
FROM temp.sources_fts_vocab v LEFT JOIN sources s ON s.rowid=v.doc
ORDER BY s.id,v.term,v.col,v.offset
"""


def reject(doc):
    raise ValueError(f"orphan FTS document without source row: {doc}")


def checked_rows(rows):
    orphan = None
    for row in rows:
        if row[4] is None:
            yield row[:4]
        else:
            orphan = row[4] if orphan is None else min(orphan, row[4])
    if orphan is not None:
        reject(orphan)


def fingerprint(conn, fused):
    conn.execute(VOCAB)
    h = sha256()
    if fused:
        rows = checked_rows(conn.execute(FUSED))
    else:
        orphan = conn.execute(ORPHANS).fetchone()
        if orphan is not None:
            reject(orphan[0])
        rows = conn.execute(BASE)
    projection._hash_json_rows(h, rows, batch_size=256)
    return h.hexdigest()


def measure(source, blocks):
    path, receipt, item = locate(source)
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    before = digest(path)
    with closing(read_only(path)) as conn:
        actual = projection._fingerprint_rows(
            conn,
            conn.execute("SELECT source_id,target_id,relation,evidence_grade,producer FROM edges ORDER BY source_id,target_id,relation,producer"),
            conn.execute("SELECT key,value FROM meta ORDER BY key"))
        assert actual == receipt["full_projection_fingerprint"]
        expected = fingerprint(conn, False)
        assert fingerprint(conn, True) == expected
        plans = {k: conn.execute("EXPLAIN QUERY PLAN " + sql).fetchall()
                 for k, sql in (("orphan", ORPHANS), ("base", BASE), ("fused", FUSED))}
        rng = random.Random(4256)
        samples = []
        for _ in range(blocks):
            order = [False, True]
            rng.shuffle(order)
            for seq in (order, order[::-1]):
                results = {}
                for mode in seq:
                    t = time.perf_counter_ns()
                    c = time.process_time_ns()
                    assert fingerprint(conn, mode) == expected
                    results["fused" if mode else "separate"] = {
                        "wall_ms": (time.perf_counter_ns()-t)/1e6,
                        "cpu_ms": (time.process_time_ns()-c)/1e6}
                samples.append({"order": seq, "results": results})
    assert digest(path) == before
    return {"source": source, "artifact_identity": item.artifact_identity,
            "full_pin": actual, "postings_sha256": expected,
            "source_unchanged": True, "plans": plans, "samples": samples,
            "median": {m: {k: median(s["results"][m][k] for s in samples)
                            for k in ("wall_ms","cpu_ms")}
                       for m in ("separate","fused")}}


if __name__ == "__main__":
    result = measure(sys.argv[1], int(sys.argv[2]))
    Path(sys.argv[3]).write_text(json.dumps(result, indent=2, sort_keys=True)+"\n")
    print(json.dumps({"source": result["source"], "median": result["median"],
                      "plans": result["plans"]}), flush=True)
