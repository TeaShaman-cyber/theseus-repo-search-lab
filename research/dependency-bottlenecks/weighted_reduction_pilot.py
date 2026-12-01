"""Exploratory anchored reduction on a pinned ETH graph; stdlib + DuckDB CLI."""
import collections
import csv
import hashlib
import heapq
import io
import json
import pathlib
import subprocess
import sys

EXPECTED = "a3956cc42d542908dc4b22b3ef7d8d7bd87249d146a05161eb5c98505270be90"
ROOTS = ("lean:MainResults.mainTheorem", "lean:MainResults.ethIsFalse")
GRAPH = (pathlib.Path.home() / ".cache/theseus-repo-search/graph-serving-v1"
         / "fe01f1123d2bb48909bf0169c5e99369d57c6356d6bad75f3e6df92caf407f64"
         / "2b07430d3d1cce0c5a175fd35d52687663e0fdf80bb2f6a5b636c16acab915e4"
         / "graph.duckdb")

def bfs(adj, root, banned=frozenset()):
    assert root not in banned
    dist = {root: 0}
    queue = collections.deque([root])
    while queue:
        u = queue.popleft()
        for v in adj[u]:
            if v not in banned and v not in dist:
                dist[v] = dist[u] + 1
                queue.append(v)
    return dist

def dijkstra(adj, root, banned=frozenset()):
    assert root not in banned
    dist = {root: 0}
    queue = [(0, root)]
    while queue:
        d, u = heapq.heappop(queue)
        if d != dist[u]:
            continue
        for v, w in adj[u].items():
            if v not in banned and d + w < dist.get(v, float("inf")):
                dist[v] = d + w
                heapq.heappush(queue, (d + w, v))
    return dist

def eliminate_vertex(out, incoming, v):
    """Replace incident pairs by their local minimum-cost shortcuts."""
    ins = [(u, out[u][v]) for u in sorted(incoming[v])]
    outs = sorted(out[v].items())
    for u, _ in ins:
        del out[u][v]
    for w, _ in outs:
        incoming[w].remove(v)
    del out[v]
    del incoming[v]
    for u, x in ins:
        for w, y in outs:
            if u != w and x + y < out[u].get(w, float("inf")):
                out[u][w] = x + y
                incoming[w].add(u)
    return {u for u, _ in ins} | {w for w, _ in outs}

def reduce_graph(original, anchors):
    out = {u: dict.fromkeys((v for v in vs if v != u), 1) for u, vs in original.items()}
    incoming = {u: set() for u in out}
    for u, vs in out.items():
        for v in vs:
            incoming[v].add(u)

    def eligible(v):
        return v in out and v not in anchors and min(len(out[v]), len(incoming[v])) <= 1

    queue = [v for v in out if eligible(v)]
    heapq.heapify(queue)
    queued = set(queue)
    removed = 0
    while queue:
        v = heapq.heappop(queue)
        queued.remove(v)
        if not eligible(v):
            continue
        affected = eliminate_vertex(out, incoming, v)
        removed += 1
        for a in sorted(affected):
            if a not in queued and eligible(a):
                heapq.heappush(queue, a)
                queued.add(a)
    assert anchors <= out.keys()
    assert all(not eligible(v) for v in out)
    assert all(u in incoming[v] for u, vs in out.items() for v in vs)
    assert all(v in out[u] for v, us in incoming.items() for u in us)
    return out, removed

def main():
    with GRAPH.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if digest != EXPECTED:
        raise ValueError("pinned graph digest mismatch")
    sql = """SELECT DISTINCT source_id,target_id FROM edges
    WHERE relation='value_dependency' AND evidence_grade='ELABORATED_VALUE_DEPENDENCY'
    ORDER BY 1,2"""
    p = subprocess.run(["duckdb", "-readonly", "-no-init", "-csv", "-noheader",
                        "graph.duckdb", "-c", "SET threads=2; SET memory_limit='512MB'; "+sql],
                       cwd=GRAPH.parent, text=True, capture_output=True, check=True, timeout=60)
    adj = collections.defaultdict(set)
    for u, v in csv.reader(io.StringIO(p.stdout)):
        adj[u].add(v)
        adj[v]
    assert set(ROOTS) <= adj.keys()
    cone = set().union(*(bfs(adj, r) for r in ROOTS))
    assert all(adj[u] <= cone for u in cone)
    original = {u: adj[u] for u in sorted(cone)}
    assert [len(bfs(original, r))-1 for r in ROOTS] == [6102, 6208]
    direct = set().union(*(original[r] for r in ROOTS)) - set(ROOTS)
    # Frozen exploratory anchor rule, not a held-out test: preserve both roots,
    # their direct successors and the 24 lexicographically smallest SHA256 ranks
    # among all other vertices, independent of any reducer result.
    sample = sorted(cone - direct - set(ROOTS),
                    key=lambda n: (hashlib.sha256(n.encode()).hexdigest(), n))[:24]
    anchors = set(ROOTS) | direct | set(sample)
    reduced, removed = reduce_graph(original, anchors)
    # Compare every ordered anchor pair without deletion, then both roots to
    # every retained anchor after single direct-neighbor deletions and joint
    # deletion of all direct neighbors. Include unreachable and reflexive pairs.
    checks = 0
    for root in sorted(anchors):
        a, b = bfs(original, root), dijkstra(reduced, root)
        for t in anchors:
            assert a.get(t) == b.get(t), ("baseline", root, t, a.get(t), b.get(t))
            checks += 1
    deletion_cases = [frozenset({u}) for u in sorted(direct)] + [frozenset(direct)]
    deletion_checks = 0
    for banned in deletion_cases:
        for root in ROOTS:
            a, b = bfs(original, root, banned), dijkstra(reduced, root, banned)
            for t in anchors - banned:
                assert a.get(t) == b.get(t), ("deletion", sorted(banned), root, t, a.get(t), b.get(t))
                deletion_checks += 1
    result = {
        "graph_sha256": digest, "source_sha256": hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(),
        "scope": "union of two reflexive value-dependency cones; unit original costs",
        "roots": list(ROOTS), "anchor_rule": "roots + direct successors + 24 smallest SHA256 ranks of other vertices",
        "anchors": len(anchors), "anchor_set_sha256": hashlib.sha256(json.dumps(sorted(anchors), separators=(",",":")).encode()).hexdigest(),
        "direct_anchors": len(direct), "original_nodes": len(original),
        "original_edges": sum(len(v) for v in original.values()),
        "reduced_nodes": len(reduced), "reduced_edges": sum(len(v) for v in reduced.values()),
        "removed_nodes": removed, "max_reduced_edge_cost": max(w for vs in reduced.values() for w in vs.values()),
        "baseline_ordered_pair_checks": checks, "deletion_scenarios": len(deletion_cases),
        "deletion_root_anchor_checks": deletion_checks, "mismatches": 0,
        "boundary": "exploratory fixed-anchor distance checks only; no provenance, path multiplicity, logical necessity, source-level Lean refactoring or semantic similarity claim"
    }
    print(json.dumps(result, indent=2, sort_keys=True))

if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("uses only the pinned graph cache; no path argument accepted")
    main()
