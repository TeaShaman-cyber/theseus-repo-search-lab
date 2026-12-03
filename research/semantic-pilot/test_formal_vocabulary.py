import unittest
from formal_vocabulary import concepts, concept_order
from normalized_transfer import build_index

class FormalVocabularyTests(unittest.TestCase):
    def test_phrase_and_word_boundaries(self):
        self.assertIn(("monotone",),concepts("An order-preserving function"))
        self.assertNotIn(("monotone",),concepts("A nonmonotone function"))
        self.assertNotIn(("sup","isup","ssup"),concepts("supersymmetric"))

    def test_synonyms_get_one_vote_and_stable_ties(self):
        with build_index([(1,"sup_iSup_sSup",""),(2,"sup_le",""),(3,"sSup_le","")],True) as db:
            self.assertEqual(concept_order(db,[3,1,2],[("sup","isup","ssup"),("le",)]),[3,2,1])

    def test_unmatched_query_has_no_invented_concepts(self):
        self.assertEqual(concepts("zxq_no_such_014"),[])
