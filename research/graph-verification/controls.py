"""Negative controls on private disposable copies of the accepted Bignum graph."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from probe import verify_combined

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.local_graph_cache import _native, _verify_graph
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256


def get_root(name):
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    item = next(i for i in catalog.corpora if i.source_id == name)
    cache = Path.home() / ".cache/theseus-repo-search"
    for p in (cache / "split-v1" / item.artifact_identity).glob("*/receipt.json"):
        expected = json.loads(p.read_text())
        if split_projection_sha256(expected) == item.split_projection_sha256:
            assert verify_split_projection(p.parent, expected["full_projection_fingerprint"]) == expected
            return p.parent
    raise ValueError("no pinned split")


def run(mode, root, db):
    if mode == "baseline":
        _verify_graph(root, db, "duckdb")
    else:
        verify_combined(root, db, mode == "compact")


def controls():
    root = get_root("bignum-memory")
    modes = ("baseline", "combined", "compact")
    # All mutations are confined to newly-created temporary graph copies.
    cases = {
        "missing_edge": "DELETE FROM compact_edges WHERE rowid=(SELECT min(rowid) FROM compact_edges);",
        "duplicate_edge": "INSERT INTO compact_edges SELECT * FROM compact_edges LIMIT 1;",
        "changed_grade": "UPDATE compact_edges SET evidence_grade='changed' WHERE rowid=(SELECT min(rowid) FROM compact_edges);",
        "wrong_view": "CREATE OR REPLACE VIEW edges AS SELECT a.id source_id,b.id target_id,e.relation,e.evidence_grade,e.producer FROM compact_edges e JOIN nodes a ON a.node_key=e.source_key JOIN nodes b ON b.node_key=e.target_key WHERE e.rowid<>(SELECT min(rowid) FROM compact_edges);",
        "dangling_endpoint": "UPDATE compact_edges SET source_key=-1 WHERE rowid=(SELECT min(rowid) FROM compact_edges);",
        "changed_node": "UPDATE nodes SET id=id||'_changed' WHERE node_key=(SELECT min(node_key) FROM nodes);",
        "unknown_view_endpoint": "CREATE OR REPLACE VIEW edges AS SELECT 'unknown:'||a.id source_id,b.id target_id,e.relation,e.evidence_grade,e.producer FROM compact_edges e JOIN nodes a ON a.node_key=e.source_key JOIN nodes b ON b.node_key=e.target_key;",
        "extra_node": "INSERT INTO nodes VALUES (-1,'extra:node');",
    }
    out = {}
    with tempfile.TemporaryDirectory(prefix="rs425-control-") as td:
        for name, sql in cases.items():
            db = Path(td) / (name + ".duckdb")
            shutil.copyfile(root / "graph.duckdb", db)
            _native("duckdb", db, sql + " CHECKPOINT;")
            observed = {}
            for mode in modes:
                try:
                    run(mode, root, db)
                except (ValueError, KeyError) as err:
                    observed[mode] = type(err).__name__
                else:
                    raise AssertionError((name, mode, "accepted changed graph"))
            out[name] = observed
            db.unlink()
    return out


if __name__ == "__main__":
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    if len(sys.argv) == 3:
        # Resource probe: same independent input verification outside measured command
        # is NOT possible in this single process; explicitly includes get_root.
        mode, name = sys.argv[1:]
        root = get_root(name)
        run(mode, root, root / "graph.duckdb")
    else:
        print(json.dumps(controls(), indent=2, sort_keys=True))
