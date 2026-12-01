"""Replay certificate controls: witnesses alone are not completeness."""
import hashlib
import itertools
import json
import sys
import unittest
from pathlib import Path

RESEARCH = Path(__file__).resolve().parents[1] / "research/dependency-bottlenecks"
sys.path.insert(0, str(RESEARCH))
try:
    from anchored_replay_certificate import produce, verify
finally:
    sys.path.pop(0)


class ReductionCertificateTests(unittest.TestCase):
    def setUp(self):
        self.graph = {"s": {"v", "t"}, "v": {"a"}, "a": {"t"}, "t": set()}
        self.anchors = {"s", "a", "t"}
        self.order, self.reduced = produce(self.graph, self.anchors)

    def test_exact_replay_and_original_witness(self):
        witnesses = verify(self.graph, self.anchors, self.order, self.reduced)
        self.assertEqual(witnesses["s", "a"], ("s", "v", "a"))
        self.assertEqual(witnesses["s", "t"], ("s", "t"))

    def test_missing_shortcut_rejected(self):
        bad = {u: dict(vs) for u, vs in self.reduced.items()}
        del bad["s"]["a"]
        with self.assertRaises(ValueError):
            verify(self.graph, self.anchors, self.order, bad)

    def test_valid_but_nonminimum_witness_not_enough(self):
        graph = {"s": {"v", "t"}, "v": {"t"}, "t": set()}
        order, reduced = produce(graph, {"s", "t"})
        reduced["s"]["t"] = 2
        with self.assertRaises(ValueError):
            verify(graph, {"s", "t"}, order, reduced)

    def test_protected_or_duplicate_suppression_rejected(self):
        for order in (["a"], self.order * 2, ["unknown"]):
            with self.subTest(order=order), self.assertRaises(ValueError):
                verify(self.graph, self.anchors, order, self.reduced)

    def test_isolated_anchor_cannot_disappear(self):
        graph = {"s": {"v"}, "v": set(), "t": set()}
        order, reduced = produce(graph, {"s", "t"})
        del reduced["t"]
        with self.assertRaises(ValueError):
            verify(graph, {"s", "t"}, order, reduced)

    def test_all_four_vertex_graphs_and_retained_pairs(self):
        nodes = ("s", "a", "v", "t")
        possible = tuple(itertools.permutations(nodes, 2))
        for mask in range(1 << len(possible)):
            original = {u: set() for u in nodes}
            for i, (u, v) in enumerate(possible):
                if mask & (1 << i):
                    original[u].add(v)
            order, reduced = produce(original, {"s", "a", "t"})
            witnesses = verify(original, {"s", "a", "t"}, order, reduced)
            self.assertEqual(len(witnesses), sum(map(len, reduced.values())))

    def test_ineligible_elimination_rejected_even_with_exact_result(self):
        graph = {"a": {"v"}, "b": {"v"}, "v": {"c", "d"}, "c": set(), "d": set()}
        reduced = {"a": {"c": 2, "d": 2}, "b": {"c": 2, "d": 2}, "c": {}, "d": {}}
        with self.assertRaisesRegex(ValueError, "ineligible"):
            verify(graph, {"a", "b", "c", "d"}, ["v"], reduced)

    def test_composed_witness(self):
        graph = {"s": {"v"}, "v": {"w"}, "w": {"t"}, "t": set()}
        order, reduced = produce(graph, {"s", "t"})
        self.assertEqual(len(order), 2)
        self.assertEqual(verify(graph, {"s", "t"}, order, reduced)["s", "t"],
                         ("s", "v", "w", "t"))
        self.assertEqual(reduced["s"]["t"], 3)

    def test_receipt_identity(self):
        receipt = json.loads((RESEARCH / "263-replay-certificate-receipt.json").read_text())
        for field, filename in (
            ("source_sha256", "anchored_replay_certificate.py"),
            ("producer_sha256", "weighted_reduction_pilot.py"),
        ):
            self.assertEqual(receipt[field], hashlib.sha256((RESEARCH / filename).read_bytes()).hexdigest())
        prior = json.loads((RESEARCH / "263-weighted-reduction-receipt.json").read_text())
        for field in ("graph_sha256", "anchor_set_sha256", "anchors"):
            self.assertEqual(receipt[field], prior[field])
        self.assertEqual(receipt["suppression_steps"], prior["removed_nodes"])
        self.assertEqual(receipt["verified_final_edges"], prior["reduced_edges"])
        self.assertEqual(receipt["retained_vertices"], prior["reduced_nodes"])

    def test_premature_stop_rejected(self):
        graph = {"s": {"v"}, "v": {"t"}, "t": set()}
        partial = {"s": {"v": 1}, "v": {"t": 1}, "t": {}}
        with self.assertRaisesRegex(ValueError, "fixed point"):
            verify(graph, {"s", "t"}, [], partial)
