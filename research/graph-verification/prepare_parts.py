"""Equivalent bounded runner for a corpus whose full benchmark exceeds one call."""
from __future__ import annotations

import json
import os
import random
import sys
from pathlib import Path
from statistics import median

from controls import get_root
from prepare_benchmark import MODES, full_rebuild, run

from theseus_repo_search.split_turso import split_projection_sha256


def main():
    name, phase, directory = sys.argv[1:]
    out = Path(directory)
    out.mkdir(exist_ok=True)
    root = get_root(name)
    receipt = json.loads((root / "receipt.json").read_text())
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    rng = random.Random(4252)
    orders = []
    for _ in range(2):
        order = list(MODES)
        rng.shuffle(order)
        orders.extend((order, order[::-1]))
    if phase == "warmup":
        result = {m: run(root, receipt, m) for m in MODES}
    elif phase == "rebuild":
        result = full_rebuild(name, root, receipt)
    elif phase == "combine":
        samples = [json.loads((out / f"{i}.json").read_text()) for i in range(4)]
        med = {m: {k: median(s["results"][m][k] for s in samples)
                   for k in ("cold_ms", "warm_ms", "cold_verify_ms", "warm_verify_ms")}
               for m in MODES}
        result = {"source": name, "artifact_identity": receipt["artifact_identity"],
                  "split_pin": split_projection_sha256(receipt), "nodes": receipt["nodes"],
                  "edges": receipt["edges"], "samples": samples, "median": med,
                  "full_rebuild": json.loads((out / "rebuild.json").read_text())}
    else:
        order = orders[int(phase)]
        result = {"order": order, "results": {m: run(root, receipt, m) for m in order}}
    (out / (phase + ".json")).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
