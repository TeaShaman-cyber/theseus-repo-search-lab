"""Research-only exact graph verification transport comparison (#425)."""
from __future__ import annotations

import csv
import json
import os
import random
import sys
import tempfile
import time
from functools import partial
from pathlib import Path
from statistics import median

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.local_graph_cache import _native, _verify_graph
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256

NODES = "SELECT node_key,id FROM nodes ORDER BY node_key;"
EXPANDED = ("SELECT source_id,target_id,relation,evidence_grade,producer FROM edges "
            "ORDER BY source_id,target_id,relation,producer;")
COMPACT = ("SELECT a.node_key,b.node_key,e.relation,e.evidence_grade,e.producer "
           "FROM edges e LEFT JOIN nodes a ON a.id=e.source_id "
           "LEFT JOIN nodes b ON b.id=e.target_id "
           "ORDER BY a.node_key,b.node_key,e.relation,e.producer;")
NAMES = ("bignum-memory", "fixing-the-fixpoint", "provenance-lean")


def verify_combined(root, db, compact=False):
    """Single native process, same ordered node and actual serving-view rows."""
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8", newline="") as result:
        _native("duckdb", db, NODES + (COMPACT if compact else EXPANDED),
                read_only=True, output=result)
        nbytes = os.fstat(result.fileno()).st_size
        result.seek(0)
        actual = csv.reader(result)
        ids = {}
        with (root / "nodes.csv").open(encoding="utf-8", newline="") as f:
            rows = csv.reader(f)
            next(rows)
            for expected in rows:
                if next(actual, None) != expected:
                    raise ValueError("native graph node dictionary differs from verified split")
                ids[expected[0]] = expected[1]
        with (root / "edges.csv").open(encoding="utf-8", newline="") as f:
            rows = csv.reader(f)
            next(rows)
            for (s, t, r, g, p), found in zip(rows, actual, strict=True):
                expected = [s, t, r, g, p] if compact else [ids[s], ids[t], r, g, p]
                if expected != found:
                    raise ValueError("native graph edges differ from verified split")
        return nbytes


def baseline_bytes(db):
    size = 0
    for sql in (NODES, EXPANDED):
        with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as f:
            _native("duckdb", db, sql, read_only=True, output=f)
            size += os.fstat(f.fileno()).st_size
    return size


def main():
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    cache = Path.home() / ".cache/theseus-repo-search"
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    rng = random.Random(4251)
    results = []
    for name in NAMES:
        item = next(i for i in catalog.corpora if i.source_id == name)
        matches = []
        for p in (cache / "split-v1" / item.artifact_identity).glob("*/receipt.json"):
            receipt = json.loads(p.read_text())
            if split_projection_sha256(receipt) == item.split_projection_sha256:
                matches.append((p.parent, receipt))
        assert len(matches) == 1
        root, expected = matches[0]
        receipt = verify_split_projection(root, expected["full_projection_fingerprint"])
        assert receipt == expected
        assert split_projection_sha256(receipt) == item.split_projection_sha256
        db = root / "graph.duckdb"
        assert db.is_file()
        modes = {"baseline": partial(_verify_graph, root, db, "duckdb"),
                 "combined": partial(verify_combined, root, db),
                 "compact": partial(verify_combined, root, db, True)}
        sizes = {"baseline": baseline_bytes(db)}
        for mode, fn in modes.items():
            n = fn()
            if n is not None:
                sizes[mode] = n
        samples = []
        for _ in range(2):
            order = list(modes)
            rng.shuffle(order)
            for seq in (order, order[::-1]):
                row = {}
                for mode in seq:
                    t = time.perf_counter_ns()
                    modes[mode]()
                    row[mode] = (time.perf_counter_ns() - t) / 1e6
                samples.append({"order": seq, "wall_ms": row})
        out = {"source": name, "artifact": item.artifact_identity, "pin": item.split_projection_sha256,
               "nodes": receipt["nodes"], "edges": receipt["edges"], "output_bytes": sizes,
               "median_ms": {m: median(s["wall_ms"][m] for s in samples) for m in modes},
               "samples": samples}
        results.append(out)
        print(json.dumps(out), flush=True)
    Path(sys.argv[1]).write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
