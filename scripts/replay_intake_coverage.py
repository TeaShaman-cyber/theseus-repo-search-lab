"""Replay a versioned coverage plan against an artifact and its local index."""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from theseus_repo_search.artifact import artifact_identity, load_artifact
from theseus_repo_search.corpus_coverage import coverage_report
from theseus_repo_search.graph import dependencies, reverse_dependencies
from theseus_repo_search.json_contract import strict_json_loads
from theseus_repo_search.replay_contract import require_context_chunks
from theseus_repo_search.retrieval import context, search


def replay_witness(db: Path, witness):
    target = witness["declaration"]
    path = witness["source_path"]
    direction = witness["direction"]
    neighbor = witness["neighbor"]
    key = "lean:" + target
    hits = search(db, key, limit=1, mode="evidence")
    if len(hits) != 1 or hits[0].declaration_id != key or hits[0].match_mode != "exact" or hits[0].source_path != path:
        raise ValueError(f"exact replay source binding failed: {target}")
    graph = dependencies(db, target, depth=1) if direction == "forward" else reverse_dependencies(db, target, depth=1)
    endpoint = "target_id" if direction == "forward" else "source_id"
    if neighbor is None:
        if graph.edges:
            raise ValueError(f"isolated replay witness has edges: {target}")
    elif not any(edge[endpoint] == "lean:" + neighbor for edge in graph.edges):
        raise ValueError(f"replay witness dependency absent: {target}")
    chunks = require_context_chunks(context(db, target, depth=1, token_budget=8000))
    if not any(chunk.get("declaration_id") == key and chunk.get("source_path") == path for chunk in chunks):
        raise ValueError(f"replay witness context absent: {target}")
    return {**witness, "edge_count": len(graph.edges)}


def replay_coverage(artifact: Path, db: Path, plan):
    manifest, nodes, edges, sources = load_artifact(artifact)
    identity = artifact_identity(manifest)
    if not db.is_file():
        raise ValueError("projection database is missing")
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        row = conn.execute("SELECT value FROM meta WHERE key='artifact_identity'").fetchone()
    if row != (identity,):
        raise ValueError("projection identity differs from artifact")
    raw = strict_json_loads((artifact / "raw-depgraph.json").read_text())
    report = coverage_report(raw, nodes, edges, sources, plan, manifest.producer.kind)
    results = [replay_witness(db, witness) for witness in plan["witnesses"]]
    return {"status": "PASS", "artifact_identity": identity,
            "coverage": report, "witnesses": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("artifact", "db", "plan", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    result = replay_coverage(args.artifact, args.db, strict_json_loads(args.plan.read_text()))
    args.out.write_text(json.dumps(result, sort_keys=True) + "\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
