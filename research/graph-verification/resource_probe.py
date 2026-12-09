"""Fresh-process resource samples, excluding independent split preflight."""
from __future__ import annotations

import json
import os
import resource
import subprocess
import sys
import time
from pathlib import Path

from controls import get_root, run

MODES = ("baseline", "combined", "compact")


def child(mode, root):
    root = Path(root)
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    before = time.perf_counter_ns()
    run(mode, root, root / "graph.duckdb")
    elapsed = time.perf_counter_ns() - before
    own = resource.getrusage(resource.RUSAGE_SELF)
    native = resource.getrusage(resource.RUSAGE_CHILDREN)
    print(json.dumps({"wall_ms": elapsed / 1e6,
                      "python_peak_kib": own.ru_maxrss,
                      "largest_child_peak_kib": native.ru_maxrss,
                      "total_cpu_ms": 1000 * (own.ru_utime + own.ru_stime +
                                              native.ru_utime + native.ru_stime)}))


def main():
    root = get_root("provenance-lean")
    out = {}
    for mode in MODES:
        out[mode] = [json.loads(subprocess.check_output(
            [sys.executable, __file__, mode, str(root)], text=True,
            timeout=180)) for _ in range(3)]
    print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == "__main__":
    if len(sys.argv) == 3:
        child(sys.argv[1], sys.argv[2])
    else:
        main()
