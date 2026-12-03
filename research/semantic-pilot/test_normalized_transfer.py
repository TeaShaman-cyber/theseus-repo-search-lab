import sqlite3
import unittest
from normalized_transfer import build_index, rank, coverage, query_expression

class NormalizedTransferTests(unittest.TestCase):
    def test_split_names_recover_words_not_in_original_tokens(self):
        rows=[(1,"Monotone.comp_monotoneOn","theorem x : True := by trivial"),
              (2,"other","lemma y : True := by trivial")]
        with build_index(rows,False) as raw, build_index(rows,True) as normalized:
            self.assertEqual(rank(raw,"on",5),[])
            self.assertEqual(rank(normalized,"on",5),[1])
            self.assertEqual(rank(normalized,"monotone on",5),[1])

    def test_coverage_preserves_candidate_membership_and_stable_ties(self):
        with build_index([(1,"alphaBeta",""),(2,"alpha",""),(3,"beta","")],True) as db:
            self.assertEqual(coverage(db,[3,2,1],"alpha beta"),[1,3,2])
            self.assertEqual(coverage(db,[3,2,1],""),[3,2,1])

    def test_query_is_literal_not_fts_syntax(self):
        self.assertEqual(query_expression('x OR "y" - x'),'"x" OR "or" OR "y"')
        self.assertEqual(query_expression(""),"")
