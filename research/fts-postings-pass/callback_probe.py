"""Research alternative: record orphan rowids only on the invalid SQL branch."""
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

from probe import VOCAB, digest, fingerprint, locate, projection, read_only, reject

SQL = """
SELECT CASE WHEN s.rowid IS NULL THEN rs425_record_orphan(v.doc) ELSE s.id END,
       v.term,v.col,v.offset
FROM temp.sources_fts_vocab v LEFT JOIN sources s ON s.rowid=v.doc
ORDER BY s.id,v.term,v.col,v.offset
"""


def callback_fingerprint(conn):
    conn.execute(VOCAB)
    orphan = None

    def record(doc):
        nonlocal orphan
        orphan = doc if orphan is None else min(orphan, doc)

    conn.create_function("rs425_record_orphan", 1, record)
    try:
        h = sha256()
        projection._hash_json_rows(h, conn.execute(SQL), batch_size=256)
        if orphan is not None:
            reject(orphan)
        return h.hexdigest()
    finally:
        conn.create_function("rs425_record_orphan", 1, None)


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
        modes = {"separate": lambda: fingerprint(conn, False),
                 "fused": lambda: fingerprint(conn, True),
                 "callback": lambda: callback_fingerprint(conn)}
        expected = modes["separate"]()
        assert all(fn() == expected for fn in modes.values())
        rng = random.Random(4257)
        samples = []
        for _ in range(blocks):
            order = list(modes)
            rng.shuffle(order)
            for seq in (order, order[::-1]):
                results = {}
                for mode in seq:
                    t = time.perf_counter_ns()
                    c = time.process_time_ns()
                    assert modes[mode]() == expected
                    results[mode] = {"wall_ms": (time.perf_counter_ns()-t)/1e6,
                                     "cpu_ms": (time.process_time_ns()-c)/1e6}
                samples.append({"order": seq, "results": results})
        plan = conn.execute("EXPLAIN QUERY PLAN " + SQL.replace("rs425_record_orphan(v.doc)", "NULL")).fetchall()
    assert digest(path) == before
    return {"source": source, "artifact_identity": item.artifact_identity,
            "full_pin": actual, "postings_sha256": expected,
            "source_unchanged": True, "plan_without_callback": plan, "samples": samples,
            "median": {m: {k: median(s["results"][m][k] for s in samples)
                            for k in ("wall_ms","cpu_ms")}
                       for m in modes}}


if __name__ == "__main__":
    result = measure(sys.argv[1], int(sys.argv[2]))
    Path(sys.argv[3]).write_text(json.dumps(result, indent=2, sort_keys=True)+"\n")
    print(json.dumps({"source": result["source"], "median": result["median"]}), flush=True)
