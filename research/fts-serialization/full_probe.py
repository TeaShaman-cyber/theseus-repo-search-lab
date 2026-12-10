"""Fresh process full and split fingerprint witness against a local candidate."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from statistics import median

from probe import digest, locate, projection, read_only

from theseus_repo_search.split_projection import (
    _file_receipts,
    split_projection_sha256,
    verify_split_projection,
)


def child(source, phase):
    import resource

    path, receipt, item = locate(source)
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    before = digest(path)
    matches = []
    cache = Path.home() / ".cache/theseus-repo-search"
    for p in (cache / "split-v1" / item.artifact_identity).glob("*/receipt.json"):
        if json.loads(p.read_text()) == receipt:
            matches.append(p.parent)
    assert len(matches) == 1
    root = matches[0]
    split_before = _file_receipts(root)
    t = time.perf_counter_ns()
    c = time.process_time_ns()
    if phase == "full":
        with closing(read_only(path)) as conn:
            result = projection._fingerprint_rows(
                conn,
                conn.execute("SELECT source_id,target_id,relation,evidence_grade,producer FROM edges ORDER BY source_id,target_id,relation,producer"),
                conn.execute("SELECT key,value FROM meta ORDER BY key"))
        assert result == receipt["full_projection_fingerprint"]
    elif phase == "split":
        result = verify_split_projection(root, receipt["full_projection_fingerprint"])
        assert result == receipt
        assert split_projection_sha256(result) == item.split_projection_sha256
    else:
        raise ValueError("unknown phase")
    wall = (time.perf_counter_ns()-t)/1e6
    cpu = (time.process_time_ns()-c)/1e6
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    assert digest(path) == before
    assert _file_receipts(root) == split_before
    print(json.dumps({"wall_ms":wall,"cpu_ms":cpu,"rss_kib":rss,
                      "full_pin":receipt["full_projection_fingerprint"],
                      "split_pin":item.split_projection_sha256}))


def main():
    source, phase, baseline, candidate, output = sys.argv[1:]
    roots = {"baseline": Path(baseline), "native": Path(candidate)}
    script = Path(__file__).resolve()

    def run(mode):
        root = roots[mode]
        env = {**os.environ,"PYTHONPATH":str(root/"src")}
        return json.loads(subprocess.check_output(
            [sys.executable,str(script),"child",source,phase],
            cwd=root,env=env,text=True,timeout=60))

    for mode in roots:
        run(mode)
    samples = [{"order":order,"results":{m:run(m) for m in order}}
               for order in (["baseline","native"],["native","baseline"])]
    result = {"source":source,"phase":phase,"samples":samples,
              "median":{m:{k:median(s["results"][m][k] for s in samples)
                           for k in ("wall_ms","cpu_ms","rss_kib")} for m in roots},
              "exact_receipts":6}
    Path(output).write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print(json.dumps({"source":source,"phase":phase,"median":result["median"]}),flush=True)


if __name__ == "__main__":
    if len(sys.argv)==4 and sys.argv[1]=="child":
        child(sys.argv[2],sys.argv[3])
    else:
        main()
