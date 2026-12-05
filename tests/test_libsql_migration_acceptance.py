import contextlib
import hashlib
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.verify_libsql_migration import compare, main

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
        self.assertEqual(receipt["schema"], "theseus.libsql-migration-witness.v1")
        self.assertEqual(receipt["scope"], "exact logical rows and selected ordered FTS controls")
        self.assertEqual(receipt["release_authority"], "NONE")
        self.assertEqual(receipt["artifact_identity"], PIN)

    def test_wrong_identity_is_rejected(self):
        self.target.execute("UPDATE meta SET value='wrong'")
        with self.assertRaisesRegex(ValueError, "identity"):
            compare(self.source, self.target, PIN, QUERIES)

    def test_wrong_source_identity_is_rejected(self):
        self.source.execute("UPDATE meta SET value='wrong'")
        with self.assertRaisesRegex(ValueError, "identity"):
            compare(self.source, self.target, PIN, QUERIES)

    def test_fts_control_caps_at_twenty_results(self):
        for db in (self.source, self.target):
            db.executemany("INSERT INTO sources VALUES (?, 'b.lean', ?, 'point', 'extra')",
                           [(f"extra{i:02}", i) for i in range(25)])
            db.execute("INSERT INTO sources_fts(sources_fts) VALUES ('rebuild')")
        receipt = compare(self.source, self.target, PIN, ("point",))
        self.assertEqual(receipt["counts"]["sources"], 27)
        self.assertEqual(receipt["hits"], [20])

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

    def test_changed_tokenizer_is_rejected(self):
        self.target.executescript("""
            DROP TABLE sources_fts;
            CREATE VIRTUAL TABLE sources_fts USING fts5(
                declaration_hint, text, content='sources', content_rowid='rowid',
                tokenize='porter');
            INSERT INTO sources_fts(sources_fts) VALUES ('rebuild');
        """)
        with self.assertRaisesRegex(ValueError, "FTS schema"):
            compare(self.source, self.target, PIN, QUERIES)

    def test_added_unique_constraint_is_rejected(self):
        self.target.execute("CREATE UNIQUE INDEX unique_node_name ON nodes(name)")
        with self.assertRaisesRegex(ValueError, "logical schema"):
            compare(self.source, self.target, PIN, QUERIES)

    def test_invalid_pin_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "invalid artifact identity"):
            compare(self.source, self.target, "invalid", QUERIES)

    def test_cli_readonly_snapshots(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / name for name in ("source.sqlite", "target.sqlite")]
            for path, db in zip(paths, (self.source, self.target), strict=True):
                db.commit()
                with contextlib.closing(sqlite3.connect(path)) as snapshot:
                    db.backup(snapshot)
            args = ["verify", *map(str, paths), "--artifact-identity", PIN, "--query", "point"]
            hashes = [hashlib.sha256(path.read_bytes()).hexdigest() for path in paths]
            out = io.StringIO()
            with patch.object(sys, "argv", args), contextlib.redirect_stdout(out):
                main()
            self.assertEqual(json.loads(out.getvalue())["status"], "PASS")
            self.assertEqual([hashlib.sha256(path.read_bytes()).hexdigest() for path in paths], hashes)
            args[2] = args[1]
            with (patch.object(sys, "argv", args), contextlib.redirect_stderr(io.StringIO()),
                  self.assertRaises(SystemExit)):
                main()
