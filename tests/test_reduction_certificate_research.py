"""Replay certificate controls: witnesses alone are not completeness."""
import itertools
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
