"""Isolated verifier costs after independent split preflight."""
from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path
from statistics import median

from controls import get_root
from prepare_benchmark import MODES


def main():
    name = sys.argv[1]
    root = get_root(name)
    db = root / "graph.duckdb"
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    rng = random.Random(4253)
    sizes = {m: f(root, db, "duckdb") for m, f in MODES.items()}
    samples = []
    for _ in range(2):
        order = list(MODES)
        rng.shuffle(order)
        for seq in (order, order[::-1]):
            results = {}
            for mode in seq:
                t = time.perf_counter_ns()
                assert MODES[mode](root, db, "duckdb") == sizes[mode]
                results[mode] = (time.perf_counter_ns() - t) / 1e6
            samples.append({"order": seq, "wall_ms": results})
    out = {"source": name, "samples": samples, "output_bytes": sizes,
           "median_ms": {m: median(r["wall_ms"][m] for r in samples) for m in MODES}}
    Path(sys.argv[2]).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
