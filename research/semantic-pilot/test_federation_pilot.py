import unittest
from federation_pilot import Pool

class FederationPilotTest(unittest.TestCase):
    def setUp(self):
        self.rows=[
            dict(source="alpha",id="1",path="a",hint="",text="monotone map"),
            dict(source="zeta",id="2",path="b",hint="",text="monotone LipschitzWith"),
            dict(source="alpha",id="3",path="c",hint="",text="monotone relation"),
        ]
        self.pool=Pool(self.rows)
        self.addCleanup(self.pool.close)
    def test_equal_candidates_rerank_not_raw_shard_score(self):
        r=self.pool.rank("Monotone LipschitzWith",1)
        self.assertEqual(r["baseline"],[0,1])
        self.assertEqual(r["coverage"],[1,0])
        self.assertEqual(r["idf_coverage"],[1,0])
        self.assertEqual(set(r["pooled_restricted"]),set(r["baseline"]))
    def test_rare_term_outranks_common_term_on_tie(self):
        r=self.pool.rank("map LipschitzWith monotone",2)
        self.assertEqual(r["coverage"][0],0)
        self.assertEqual(set(r["idf_coverage"]),set(r["baseline"]))
    def test_empty_and_absent(self):
        for q in ("", "zxq_unknown"):
            self.assertTrue(all(not v for v in self.pool.rank(q,5).values()))
    def test_literal_no_double_count(self):
        self.assertEqual(self.pool.rank("Monotone monotone LipschitzWith",1)["coverage"],[1,0])
