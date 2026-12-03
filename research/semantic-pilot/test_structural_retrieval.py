import unittest
from structural_retrieval import closure, similarity, graph_rank, weights, fuse_rankings

class StructuralRetrievalTests(unittest.TestCase):
    def test_cycles_and_self_excluded(self):
        self.assertEqual(closure("a", {"a":{"b"},"b":{"a","c"}}), {"b","c"})

    def test_direction_and_empty(self):
        self.assertEqual(similarity({"x"},{"x","y"},"containment",{}),1)
        self.assertEqual(similarity({"x","y"},{"x"},"containment",{}),0.5)
        self.assertIsNone(similarity(set(),set(),"closure",{}))

    def test_weighting_counts_documents_not_edges(self):
        w=weights({"a":{"x","y"},"b":{"x"},"c":set()})
        self.assertGreater(w["y"],w["x"])
        self.assertLess(similarity({"x","y"},{"x"},"idf",w),0.5)

    def test_rank_stays_in_artifact_and_no_self(self):
        features={("a","s"):{"x"},("a","p"):{"x"},("b","p"):{"x"},("a","z"):set()}
        self.assertEqual(graph_rank([("a","s")],features,"closure",{}),[("a","p")])

    def test_fusion_preserves_baseline_when_no_graph(self):
        self.assertEqual(fuse_rankings([("a","x"),("a","y")],[]),[("a","x"),("a","y")])
