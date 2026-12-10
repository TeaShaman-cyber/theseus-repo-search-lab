"""Same real SQLite controls for the callback-only invalid branch."""
import sqlite3
import unittest

import test_probe
from callback_probe import callback_fingerprint
from probe import fingerprint


class CallbackTests(test_probe.PostingTests):
    def test_exact_order_and_nullable_source_id(self):
        self.assertEqual(fingerprint(self.conn, False), callback_fingerprint(self.conn))
        with self.assertRaises(sqlite3.OperationalError):
            self.conn.execute("SELECT rs425_record_orphan(1)").fetchone()

    def test_orphan_postings_without_docsize_rejected_minimum_id(self):
        self.conn.execute("INSERT INTO sources_fts(rowid,declaration_hint,text) VALUES (99,'aaa','bad'),(77,'zzz','bad')")
        self.conn.execute("DELETE FROM sources_fts_docsize WHERE id IN (99,77)")
        with self.assertRaisesRegex(ValueError, "source row: 77$"):
            callback_fingerprint(self.conn)
        with self.assertRaises(sqlite3.OperationalError):
            self.conn.execute("SELECT rs425_record_orphan(1)").fetchone()

    def test_empty_postings(self):
        self.conn.execute("INSERT INTO sources_fts(sources_fts) VALUES('delete-all')")
        self.assertEqual(fingerprint(self.conn, False), callback_fingerprint(self.conn))


if __name__ == "__main__":
    unittest.main()
