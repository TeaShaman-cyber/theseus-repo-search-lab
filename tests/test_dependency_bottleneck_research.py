"""Synthetic controls for scoped graph bottleneck analysis, not proof necessity."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research/dependency-bottlenecks"))
try:
    from bottlenecks import analyze
    from run_bottlenecks import forward_distance, validate_control, verify
finally:
    sys.path.pop(0)


class BottleneckResearchTests(unittest.TestCase):
    def test_chain_shared_cut(self):
        result = analyze([("A", "M"), ("B", "M"), ("M", "T")], "T", ["A", "B"], 2, True)
        row = result["intermediates"][0]
        self.assertEqual(row["node"], "M")
        self.assertEqual(row["witness_candidates"], ["A", "B"])
        self.assertEqual(row["bounded_cut_candidates"], ["A", "B"])
        self.assertEqual(row["bypass_paths"], {})
        self.assertEqual(row["unknown_candidates"], [])

    def test_diamond_shortest_witness_does_not_imply_cut(self):
        result = analyze([("A", "M"), ("M", "T"), ("A", "N"), ("N", "T")], "T", ["A"], 2, True)
        row = result["intermediates"][0]
        self.assertEqual(row["node"], "M")
        self.assertEqual(row["bounded_cut_candidates"], [])
        self.assertEqual(row["bypass_paths"], {"A": ["A", "N", "T"]})

    def test_partial_cut_abstains_but_positive_bypass_survives(self):
        edges = [("A", "M"), ("M", "T"), ("B", "M"), ("B", "N"), ("N", "T")]
        row = analyze(edges, "T", ["A", "B"], 2, False)["intermediates"][0]
        self.assertEqual(row["bounded_cut_candidates"], [])
        self.assertEqual(row["unknown_candidates"], ["A"])
        self.assertEqual(row["bypass_paths"], {"B": ["B", "N", "T"]})

    def test_depth_is_part_of_cut_definition_and_cycles_terminate(self):
        edges = [("A", "M"), ("M", "T"), ("A", "B"), ("B", "C"), ("C", "T"), ("C", "A")]
        for depth, expected in [(2, ["A"]), (3, [])]:
            result = analyze(edges, "T", ["A", "T", "missing"], depth, True)
            self.assertEqual(result["intermediates"][0]["bounded_cut_candidates"], expected)
            self.assertEqual(result["unwitnessed"], ["missing"])
            self.assertEqual(result["paths"]["T"], ["T"])

    def test_order_and_duplicate_edges_do_not_change_result(self):
        edges = [("B", "M"), ("M", "T"), ("A", "M")]
        self.assertEqual(analyze(edges, "T", ["A", "B"], 2, True),
                         analyze(list(reversed(edges))+edges, "T", ["B", "A"], 2, True))

    def test_all_three_vertex_directed_graphs(self):
        nodes = ("A", "M", "T")
        possible = [(a, b) for a in nodes for b in nodes if a != b]
        for mask in range(1 << len(possible)):
            edges = [e for i, e in enumerate(possible) if mask & (1 << i)]
            for depth in (0, 1, 2, 3):
                for complete in (False, True):
                    with self.subTest(mask=mask, depth=depth, complete=complete):
                        result = analyze(edges, "T", ["A", "M"], depth, complete)
                        self.assertGreaterEqual(verify(edges, "T", ["A", "M"], result, complete, depth), 2)

    def test_control_file_cannot_change_query_arguments(self):
        fixed = ("zeta23", "lean:RHLinalg.frobSq", 3)
        row = {"source": fixed[0], "target": fixed[1], "depth": fixed[2]}
        validate_control(row, fixed)
        for key, value in (("source", "--catalog"), ("target", "--help"), ("depth", 999999)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_control({**row, key: value}, fixed)

    def test_forward_oracle_rejects_out_of_bounds_depth(self):
        for depth in (-1, 6, True):
            with self.subTest(depth=depth), self.assertRaises(ValueError):
                forward_distance([], "A", "T", depth)

    def test_bounds(self):
        for args in [(6, True), (-1, True), (2, "true")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                analyze([], "T", ["A"], *args)
