"""Replay fixed #280 controls with independent forward-reachability checks."""
from __future__ import annotations

import hashlib
import itertools
import json
import subprocess
from collections import defaultdict
from pathlib import Path

from bottlenecks import analyze

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.helper_evidence_packet import packet_bytes
from theseus_repo_search.helper_graph_ranking import rank_branches

# Fixed query arguments, independently matched against the versioned prior receipt.
CASES = (
    ("poincare-proof-endpoints", "lean:PoincareMT.m75SmoothPoincare", 5),
    ("clrs-lean", "lean:CLRS.Chapter21.Analysis.Ackermann.root_height_le_inverseAckermann", 4),
    ("clrs-lean", "lean:CLRS.Chapter22.Graph.kahnAux_sound", 4),
    ("fixing-the-fixpoint", "lean:DBSP.StreamTheory.Incremental.incremental", 3),
    ("zeta23", "lean:RHLinalg.frobSq", 3),
    ("leanprover-community-flt-regular", "lean:FltRegular.FltRegular.flt_regular", 3),
    ("provenance-lean", "lean:AnnotatedDatabase.toComposite", 3),
)


def validate_control(row, case):
    if (row["source"], row["target"], row["depth"]) != case or type(row["depth"]) is not int:
        raise ValueError("control receipt does not match fixed query")


def forward_distance(edges, source, target, depth, removed=None):
    """Independent layer-by-layer forward oracle; no reverse path tree."""
    if type(depth) is not int or not 0 <= depth <= 5:
        raise ValueError("invalid oracle depth")
    if source == removed or target == removed:
        return None
    out = defaultdict(set)
    for a, b in edges:
        if removed not in (a, b):
            out[a].add(b)
    frontier = {source}
    visited = set()
    for d in range(6):
        if d > depth:
            break
        if target in frontier:
            return d
        visited.update(frontier)
        frontier = set().union(*(out[a] for a in frontier))-visited
        if not frontier:
            break
    return None


def verify(edges, target, candidates, result, complete, depth):
    edge_set = set(edges)
    paths = result["paths"]
    inventory = {n for e in edges for n in e}-{target}
    checks = 0
    for c in candidates:
        distance = forward_distance(edges, c, target, depth)
        checks += 1
        assert distance == (len(paths[c])-1 if c in paths else None)
        if c not in paths:
            continue
        assert all(e in edge_set for e in itertools.pairwise(paths[c]))
        # Exhaust ALL vertices, including those off the chosen path.
        # Any genuine cut must lie on that path.
        for node in sorted(inventory-{c}):
            alternative = forward_distance(edges, c, target, depth, node)
            checks += 1
            expected = node in paths[c][1:-1] and alternative is None
            observed = any(row["node"] == node and c in (
                row["bounded_cut_candidates"] if complete else row["unknown_candidates"])
                for row in result["intermediates"])
            assert observed == expected
    for row in result["intermediates"]:
        members = set(row["witness_candidates"])
        cuts, unknown, bypass = (set(row[k]) for k in (
            "bounded_cut_candidates", "unknown_candidates", "bypass_paths"))
        assert cuts | unknown | bypass == members
        assert len(cuts) + len(unknown) + len(bypass) == len(members)
        for c, path in row["bypass_paths"].items():
            assert path[0] == c
            assert path[-1] == target
            assert row["node"] not in path
            assert len(path)-1 == forward_distance(edges, c, target, depth, row["node"])
            assert all(e in edge_set for e in itertools.pairwise(path))
    return checks


def main():
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    controls = Path("research/evidence-budget/265-repertoire.jsonl")
    for case, line in zip(CASES, controls.read_text().splitlines(), strict=True):
        r = json.loads(line)
        validate_control(r, case)
        sid, target, depth = case
        candidates = r["candidates"]
        graph = json.loads(subprocess.check_output([
            "./tools/repo-search", "query", "rdeps", sid, target,
            "--depth", str(depth), "--max-edges", "500"]))
        assert graph["artifact_identity"] == r["artifact_identity"]
        assert graph["catalog_sha256"] == r["catalog_sha256"]
        if not candidates:
            print(json.dumps({"source": sid, "target": target, "status": "NO_CANDIDATES"}), flush=True)
            continue
        rank = rank_branches(catalog, sid, target, candidates, graph, depth=depth, max_edges=500)
        # Do not promote static/preview evidence.
        if graph["evidence_boundary"] != "ELABORATED_DEPENDENCY":
            print(json.dumps({"source": sid, "target": target, "status": "PREVIEW_UNAVAILABLE"}), flush=True)
            continue
        edges = sorted({(e["source_id"], e["target_id"]) for e in graph["edges"]
                        if e["relation"] == "value_dependency"
                        and e["evidence_grade"] == "ELABORATED_VALUE_DEPENDENCY"})
        complete = rank["complete_within_scope"]
        result = analyze(edges, target, candidates, depth, complete)
        assert {c: len(path)-1 for c, path in result["paths"].items()} == {
            row["candidate_id"]: row["distance"] for row in rank["ranked"]}
        checks = verify(edges, target, candidates, result, complete, depth)
        output = {"schema": "research.dependency-bottlenecks.v1", "source": sid, "target": target,
                  "candidates": candidates, "artifact_identity": graph["artifact_identity"],
                  "catalog_sha256": graph["catalog_sha256"], "graph_status": graph["status"],
                  "graph_sha256": hashlib.sha256(packet_bytes(graph)).hexdigest(),
                  "value_edges": len(edges), "forward_oracle_checks": checks, **result}
        print(json.dumps(output, ensure_ascii=False, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
