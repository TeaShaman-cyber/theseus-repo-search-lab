import sqlite3
import unittest
from pilot import lexical, fuse, score

class PilotTest(unittest.TestCase):
    def test_strict_and_discovery_differ_on_same_pool(self):
        db=sqlite3.connect(":memory:")
        db.execute("CREATE VIRTUAL TABLE docs USING fts5(path,hint,text)")
        db.executemany("INSERT INTO docs VALUES(?,?,?)",[("p","x","least fixed point"),("p","y","largest fixed point")])
        self.assertEqual(lexical(db,"least fixed","AND"),[0])
        self.assertEqual(set(lexical(db,"least fixed","OR")),{0,1})
        self.assertEqual(lexical(db,"zxq_missing","OR"),[])
    def test_fusion_preserves_shared_evidence(self):
        self.assertEqual(fuse([0,2],[1,2]),[2,0,1])
    def test_rank_is_exact_witness_and_missing_is_zero(self):
        self.assertEqual(score([3,5,7],5),2)
        self.assertIsNone(score([3,5,7],1))

if __name__=="__main__":
    unittest.main()
