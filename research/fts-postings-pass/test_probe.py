"""Real SQLite FTS controls for the fused posting scan."""
import sqlite3
import unittest

from probe import fingerprint


class PostingTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.executescript("""
        CREATE TABLE sources(id TEXT PRIMARY KEY, declaration_hint TEXT, text TEXT);
        CREATE VIRTUAL TABLE sources_fts USING fts5(declaration_hint,text,
            content='sources',content_rowid='rowid',tokenize='unicode61');
        INSERT INTO sources(rowid,id,declaration_hint,text) VALUES
            (20,'β','alpha alpha','snow 雪'),
            (10,'a','β','alpha alpha'),
            (30,NULL,'empty id','unicode café');
        INSERT INTO sources_fts(sources_fts) VALUES('rebuild');
        """)

    def test_exact_order_and_nullable_source_id(self):
        self.assertEqual(fingerprint(self.conn, False), fingerprint(self.conn, True))

    def test_orphan_postings_without_docsize_rejected_minimum_id(self):
        self.conn.execute("INSERT INTO sources_fts(rowid,declaration_hint,text) VALUES (99,'aaa','bad'),(77,'zzz','bad')")
        self.conn.execute("DELETE FROM sources_fts_docsize WHERE id IN (99,77)")
        for mode in (False, True):
            with self.subTest(fused=mode), self.assertRaisesRegex(ValueError, "source row: 77$"):
                fingerprint(self.conn, mode)

    def test_empty_postings(self):
        self.conn.execute("INSERT INTO sources_fts(sources_fts) VALUES('delete-all')")
        self.assertEqual(fingerprint(self.conn, False), fingerprint(self.conn, True))


if __name__ == "__main__":
    unittest.main()
