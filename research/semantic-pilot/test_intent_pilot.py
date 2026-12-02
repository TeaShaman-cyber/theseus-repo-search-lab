import unittest
from intent_pilot import route, anchored, gates

class IntentPilotTest(unittest.TestCase):
    def test_explicit_cues(self):
        self.assertEqual(route("Find a dependency of X"),"forward")
        self.assertEqual(route("Find a theorem using X"),"reverse")
        self.assertEqual(route("When is a function using X continuous?"),"rrf")
    def test_only_direct_neighbors_in_rank_order(self):
        self.assertEqual(anchored([4,3,2,1],1,{1:{2,4}}),[4,2])
        self.assertEqual(anchored([4,3,2,1],9,{}),[])
    def test_strict_threshold_and_lexical(self):
        self.assertEqual(gates(.7,.7,[1]),{"cosine":False,"lexical":True,"both":False})
        self.assertEqual(gates(.8,.7,[]),{"cosine":True,"lexical":False,"both":False})
        self.assertEqual(gates(.8,.7,[1]),{"cosine":True,"lexical":True,"both":True})
