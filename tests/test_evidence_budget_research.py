"""Independent controls for the research-only selection objectives."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research/evidence-budget"))
try:
    from repertoire import (
        Metrics,
        dominates,
        exact_frontier,
        select_greedy,
        select_oracle,
    )
finally:
    sys.path.pop(0)


class RepertoireTests(unittest.TestCase):
    def test_objectives_can_disagree_without_one_being_wrong(self):
        # mask, bytes, edges, paths, target entrances
        data = {0: Metrics(10, 0, 0, 0),
                1: Metrics(20, 4, 1, 1),
                2: Metrics(20, 2, 1, 1),
                4: Metrics(20, 2, 1, 1),
                3: Metrics(30, 5, 2, 1),
                5: Metrics(30, 5, 2, 1),
                6: Metrics(24, 3, 2, 2),
                7: Metrics(40, 6, 3, 2)}
        self.assertEqual(select_oracle(data, 24, "edges"), 1)
        self.assertEqual(select_oracle(data, 24, "paths"), 6)
        self.assertEqual(select_oracle(data, 24, "entrances"), 6)
        self.assertEqual(set(exact_frontier(data, 24)), {0, 1, 6})
        self.assertFalse(dominates(data[1], data[6]))

    def test_greedy_is_bounded_and_uses_only_requested_objective(self):
        data = {0: Metrics(10, 0, 0, 0), 1: Metrics(20, 3, 1, 1),
                2: Metrics(14, 1, 1, 1), 3: Metrics(24, 4, 2, 2)}
        for objective in ("edges", "paths", "entrances"):
            selected = select_greedy(data.__getitem__, 2, 20, objective)
            self.assertLessEqual(data[selected].size, 20)
        self.assertEqual(select_greedy(data.__getitem__, 2, 20, "edges"), 1)
        self.assertEqual(select_greedy(data.__getitem__, 2, 20, "paths"), 2)

    def test_dominance_is_strict_and_includes_cost(self):
        a = Metrics(10, 1, 1, 1)
        self.assertFalse(dominates(a, a))
        self.assertTrue(dominates(a, Metrics(11, 1, 1, 1)))
        self.assertFalse(dominates(a, Metrics(9, 0, 0, 0)))
