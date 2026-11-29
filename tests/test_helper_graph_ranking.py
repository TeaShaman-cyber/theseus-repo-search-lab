import unittest
from dataclasses import replace
from pathlib import Path

from theseus_repo_search.accepted_catalog import (
    accepted_catalog_sha256,
    load_accepted_catalog,
)
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.helper_graph_ranking import (
    rank_branches,
    validate_ranking_request,
)


def edge(source, target, *, relation="value_dependency", grade="ELABORATED_VALUE_DEPENDENCY"):
    return {"source_id": "lean:" + source, "target_id": "lean:" + target,
            "relation": relation, "evidence_grade": grade, "producer": "fixture", "depth": 1}


class GraphRankingTests(unittest.TestCase):
    def setUp(self):
        self.catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
        self.item = self.catalog.corpora[0]
        self.candidates = ("lean:C", "lean:B", "lean:A", "lean:D")
        self.graph = {"source_id": self.item.source_id, "artifact_identity": self.item.artifact_identity,
                      "split_projection_sha256": self.item.split_projection_sha256,
                      "catalog_sha256": accepted_catalog_sha256(self.catalog),
                      "query": "reverse_dependencies:lean:T", "status": "FOUND", "found": True,
                      "complete_within_scope": True, "evidence_boundary": "ELABORATED_DEPENDENCY",
                      "source_revision": "fixture", "scope_root_modules": ["Example"],
                      "dependency_boundary": "internal_only",
                      "edges": [edge("B", "T"), edge("A", "T"), edge("C", "B"),
                                edge("B", "C"), edge("C", "T", relation="type_dependency",
                                                    grade="ELABORATED_TYPE_DEPENDENCY")]}

    def rank(self, **changes):
        return rank_branches(self.catalog, self.item.source_id, "lean:T", self.candidates,
                             {**self.graph, **changes}, depth=3, max_edges=20)

    def test_gr01_rejects_stale_and_wrong_target(self):
        for changes in ({"artifact_identity": "0"*64}, {"split_projection_sha256": "0"*64},
                        {"catalog_sha256": "0"*64}, {"query": "reverse_dependencies:lean:Other"},
                        {"source_id": "other"}):
            with self.subTest(changes=changes), self.assertRaises(RepoSearchError):
                self.rank(**changes)
        changed = replace(self.catalog, corpora=self.catalog.corpora[1:])
        with self.assertRaises(RepoSearchError):
            rank_branches(changed, self.item.source_id, "lean:T", self.candidates,
                          self.graph, depth=3, max_edges=20)

    def test_gr01_rejects_invalid_requests(self):
        for target, candidates, depth, budget in (
            ("T", self.candidates, 3, 20), ("lean:T", ("lean:A", "lean:A"), 3, 20),
            ("lean:T", (), 3, 20), ("lean:T", ("lean:",), 3, 20),
            ("lean:T", self.candidates, 6, 20), ("lean:T", self.candidates, 3, 501),
            ("lean:T", tuple(f"lean:N{i}" for i in range(33)), 3, 20)):
            with self.subTest(target=target, candidates=candidates, depth=depth, budget=budget), self.assertRaises(RepoSearchError):
                validate_ranking_request(target, candidates, depth, budget)

    def test_gr02_value_only_cycle_and_deterministic_ties(self):
        result = self.rank()
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual([(r["candidate_id"], r["distance"]) for r in result["ranked"]],
                         [("lean:A", 1), ("lean:B", 1), ("lean:C", 2)])
        self.assertEqual(result["unwitnessed"], ["lean:D"])
        self.assertEqual([e["target_id"] for e in result["ranked"][2]["path"]], ["lean:B", "lean:T"])
        self.assertEqual(result, self.rank(edges=list(reversed(self.graph["edges"]))))
        self.assertEqual(result["distance_kind"], "SHORTEST_WITHIN_BOUNDED_GRAPH")

    def test_gr03_partial_and_preview(self):
        partial = self.rank(status="DEGRADED", complete_within_scope=False)
        self.assertEqual(partial["status"], "DEGRADED")
        self.assertEqual(partial["distance_kind"], "WITNESSED_UPPER_BOUND")
        self.assertEqual(len(partial["ranked"]), 3)
        preview = self.rank(status="DEGRADED", complete_within_scope=False, evidence_boundary="COMPILED_REFERENCE")
        self.assertEqual(preview["status"], "DEGRADED")
        self.assertEqual(preview["ranked"], [])
        self.assertEqual(preview["unwitnessed"], sorted(self.candidates))

    def test_gr01_rejects_malformed_or_inconsistent_graph(self):
        for changes in ({"edges": [edge("A", "T"), {"source_id": "lean:B"}]},
                        {"status": "UNKNOWN"}, {"found": False},
                        {"status": "DEGRADED", "found": False},
                        {"edges": [edge("A", "T")] * 21},
                        {"evidence_boundary": "unrecognized"}):
            with self.subTest(changes=changes), self.assertRaises(RepoSearchError):
                self.rank(**changes)

    def test_gr02_zero_distance_and_depth_bound(self):
        result = rank_branches(self.catalog, self.item.source_id, "lean:T",
                               ("lean:T", "lean:C"), self.graph, depth=0, max_edges=20)
        self.assertEqual(result["ranked"], [{"candidate_id": "lean:T", "distance": 0, "path": []}])
        self.assertEqual(result["unwitnessed"], ["lean:C"])

    def test_gr03_no_witness_is_not_absence(self):
        result = self.rank(edges=[])
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["unwitnessed"], sorted(self.candidates))
        self.assertEqual(result["ranked"], [])
