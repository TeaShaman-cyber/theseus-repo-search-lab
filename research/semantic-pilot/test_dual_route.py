import unittest
from dual_route import alternate

class DualRouteTests(unittest.TestCase):
    def test_overlap_does_not_consume_display_slots(self):
        self.assertEqual(alternate(["a","b","c"],["a","d","e"],5),["a","d","b","e","c"])
    def test_short_route_backfills_and_cap_is_global(self):
        self.assertEqual(alternate([1],[2,3,4],3),[1,2,3])
        self.assertEqual(alternate([],["x","y"],1),["x"])
        self.assertEqual(alternate([1],[2],0),[])
    def test_same_route_preserves_order(self):
        self.assertEqual(alternate([1,2,3],[1,2,3],3),[1,2,3])
