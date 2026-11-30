import itertools
import unittest

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.helper_evidence_packet import (
    assemble_packet,
    expand_packet,
    packet_bytes,
)
from theseus_repo_search.helper_evidence_selection import (
    select_evidence,
    validate_selection,
)


class EvidenceSelectionTests(unittest.TestCase):
    def setUp(self):
        identity = {"source_id": "fixture", "artifact_identity": "a"*64,
                    "catalog_sha256": "b"*64, "source_revision": "c"*40, "target_id": "lean:T"}

        def path(*names):
            return [{"source_id": "lean:"+a, "target_id": "lean:"+b, "relation": "value_dependency",
                     "evidence_grade": "ELABORATED_VALUE_DEPENDENCY", "producer": "fixture"}
                    for a, b in itertools.pairwise(names)]

        self.rows = [{"candidate_id": "lean:A", "distance": 1, "path": path("A", "T")},
                     {"candidate_id": "lean:B", "distance": 1, "path": path("B", "T")},
                     {"candidate_id": "lean:C", "distance": 4, "path": path("C", "D", "E", "F", "T")}]
        self.rank = {**identity, "status": "FOUND", "ranked": self.rows, "unwitnessed": ["lean:X"],
                     "complete_within_scope": True}
        self.context = {**identity, "status": "FOUND", "estimated_tokens": 4, "chunks": [{"text": "∀ x, x = x"}],
                        "omitted_chunks": [], "missing_source": []}

    def select(self, objective="edges", algorithm="exact", budget=2500):
        return select_evidence(self.rank, self.context, objective=objective, algorithm=algorithm,
                               source_token_budget=4000, max_bytes=budget)

    def test_es01_bounds(self):
        for objective, algorithm, count in (("semantic", "exact", 2), ("edges", "auto", 2),
                                             ("edges", "exact", 13), ("paths", "greedy", 33)):
            with self.subTest(objective=objective, algorithm=algorithm, count=count), self.assertRaises(RepoSearchError):
                validate_selection(objective, algorithm, count, 4000, 32768)

    def test_es02_partial_whole_paths_and_empty_block(self):
        result = self.select(budget=1600)
        ranking, source = expand_packet(result["packet"])
        self.assertEqual(source, self.context)
        ids = [r["candidate_id"] for r in ranking["ranked"]]
        self.assertEqual(ranking["ranked"], [r for r in self.rows if r["candidate_id"] in ids])
        self.assertEqual(set(ids) | set(result["omitted_candidates"]), {"lean:A", "lean:B", "lean:C"})
        self.assertFalse(set(ids) & set(result["omitted_candidates"]))
        self.assertEqual(ranking["unwitnessed"], ["lean:X"])
        self.assertEqual(ranking["status"], "FOUND")
        self.assertEqual(result["status"], "DEGRADED")
        self.assertEqual(result["selection_status"], "PARTIAL")
        self.assertLessEqual(len(packet_bytes(result)), 1600)
        with self.assertRaises(RepoSearchError):
            self.select(budget=1)

    def test_es02_degraded_retrieval_and_zero_path(self):
        self.rank.update(status="DEGRADED", ranked=[], unwitnessed=["lean:X"])
        result = self.select(budget=32768)
        self.assertEqual(result["status"], "DEGRADED")
        self.assertEqual(result["selection_status"], "COMPLETE")
        self.assertEqual(expand_packet(result["packet"]), (self.rank, self.context))

    def test_es03_exact_independent_enumeration(self):
        # Independently construct every feasible envelope, including its own metadata.
        for objective in ("edges", "paths", "entrances"):
            for budget in (1800, 2200, 2700, 32768):
                choices = []
                for mask in range(8):
                    rows = [r for i, r in enumerate(self.rows) if mask & (1 << i)]
                    omitted = [r["candidate_id"] for r in self.rows if r not in rows]
                    packet = assemble_packet({**self.rank, "ranked": rows}, self.context,
                                             source_token_budget=4000, max_bytes=262144)
                    metrics = {"edges": len({packet_bytes(e) for r in rows for e in r["path"]}),
                               "paths": len(rows), "entrances": len({packet_bytes(r["path"][-1]) for r in rows})}
                    envelope = {"schema": "theseus.repo-search.evidence-selection.v1",
                                "status": "DEGRADED" if omitted else "FOUND",
                                "selection_status": "PARTIAL" if omitted else "COMPLETE",
                                "objective": objective, "algorithm": "exact", "max_bytes": budget,
                                "optimality": "EXACT_WITNESSED_SUBSETS", "metrics": metrics,
                                "omitted_candidates": omitted, "packet": packet}
                    size = len(packet_bytes(envelope))
                    if size <= budget:
                        choices.append(((metrics[objective], -size, -mask), envelope))
                with self.subTest(objective=objective, budget=budget):
                    if not choices:
                        with self.assertRaises(RepoSearchError):
                            self.select(objective, budget=budget)
                    else:
                        self.assertEqual(self.select(objective, budget=budget), max(choices, key=lambda x: x[0])[1])

    def test_es03_objectives_choose_different_paths(self):
        edges = self.select("edges", budget=1600)
        paths = self.select("paths", budget=1600)
        self.assertEqual(edges["metrics"], {"edges": 4, "paths": 1, "entrances": 1})
        self.assertEqual(paths["metrics"], {"edges": 2, "paths": 2, "entrances": 2})

    def test_es03_greedy_explicit_and_deterministic(self):
        for objective in ("edges", "paths", "entrances"):
            result = self.select(objective, "greedy", 2500)
            self.assertEqual(result, self.select(objective, "greedy", 2500))
            self.assertEqual(result["optimality"], "NOT_GUARANTEED")
            self.assertLessEqual(len(packet_bytes(result)), 2500)
            self.assertEqual(result["objective"], objective)
