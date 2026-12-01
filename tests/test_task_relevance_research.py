"""Research controls for task-conditioned query reformulation."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "research/task-relevance"), str(ROOT / "research/module-discovery")]
try:
    from task_relevance import formal_query, witness_rank
    from live_replay import context_receipt, validate_search
finally:
    del sys.path[:2]


class TaskRelevanceTests(unittest.TestCase):
    def setUp(self):
        self.vocab = json.loads((ROOT / "research/task-relevance/vocabulary.json").read_text())

    def test_explicit_corpus_conditioned_reformulation(self):
        self.assertEqual(formal_query(self.vocab, "openai-edit-distance", "Levenshtein symmetry"),
                         "cost symm")
        self.assertEqual(formal_query(self.vocab, "openai-edit-distance", "editDistance zero iff equal"),
                         "cost eq zero iff")

    def test_no_rewrite_for_unknown_facet_or_other_domain(self):
        for source, query in (("fixing-the-fixpoint", "Levenshtein symmetry"),
                              ("openai-edit-distance", "matrix symmetry"),
                              ("openai-edit-distance", "not Levenshtein symmetry"),
                              ("openai-edit-distance", "Levenshtein symmetry or triangle inequality"),
                              ("openai-edit-distance", "Levenshtein unknown operation")):
            with self.subTest(source=source, query=query):
                self.assertIsNone(formal_query(self.vocab, source, query))

    def test_witness_rank_counts_only_exact_id_with_source_binding(self):
        hits = [
            {"declaration_id": "lean:wrong", "source_row_id": "row", "source_path": "A.lean", "text_sha256": "a"},
            {"declaration_id": "lean:target", "source_row_id": None, "source_path": "A.lean", "text_sha256": None},
            {"declaration_id": "lean:target", "source_row_id": "row", "source_path": "A.lean", "text_sha256": "b"},
        ]
        self.assertEqual(witness_rank(hits, ["lean:target"]), 3)
        self.assertIsNone(witness_rank(hits[:2], ["lean:target"]))

    def test_unknown_gold_is_not_a_negative_label(self):
        with self.assertRaises(ValueError):
            witness_rank([], [])

    def test_same_id_from_other_corpus_does_not_count(self):
        hit = {"declaration_id": "lean:target", "source_row_id": "row",
               "source_path": "A.lean", "text_sha256": "a", "source_id": "wrong"}
        self.assertEqual(witness_rank([hit, {**hit, "source_id": "c"}],
                                      ["lean:target"], source_id="c"), 2)
        self.assertIsNone(witness_rank([hit], ["lean:target"], source_id="c"))

    def test_partial_live_coverage_cannot_be_scored(self):
        valid = {"catalog_sha256": "c", "searched_corpora": 43,
                 "unavailable_corpora": 0, "status": "FOUND", "hits": []}
        validate_search(valid, "c", 43)
        for key, value in (("catalog_sha256", "wrong"), ("searched_corpora", 42),
                           ("unavailable_corpora", 1), ("status", "DEGRADED")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_search({**valid, key: value}, "c", 43)

    def test_context_must_match_root_text_and_identity(self):
        from hashlib import sha256
        identity = {"catalog_sha256": "c", "artifact_identity": "a",
                    "split_projection_sha256": "p", "source_revision": "r",
                    "source_id": "s", "target_id": "lean:target"}
        hit = {"declaration_id": "lean:target", "text_sha256": sha256(b"root").hexdigest()}
        valid = {**identity, "status": "FOUND", "chunks": [
            {"declaration_id": "lean:target", "text": "root"}],
            "graph_edges": [], "omitted_chunks": []}
        self.assertEqual(context_receipt(valid, identity, hit)["status"], "FOUND")
        for key, value in (("status", "UNKNOWN"), ("artifact_identity", "wrong"),
                           ("source_id", "wrong"), ("target_id", "wrong"),
                           ("chunks", []), ("chunks", [{"declaration_id": "lean:target", "text": "wrong"}])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                context_receipt({**valid, key: value}, identity, hit)
