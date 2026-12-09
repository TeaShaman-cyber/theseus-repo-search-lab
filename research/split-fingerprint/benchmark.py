"""One independently pinned split; paired full verification measurements."""
from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path
from statistics import median

from pair import verify_pair

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.split_projection import _file_receipts, verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256


def main():
    name, output, rounds = sys.argv[1:]
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    item = next(i for i in catalog.corpora if i.source_id == name)
    cache = Path.home() / ".cache/theseus-repo-search"
    matches = []
    for path in (cache / "split-v1" / item.artifact_identity).glob("*/receipt.json"):
        expected = json.loads(path.read_text())
        if split_projection_sha256(expected) == item.split_projection_sha256:
            matches.append((path.parent, expected))
    assert len(matches) == 1
    root, receipt = matches[0]
    before = _file_receipts(root)
    fp = receipt["full_projection_fingerprint"]
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    modes = {"separate": verify_split_projection, "paired": verify_pair}
    for fn in modes.values():
        assert fn(root, fp) == receipt
    rng = random.Random(4254)
    samples = []
    for _ in range(int(rounds)):
        order = list(modes)
        rng.shuffle(order)
        for seq in (order, order[::-1]):
            results = {}
            for mode in seq:
                t = time.perf_counter_ns()
                c = time.process_time_ns()
                r = modes[mode](root, fp)
                cpu = time.process_time_ns() - c
                wall = time.perf_counter_ns() - t
                assert r == receipt
                assert split_projection_sha256(r) == item.split_projection_sha256
                results[mode] = {"wall_ms": wall/1e6, "cpu_ms": cpu/1e6}
            samples.append({"order": seq, "results": results})
    assert before == _file_receipts(root)
    result = {"source": name, "artifact_identity": item.artifact_identity,
              "split_pin": item.split_projection_sha256, "nodes": receipt["nodes"],
              "edges": receipt["edges"], "sources": receipt["sources"],
              "samples": samples,
              "median": {m: {k: median(s["results"][m][k] for s in samples)
                              for k in ("wall_ms", "cpu_ms")} for m in modes},
              "exact_receipts": 2 + len(samples)*2,
              "source_files_unchanged": True}
    Path(output).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
