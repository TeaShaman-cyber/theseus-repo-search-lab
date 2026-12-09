"""Measure actual graph preparation from independently pinned split inputs."""
from __future__ import annotations

import json
import os
import random
import shutil
import sys
import tempfile
import time
from functools import partial
from pathlib import Path
from statistics import median
from unittest.mock import patch

from controls import get_root
from strict_transport import verify_strict

from theseus_repo_search import local_graph_cache as graph
from theseus_repo_search.split_turso import split_projection_sha256

MODES = {"baseline": graph._verify_graph,
         "strict_view": partial(verify_strict, full=False),
         "strict_full": verify_strict}


def run(root, receipt, mode):
    with tempfile.TemporaryDirectory(prefix="rs425-prepare-") as td:
        staged = Path(td) / "split"
        staged.mkdir()
        for name in ("nodes.csv", "edges.csv", "search.sqlite", "receipt.json"):
            shutil.copyfile(root / name, staged / name)
        measured = []
        output_bytes = []
        verifier = MODES[mode]

        def timed(*args):
            t = time.perf_counter_ns()
            size = verifier(*args)
            measured.append((time.perf_counter_ns() - t) / 1e6)
            output_bytes.append(size)

        with patch.object(graph, "_verify_graph", timed):
            t = time.perf_counter_ns()
            cold = graph.prepare_local_graph(Path("unused"), staged, receipt["full_projection_fingerprint"])
            cold_ms = (time.perf_counter_ns() - t) / 1e6
            assert cold["graph_status"] == "CREATED"
            assert cold["split"] == receipt
            t = time.perf_counter_ns()
            warm = graph.prepare_local_graph(Path("unused"), staged, receipt["full_projection_fingerprint"])
            warm_ms = (time.perf_counter_ns() - t) / 1e6
            assert warm["graph_status"] == "REUSED"
            assert warm["split"] == receipt
        # Independently check the newly built result by both original and strict full verifier.
        graph._verify_graph(staged, staged / "graph.duckdb", "duckdb")
        verify_strict(staged, staged / "graph.duckdb", "duckdb", full=True)
        assert not list(staged.glob(".graph-*"))
        return {"cold_ms": cold_ms, "warm_ms": warm_ms,
                "cold_verify_ms": measured[0], "warm_verify_ms": measured[1],
                "output_bytes": output_bytes[0], "graph_bytes": cold["graph_bytes"]}


def full_rebuild(source, root, receipt):
    cache = Path.home() / ".cache/theseus-repo-search"
    identity = receipt["artifact_identity"]
    candidates = list(cache.glob(f"*/repo-search-sqlite-v1/{source}/{identity}/index.sqlite"))
    if len(candidates) != 1:
        return {"status": "UNAVAILABLE_LOCAL_FULL", "count": len(candidates)}
    full = candidates[0]
    with tempfile.TemporaryDirectory(prefix="rs425-full-") as td:
        dest = Path(td) / "new-split"
        with patch.object(graph, "_verify_graph", verify_strict):
            t = time.perf_counter_ns()
            first = graph.prepare_local_graph(full, dest, receipt["full_projection_fingerprint"])
            elapsed = (time.perf_counter_ns() - t) / 1e6
        graph._verify_graph(dest, dest / "graph.duckdb", "duckdb")
        # New physical split may differ; compare full logical hash and report pin parity.
        assert first["split"]["full_projection_fingerprint"] == receipt["full_projection_fingerprint"]
        assert first["split"]["artifact_identity"] == identity
        return {"status": first["graph_status"], "wall_ms": elapsed,
                "full_logical_match": True, "split_receipt_equal": first["split"] == receipt,
                "split_pin_equal": split_projection_sha256(first["split"]) == split_projection_sha256(receipt)}


def main():
    name = sys.argv[1]
    root = get_root(name)
    receipt = json.loads((root / "receipt.json").read_text())
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    rng = random.Random(4252)
    for mode in MODES:
        run(root, receipt, mode)
    samples = []
    for _ in range(2):
        order = list(MODES)
        rng.shuffle(order)
        for seq in (order, order[::-1]):
            results = {m: run(root, receipt, m) for m in seq}
            samples.append({"order": seq, "results": results})
    med = {m: {k: median(s["results"][m][k] for s in samples)
               for k in ("cold_ms", "warm_ms", "cold_verify_ms", "warm_verify_ms")}
           for m in MODES}
    out = {"source": name, "artifact_identity": receipt["artifact_identity"],
           "split_pin": split_projection_sha256(receipt), "nodes": receipt["nodes"], "edges": receipt["edges"],
           "samples": samples, "median": med, "full_rebuild": full_rebuild(name, root, receipt)}
    Path(sys.argv[2]).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"source": name, "medians": med, "full_rebuild": out["full_rebuild"]}), flush=True)


if __name__ == "__main__":
    main()
