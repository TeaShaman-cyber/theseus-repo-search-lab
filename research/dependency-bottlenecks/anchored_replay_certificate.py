"""Research certificate: replay every local elimination, recover original witnesses."""
import collections
import csv
import hashlib
import io
import json
import pathlib
import subprocess
from unittest.mock import patch

import weighted_reduction_pilot as pilot


def produce(original, anchors):
    order = []
    eliminate = pilot.eliminate_vertex

    def record(out, incoming, vertex):
        affected = eliminate(out, incoming, vertex)
        order.append(vertex)
        return affected

    with patch.object(pilot, "eliminate_vertex", record):
        reduced, count = pilot.reduce_graph(original, anchors)
    if count != len(order):
        raise ValueError("elimination count mismatch")
    return order, reduced


def replay_step(paths, vertex):
    # Independent flat relation scan, not the producer's adjacency updates.
    incoming = [(u, p) for (u, v), p in paths.items() if v == vertex and u != vertex]
    outgoing = [(v, p) for (u, v), p in paths.items() if u == vertex and v != vertex]
    if min(len(incoming), len(outgoing)) > 1:
        raise ValueError("ineligible suppression: both degrees exceed one")
    remaining = {(u, v): p for (u, v), p in paths.items() if vertex not in (u, v)}
    for u, left in incoming:
        for v, right in outgoing:
            if u == v:
                continue
            candidate = left + right[1:]
            old = remaining.get((u, v))
            if old is None or (len(candidate), candidate) < (len(old), old):
                remaining[u, v] = candidate
    return remaining


def verify(original, anchors, order, reduced):
    """Check exact final relation, not merely that the reported shortcuts exist."""
    retained = set(original)
    if not anchors <= retained:
        raise ValueError("unknown anchor")
    paths = {(u, v): (u, v) for u, vs in original.items() for v in vs if u != v}
    if any(v not in retained for _, v in paths):
        raise ValueError("unknown endpoint")
    for vertex in order:
        if vertex not in retained or vertex in anchors:
            raise ValueError("invalid suppression order")
        paths = replay_step(paths, vertex)
        retained.remove(vertex)
    indegree = collections.Counter(v for _, v in paths)
    outdegree = collections.Counter(u for u, _ in paths)
    if any(min(indegree[u], outdegree[u]) <= 1 for u in retained - anchors):
        raise ValueError("suppression order did not reach a fixed point")
    expected = {u: {} for u in retained}
    for (u, v), path in paths.items():
        expected[u][v] = len(path) - 1
        if any(x in retained for x in path[1:-1]):
            raise ValueError("retained interior vertex")
        if any(b not in original[a] for a, b in zip(path, path[1:])):
            raise ValueError("non-original witness edge")
    if expected != reduced:
        raise ValueError("final graph differs from full replay")
    return paths


def pinned_graph():
    with pilot.GRAPH.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if digest != pilot.EXPECTED:
        raise ValueError("pinned graph digest mismatch")
    sql = """SELECT DISTINCT source_id,target_id FROM edges
    WHERE relation='value_dependency' AND evidence_grade='ELABORATED_VALUE_DEPENDENCY'
    ORDER BY 1,2"""
    p = subprocess.run(["duckdb", "-readonly", "-no-init", "-csv", "-noheader",
                        "graph.duckdb", "-c", "SET threads=2; SET memory_limit='512MB'; "+sql],
                       cwd=pilot.GRAPH.parent, text=True, capture_output=True, check=True, timeout=60)
    adj = collections.defaultdict(set)
    for u, v in csv.reader(io.StringIO(p.stdout)):
        adj[u].add(v)
        adj[v]
    cone = set().union(*(pilot.bfs(adj, r) for r in pilot.ROOTS))
    original = {u: adj[u] for u in sorted(cone)}
    direct = set().union(*(original[r] for r in pilot.ROOTS)) - set(pilot.ROOTS)
    sample = sorted(cone - direct - set(pilot.ROOTS),
                    key=lambda n: (hashlib.sha256(n.encode()).hexdigest(), n))[:24]
    return original, set(pilot.ROOTS) | direct | set(sample)


def digest_json(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def main():
    original, anchors = pinned_graph()
    order, reduced = produce(original, anchors)
    witnesses = verify(original, anchors, order, reduced)
    prior = json.loads(pathlib.Path(__file__).with_name("263-weighted-reduction-receipt.json").read_text())
    if (len(reduced), len(witnesses), len(order), digest_json(sorted(anchors))) != (
        prior["reduced_nodes"], prior["reduced_edges"], prior["removed_nodes"], prior["anchor_set_sha256"]
    ):
        raise ValueError("prior experiment identity mismatch")
    result = {
        "graph_sha256": pilot.EXPECTED,
        "source_sha256": hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(),
        "producer_sha256": hashlib.sha256(pathlib.Path(pilot.__file__).read_bytes()).hexdigest(),
        "anchor_set_sha256": digest_json(sorted(anchors)),
        "order_sha256": digest_json(order),
        "reduced_graph_sha256": digest_json(reduced),
        "witnesses_sha256": digest_json([[u, v, p] for (u, v), p in sorted(witnesses.items())]),
        "suppression_steps": len(order), "verified_final_edges": len(witnesses),
        "retained_vertices": len(reduced), "anchors": len(anchors),
        "witness_original_edge_occurrences": sum(len(p)-1 for p in witnesses.values()),
        "max_witness_cost": max(len(p)-1 for p in witnesses.values()),
        "status": "EXACT_REPLAY_VERIFIED",
        "boundary": "unit-cost indexed graph only; fixed retained deletion domain; no Lean source-level or semantic proof equivalence"
    }
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
