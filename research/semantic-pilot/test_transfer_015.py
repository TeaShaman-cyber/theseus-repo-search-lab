import unittest
from transfer_015 import page_with_backfill, append_novel, rank_of

class TransferTests(unittest.TestCase):
    def test_equal_display_count_and_prefix(self):
        base=list(range(50))
        self.assertEqual(page_with_backfill(base,[1,5,60,61,60],20,10),
                         list(range(20))+[60,61]+list(range(20,28)))

    def test_short_rosters(self):
        self.assertEqual(page_with_backfill(["a"],["a","b","b"],20,10),["a","b"])
        self.assertEqual(append_novel(["a","b","c"],["c","d","d","e"],1),["a","b","c","d"])

    def test_rank_counts_missing_not_zero(self):
        self.assertEqual(rank_of(["a","b"],"b"),2)
        self.assertIsNone(rank_of(["a","b"],"c"))
