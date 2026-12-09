"""Portable postings transport must not lose FTS5 positions."""
import sqlite3
import unittest

from theseus_repo_search.pg_postings import extract_postings, tokenize_phrases


class PostingsTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
        CREATE TABLE sources(id TEXT PRIMARY KEY, declaration_hint TEXT, text TEXT);
        CREATE VIRTUAL TABLE sources_fts USING fts5(
            declaration_hint,text,content='sources',content_rowid='rowid',tokenize='unicode61');
        """)
        self.db.executemany("INSERT INTO sources VALUES (?,?,?)", [
            ("a", "foo", "bar " + "ζ " * 403),
            ("b", None, "foo_bar ℂ café"),
            ("c", None, ""),
        ])
        self.db.execute("INSERT INTO sources_fts(sources_fts) VALUES ('rebuild')")

    def test_positions_and_empty_document_are_preserved(self):
        postings, lengths = extract_postings(self.db)
        rows = list(postings)
        self.assertIn(("ζ", 1, 1, tuple(range(1, 404))), rows)
        self.assertIn(("foo", 1, 0, (0,)), rows)
        self.assertIn(("bar", 1, 1, (0,)), rows)
        self.assertEqual(lengths, {1:405, 2:4, 3:0})

    def test_query_tokenization_matches_unicode61_and_repeats(self):
        self.assertEqual(tokenize_phrases(self.db, ["foo_bar", "CAFÉ", "ζ ζ", "!!!"]),
                         [["foo", "bar"], ["cafe"], ["ζ", "ζ"], []])
        self.assertEqual(tokenize_phrases(self.db, ["ℂ"]), [["ℂ"]])


class AcceptedByteTests(unittest.TestCase):
    def test_exact_byte_identity_rejects_modified_file(self):
        import hashlib
        import tempfile
        from pathlib import Path

        from theseus_repo_search.accepted_catalog import AcceptedCorpus
        from theseus_repo_search.pg_postings import verify_exact_split
        from theseus_repo_search.split_turso import split_projection_sha256

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = {}
            for name in ("search.sqlite", "nodes.csv", "edges.csv"):
                data = name.encode()
                (root / name).write_bytes(data)
                files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
            receipt = {"profile": "repo-search-split-v1", "artifact_identity": "a" * 64,
                       "full_projection_fingerprint": "b" * 64,
                       "search_projection_fingerprint": "c" * 64,
                       "nodes": 1, "edges": 0, "sources": 1, "files": files}
            item = AcceptedCorpus("fixture", "tag", "asset", "receipt", "descriptor",
                                  "a" * 64, "d" * 64,
                                  split_projection_sha256=split_projection_sha256(receipt))
            verify_exact_split(item, root, receipt)
            for name in ("search.sqlite-wal", "search.sqlite-shm", "search.sqlite-journal"):
                sidecar = root / name
                sidecar.touch()
                with self.assertRaisesRegex(ValueError, "sidecar"):
                    verify_exact_split(item, root, receipt)
                sidecar.unlink()
            (root / "search.sqlite").write_bytes(b"x" * len(b"search.sqlite"))
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                verify_exact_split(item, root, receipt)


class VerificationReceiptTests(unittest.TestCase):
    def test_old_transcript_is_rejected(self):
        import importlib.util
        import json
        import tempfile
        from pathlib import Path

        path = Path(__file__).resolve().parents[1] / "research/postgres-postings/verify.py"
        spec = importlib.util.spec_from_file_location("pg_verify_fixture", path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "baseline.json").write_text(json.dumps({
                "run_id": "new-run", "controls": [
                    {"terms": ["a"], "op": "OR", "rows": [], "count": 0}
                ],
            }))
            (root / "query.out").write_text(
                'RUN old-run\nCASE 0\n{"count":0,"rows":[]}\nTime: 1 ms\n'
            )
            with self.assertRaisesRegex(ValueError, "run identity"):
                module.verify(root)
