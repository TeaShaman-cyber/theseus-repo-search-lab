import unittest
from compact_receipt import pack, unpack

class CompactReceiptTests(unittest.TestCase):
    def fixture(self):
        return {"results":[{"arms":{"raw":{"roster":[["a","b","c"],["d","e","f"]]},
                                   "norm":{"roster":[["a","b","c"]]}}}]}

    def test_lossless_roundtrip(self):
        d=self.fixture()
        p=pack(d)
        self.assertEqual(len(p["row_refs"]),2)
        self.assertEqual(unpack(p),d)
        self.assertEqual(d,self.fixture())

    def test_invalid_ref_fails(self):
        p=pack(self.fixture())
        p["receipt"]["results"][0]["arms"]["raw"]["roster"][0]=-1
        with self.assertRaises(ValueError):
            unpack(p)

    def test_changed_reference_fails_digest(self):
        p=pack(self.fixture())
        p["row_refs"][0][0]="changed"
        with self.assertRaises(ValueError):
            unpack(p)
