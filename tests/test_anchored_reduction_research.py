"""Research controls for fixed-anchor cost preservation, not proof equivalence."""
import hashlib
import itertools
import json
import subprocess
import sys
import unittest
from pathlib import Path

RESEARCH = Path(__file__).resolve().parents[1] / "research/dependency-bottlenecks"
sys.path.insert(0, str(RESEARCH))
try:
    from weighted_reduction_pilot import bfs, dijkstra, reduce_graph
finally:
    sys.path.pop(0)


class AnchoredReductionResearchTests(unittest.TestCase):
    def test_chain_keeps_cost_and_protected_cut(self):
        graph = {"s": {"v"}, "v": {"a"}, "a": {"w"}, "w": {"t"}, "t": set()}
        reduced, removed = reduce_graph(graph, {"s", "a", "t"})
        self.assertEqual(removed, 2)
        self.assertEqual(dijkstra(reduced, "s")["t"], 4)
        self.assertNotIn("t", dijkstra(reduced, "s", {"a"}))

    def test_minimum_parallel_alternative_and_cycle(self):
        graph = {"s": {"v", "t"}, "v": {"t"}, "t": {"s"}}
        reduced, _ = reduce_graph(graph, {"s", "t"})
        self.assertEqual(reduced, {"s": {"t": 1}, "t": {"s": 1}})

    def test_all_four_vertex_loop_free_digraphs_with_retained_deletion(self):
        nodes = ("s", "a", "v", "t")
        edges = tuple(itertools.permutations(nodes, 2))
        anchors = {"s", "a", "t"}
        for mask in range(1 << len(edges)):
            graph = {u: set() for u in nodes}
            for i, (u, v) in enumerate(edges):
                if mask & (1 << i):
                    graph[u].add(v)
            reduced, _ = reduce_graph(graph, anchors)
            for banned in (set(), {"a"}):
                for root in anchors - banned:
                    expected = bfs(graph, root, banned)
                    actual = dijkstra(reduced, root, banned)
                    self.assertEqual({t: expected.get(t) for t in anchors - banned},
                                     {t: actual.get(t) for t in anchors - banned},
                                     (mask, banned, root))

    def test_rejects_caller_supplied_graph_path(self):
        script = RESEARCH / "weighted_reduction_pilot.py"
        proc = subprocess.run([sys.executable, str(script), "--help"],
                              capture_output=True, text=True, timeout=5, check=False)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("uses only the pinned graph cache", proc.stderr)

    def test_frozen_real_receipt_binds_exact_script(self):
        receipt = json.loads((RESEARCH / "263-weighted-reduction-receipt.json").read_text())
        self.assertEqual(receipt["source_sha256"],
                         hashlib.sha256((RESEARCH / "weighted_reduction_pilot.py").read_bytes()).hexdigest())
        self.assertEqual(receipt["mismatches"], 0)
        self.assertEqual(receipt["original_nodes"] - receipt["removed_nodes"], receipt["reduced_nodes"])
        self.assertEqual(receipt["anchors"] ** 2, receipt["baseline_ordered_pair_checks"])
