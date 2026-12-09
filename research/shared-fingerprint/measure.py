"""Fresh process resource and exact receipt comparison against a pinned checkout."""
from __future__ import annotations

import json
import os
import random
import resource
import subprocess
import sys
import time
from pathlib import Path
from statistics import median

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.split_projection import (
    _file_receipts,
    split_projection_sha256,
    verify_split_projection,
)


def locate(source):
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    item = next((i for i in catalog.corpora if i.source_id == source), None)
    if item is None or item.split_projection_sha256 is None:
        raise ValueError("not an accepted corpus with a split pin")
    cache = (Path.home() / ".cache/theseus-repo-search/split-v1").resolve()
    matches = []
    for p in (cache / item.artifact_identity).glob("*/receipt.json"):
        root = p.parent.resolve()
        if not root.is_relative_to(cache) or p.resolve() != root / "receipt.json":
            raise ValueError("split receipt outside canonical cache")
        expected = json.loads(p.read_text())
        if split_projection_sha256(expected) == item.split_projection_sha256:
            matches.append((root, expected))
    if len(matches) != 1:
        raise ValueError("expected one pinned local split")
    root, receipt = matches[0]
    return item, root, receipt


def child(source):
    _, root, expected = locate(source)
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    t = time.perf_counter_ns()
    c = time.process_time_ns()
    actual = verify_split_projection(root, expected["full_projection_fingerprint"])
    wall = time.perf_counter_ns() - t
    cpu = time.process_time_ns() - c
    assert actual == expected
    print(json.dumps({"wall_ms": wall/1e6, "cpu_ms": cpu/1e6,
                      "rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                      "pin": split_projection_sha256(actual)}))


def main():
    source, base, output, blocks = sys.argv[1:]
    current = Path.cwd()
    base = Path(base).resolve()
    item, root, receipt = locate(source)
    before = _file_receipts(root)
    modes = {"separate": base, "shared": current}

    def run(mode):
        checkout = modes[mode]
        env = {**os.environ, "PYTHONPATH": str(checkout / "src")}
        r = json.loads(subprocess.check_output(
            [sys.executable, str(Path(__file__).resolve()), "child", item.source_id],
            cwd=checkout, env=env, text=True, timeout=120))
        assert r["pin"] == item.split_projection_sha256
        return r

    for mode in modes:
        run(mode)
    rng = random.Random(4255)
    samples = []
    for _ in range(int(blocks)):
        order = list(modes)
        rng.shuffle(order)
        for seq in (order, order[::-1]):
            samples.append({"order": seq, "results": {m: run(m) for m in seq}})
    assert before == _file_receipts(root)
    result = {"source": source, "nodes": receipt["nodes"], "edges": receipt["edges"],
              "sources": receipt["sources"], "pin": item.split_projection_sha256,
              "base_revision": subprocess.check_output(
                  ["git", "-C", str(base), "rev-parse", "HEAD"], text=True).strip(),
              "samples": samples,
              "medians": {m: {k: median(s["results"][m][k] for s in samples)
                              for k in ("wall_ms", "cpu_ms", "rss_kib")} for m in modes},
              "exact_receipts": 2 + 2*len(samples), "source_files_unchanged": True}
    Path(output).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "child":
        child(sys.argv[2])
    else:
        main()
