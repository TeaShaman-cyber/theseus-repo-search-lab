import unittest
from dominator_retrieval import dominator_pairs, removal_oracle, separate_page

class DominatorTests(unittest.TestCase):
    def test_chain_and_diamond(self):
        g={"a":{"b","c"},"b":{"d"},"c":{"d"},"d":{"e"},"e":set()}
        self.assertEqual(dominator_pairs("a",g),{("e","d")})
        self.assertEqual(dominator_pairs("a",g),removal_oracle("a",g))
    def test_cycles_and_disconnected(self):
        g={"a":{"b"},"b":{"c","d"},"c":{"a","b","d"},"d":set(),"z":{"d"}}
        self.assertEqual(dominator_pairs("a",g),{("c","b"),("d","b")})
        self.assertEqual(dominator_pairs("a",g),removal_oracle("a",g))
        self.assertEqual(dominator_pairs("d",g),set())
    def test_no_duplicate_pages(self):
        self.assertEqual(separate_page(["a","b","c"],["a","d","b","e"],2),["a","b","d","e"])
