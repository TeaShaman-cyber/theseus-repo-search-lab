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

    def test_seeded_random_graphs_against_removal_oracle(self):
        import random
        rng = random.Random(263013)
        for n in range(1, 13):
            for trial in range(50):
                adj = {i: {j for j in range(n) if rng.random() < 0.25}
                       for i in range(n)}
                root = rng.randrange(n)
                with self.subTest(n=n, trial=trial):
                    self.assertEqual(dominator_pairs(root, adj), removal_oracle(root, adj))

    def test_append_keeps_first_twenty_and_avoids_duplicates(self):
        from dominator_retrieval import append_page
        base = list(range(100))
        self.assertEqual(append_page(base, list(range(15,35))), list(range(30)))
        self.assertEqual(append_page(base, [0,20,20,21]), list(range(22)))
