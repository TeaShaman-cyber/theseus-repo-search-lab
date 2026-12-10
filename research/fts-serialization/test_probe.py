"""Verify byte equality, not merely parsed JSON equality."""
import sqlite3
import unittest
from hashlib import sha256

from probe import native_hash

from theseus_repo_search.projection import _canonical_json, _hash_json_rows


class SerializationTests(unittest.TestCase):
    def test_native_scalar_contract(self):
        rows = [(s, s, "text", n) for s in (
            "", "雪", "e\u0301", "é", '"\\/', "\x00\x01\x1f", "\b\t\n\f\r",
            "\u2028\u2029", "😀", None, "NULL",
        ) for n in (0, 1, 2**63-1, None)]
        with sqlite3.connect(":memory:") as conn:
            for row in rows:
                actual = conn.execute("SELECT json_array(?,?,?,?)", row).fetchone()[0]
                self.assertEqual(actual.encode("utf-8"), _canonical_json(row), repr(row))
            expected = sha256(_canonical_json(rows)).hexdigest()
            native = (conn.execute("SELECT json_array(?,?,?,?)", r).fetchone() for r in rows)
            self.assertEqual(native_hash(native), expected)

    def test_batch_boundaries(self):
        rows = [("雪", "term", "text", i) for i in range(4097)]
        for size in (1, 256, 1024, 4096):
            with self.subTest(size=size):
                h = sha256()
                _hash_json_rows(h, iter(rows), batch_size=size)
                self.assertEqual(h.hexdigest(), sha256(_canonical_json(rows)).hexdigest())

    def test_empty(self):
        self.assertEqual(native_hash(iter(())), sha256(b"[]").hexdigest())


if __name__ == "__main__":
    unittest.main()
