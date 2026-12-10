"""Profile real local rebuild and both cache verification boundaries, unchanged checks."""
from __future__ import annotations

import json
import os
import resource
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import ExitStack, closing
from functools import wraps
from hashlib import file_digest
from pathlib import Path
from unittest.mock import patch

from theseus_repo_search import multicorpus, projection

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "full-fingerprint-cost"))
from profile import locate


def sha(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def measure(source):
    source_db, split_receipt, item = locate(source)
    source_root = source_db.parent
    receipt = json.loads((source_root / "verified.json").read_text())
    assert receipt["artifact_identity"] == item.artifact_identity
    assert receipt["fingerprint_sha256"] == item.fingerprint_sha256
    assert receipt["projection_fingerprint"] == split_receipt["full_projection_fingerprint"]
    assert receipt["catalog_sha256"] == source_root.parents[2].name
    repo = Path.cwd()
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    before = sha(source_db)
    parts = []
    calls = []
    phase = "copy"

    def timed(label, fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            t = time.perf_counter_ns()
            c = time.process_time_ns()
            result = fn(*args, **kwargs)
            calls.append({"phase": phase, "operation": label,
                          "wall_ms": (time.perf_counter_ns()-t)/1e6,
                          "cpu_ms": (time.process_time_ns()-c)/1e6})
            return result
        return wrapper

    def execute(label, fn):
        nonlocal phase
        phase = label
        t = time.perf_counter_ns()
        c = time.process_time_ns()
        result = fn()
        parts.append({"phase": phase, "wall_ms": (time.perf_counter_ns()-t)/1e6,
                      "cpu_ms": (time.process_time_ns()-c)/1e6,
                      "rss_highwater_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss})
        return result

    def identity(root):
        # Diagnostic only. Do not use this as a verification receipt or acceptance gate.
        files = [root / "index.sqlite", root / "verified.json",
                 *sorted((root / "release" / "artifact").iterdir())]
        result = {}
        for file in files:
            assert file.is_file()
            assert not file.is_symlink()
            stat = file.stat()
            result[str(file.relative_to(root))] = {
                "device": stat.st_dev, "inode": stat.st_ino,
                "bytes": stat.st_size, "sha256": sha(file)}
        with closing(sqlite3.connect((root / "index.sqlite").as_uri()+"?mode=ro", uri=True)) as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone() == ("delete",)
        assert not any((root / ("index.sqlite"+suffix)).exists()
                       for suffix in ("-wal", "-shm", "-journal"))
        return result

    with tempfile.TemporaryDirectory(prefix="rs425-cold-stage-") as td:
        root = Path(td)
        stage = root / "stage"
        stage.mkdir()
        (stage / "release").mkdir()
        execute("copy_existing_artifact", lambda: shutil.copytree(
            source_root / "release" / "artifact", stage / "release" / "artifact"))
        shutil.copyfile(source_root / "verified.json", stage / "verified.json")
        # This is a legacy receipt replay, not adoption into the current catalog namespace.
        verify = lambda p: multicorpus._verify_cached_state(
            p, corpus=item, repository_root=repo,
            cache_identity=receipt["catalog_sha256"], legacy=True)
        with ExitStack() as stack:
            for module, name, label in (
                (projection, "load_artifact", "artifact"),
                (multicorpus, "load_artifact", "artifact"),
                (projection, "projection_fingerprint", "fingerprint"),
                (multicorpus, "projection_fingerprint", "fingerprint"),
                (multicorpus, "_quick_check", "quick_check"),
            ):
                stack.enter_context(patch.object(module, name, timed(label, getattr(module,name))))
            fp = execute("build_projection", lambda: projection.build_projection(
                stage / "release" / "artifact", stage / "index.sqlite"))
            assert fp == receipt["projection_fingerprint"]
            execute("post_build_quick_check", lambda: multicorpus._quick_check(stage / "index.sqlite"))
            verified = execute("stage_full_verify", lambda: verify(stage))
            assert verified.projection_fingerprint == fp
            stage_identity = execute("stage_physical_diagnostic", lambda: identity(stage))
            final = root / "final"
            execute("rename", lambda: stage.rename(final))
            final_identity = execute("final_physical_diagnostic", lambda: identity(final))
            assert stage_identity == final_identity
            state = execute("final_full_verify", lambda: verify(final))
            assert state.projection_fingerprint == fp
            assert state.artifact_identity == item.artifact_identity
        total_bytes = sum(x["bytes"] for x in stage_identity.values())
    assert sha(source_db) == before
    return {"source": source, "artifact_identity": item.artifact_identity,
            "projection_fingerprint": fp, "split_pin": item.split_projection_sha256,
            "legacy_catalog": receipt["catalog_sha256"], "phases": parts,
            "calls": calls, "diagnostic_bytes": total_bytes,
            "same_physical_identity": True, "source_db_unchanged": True,
            "scratch_removed": True}


if __name__ == "__main__":
    result = measure(sys.argv[1])
    Path(sys.argv[2]).write_text(json.dumps(result, indent=2, sort_keys=True)+"\n")
    print(json.dumps(result), flush=True)
