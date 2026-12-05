import sqlite3
import unittest

from scripts.verify_libsql_migration import compare

PIN = "a" * 64
QUERIES = ("point", "fixed OR point", "missing")

def fixture():
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE nodes(id TEXT PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE sources(id TEXT PRIMARY KEY, source_path TEXT,
            source_start_line INTEGER, text TEXT, declaration_hint TEXT);
        CREATE VIRTUAL TABLE sources_fts USING fts5(
            declaration_hint, text, content='sources', content_rowid='rowid',
            tokenize='unicode61');
        INSERT INTO nodes VALUES ('n1','one');
        INSERT INTO sources VALUES ('s1','a.lean',1,'fixed point','one'),
            ('s2','a.lean',2,'point point','two');
        INSERT INTO sources_fts(sources_fts) VALUES ('rebuild');
    """)
    db.execute("INSERT INTO meta VALUES ('artifact_identity',?)", (PIN,))
    return db

class MigrationAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.source, self.target = fixture(), fixture()
        self.addCleanup(self.source.close)
        self.addCleanup(self.target.close)

    def test_equal_logical_content_and_search_pass(self):
        receipt = compare(self.source, self.target, PIN, QUERIES)
        self.assertEqual(receipt["status"], "PASS")
        self.assertEqual(receipt["counts"], {"meta": 1, "nodes": 1, "sources": 2})
        self.assertEqual(receipt["hits"], [2, 2, 0])

    def test_wrong_identity_is_rejected(self):
        self.target.execute("UPDATE meta SET value='wrong'")
        with self.assertRaisesRegex(ValueError, "identity"):
            compare(self.source, self.target, PIN, QUERIES)

    def test_same_count_changed_text_is_rejected(self):
        self.target.execute("UPDATE sources SET text='corrupted' WHERE id='s2'")
        with self.assertRaisesRegex(ValueError, "sources"):
            compare(self.source, self.target, PIN, QUERIES)

    def test_missing_fts_postings_are_rejected(self):
        self.target.execute("INSERT INTO sources_fts(sources_fts) VALUES ('delete-all')")
        with self.assertRaisesRegex(ValueError, "FTS"):
            compare(self.source, self.target, PIN, QUERIES)

    def test_empty_controls_are_not_evidence(self):
        with self.assertRaisesRegex(ValueError, "positive"):
            compare(self.source, self.target, PIN, ("missing",))

    def test_missing_target_tables_are_not_pass(self):
        self.target.execute("DROP TABLE nodes")
        with self.assertRaisesRegex(ValueError, "nodes schema"):
            compare(self.source, self.target, PIN, QUERIES)
