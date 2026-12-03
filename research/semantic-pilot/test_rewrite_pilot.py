import unittest
from rewrite_pilot import cleanup, rewrite, identifier_words

class RewritePilotTest(unittest.TestCase):
    def test_cleanup_keeps_negation(self):
        self.assertEqual(cleanup("A function is not continuous."),"function not continuous")
    def test_generic_synonyms_preserve_original(self):
        words=rewrite("The derivative exists").split()
        self.assertIn("derivative",words)
        self.assertIn("deriv",words)
        self.assertEqual(len(words),len(set(words)))
    def test_identifier_words(self):
        self.assertEqual(identifier_words("OrderHom.map_lfp"),"order hom map lfp")
        self.assertEqual(identifier_words("HasDerivAt"),"has deriv at")
    def test_unknown_terms_not_invented(self):
        self.assertEqual(rewrite("zxq_unique_token"),"zxq_unique_token")
    def test_empty_query(self):
        self.assertEqual(rewrite("the a"),"")
