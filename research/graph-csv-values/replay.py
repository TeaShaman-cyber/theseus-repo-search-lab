"""Offline exact-head qualification of native graph CSV fix on accepted local artifacts."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.graph import traverse_connection
from theseus_repo_search.local_graph_cache import prepare_local_graph
from theseus_repo_search.split_graph_query import (
    SplitGraphConnection,
    publish_serving_graph,
)
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256


def run(name, catalog, cache):
    item = next(i for i in catalog.corpora if i.source_id == name)
    candidates = []
    for path in (cache / "split-v1" / item.artifact_identity).glob("*/receipt.json"):
        receipt = json.loads(path.read_text())
        if split_projection_sha256(receipt) == item.split_projection_sha256:
            candidates.append((path.parent, receipt))
    assert len(candidates) == 1
    root, receipt = candidates[0]
    assert verify_split_projection(root, receipt["full_projection_fingerprint"]) == receipt
    paths = list(cache.glob(f"*/repo-search-sqlite-v1/{name}/{item.artifact_identity}/index.sqlite"))
    assert len(paths) == 1
    full = paths[0]
    with tempfile.TemporaryDirectory(prefix="rs425-csv-replay-") as td:
        dest = Path(td) / "split"
        first = prepare_local_graph(full, dest, receipt["full_projection_fingerprint"])
        assert first["graph_status"] == "CREATED"
        assert first["split"] == receipt
        second = prepare_local_graph(full, dest, receipt["full_projection_fingerprint"])
        assert second["graph_status"] == "REUSED"
        assert second["split"] == receipt
        db = publish_serving_graph(item, {**first, "directory": str(dest)}, cache_root=Path(td) / "cache")
        assert publish_serving_graph(item, {**second, "directory": str(dest)}, cache_root=Path(td) / "cache") == db
        results = []
        with sqlite3.connect(full.resolve().as_uri() + "?mode=ro", uri=True) as original, sqlite3.connect(
            (dest / "search.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        ) as search:
            for reverse in (False, True):
                col = "target_id" if reverse else "source_id"
                seeds = original.execute(
                    f"SELECT {col} FROM edges GROUP BY {col} HAVING count(*) BETWEEN 1 AND 10 ORDER BY {col} LIMIT 3"
                ).fetchall()
                assert seeds
                for (seed,) in seeds:
                    expected = traverse_connection(original, seed, depth=2, reverse=reverse, max_edges=30)
                    assert expected.found
                    assert expected.edges
                    for _ in range(2):
                        with SplitGraphConnection(search, db) as conn:
                            actual = traverse_connection(conn, seed, depth=2, reverse=reverse, max_edges=30)
                        assert actual == expected
                    results.append({"seed": seed, "reverse": reverse, "edges": len(expected.edges), "equal_reads": 2})
        return {"source": name, "artifact_identity": item.artifact_identity,
                "split_pin": item.split_projection_sha256, "nodes": receipt["nodes"], "edges": receipt["edges"],
                "cold": "CREATED", "warm": "REUSED", "exact_split_receipt": True, "queries": results}


def main():
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    cache = Path.home() / ".cache/theseus-repo-search"
    out = [run(name, catalog, cache) for name in ("bignum-memory", "fixing-the-fixpoint")]
    Path(sys.argv[1]).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
