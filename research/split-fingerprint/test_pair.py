"""Exact dual digest parity with the existing independent fingerprint passes."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pair import fingerprint_pair, verify_pair

from tests import test_projection
from theseus_repo_search import projection, split_projection


class PairTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        test_projection.ProjectionTests().build_artifact(root / "artifact")
        fp = projection.build_projection(root / "artifact", root / "full.sqlite")
        self.root = root / "split"
        self.receipt = split_projection.build_split_projection(root / "full.sqlite", self.root, fp)
        self.fp = fp

    def test_receipt_and_one_context_scan(self):
        with patch.object(projection, "_logical_fingerprint_context",
                          wraps=projection._logical_fingerprint_context) as context:
            self.assertEqual(verify_pair(self.root, self.fp), self.receipt)
            self.assertEqual(context.call_count, 1)

    def test_divergent_edges_and_metadata(self):
        with sqlite3.connect(self.root / "search.sqlite") as conn:
            meta = conn.execute("SELECT key,value FROM meta ORDER BY key").fetchall()
            cases = [([], []), ([("α","β","quote\"","grade","p")], meta), ([], meta)]
            for edges, search_meta in cases:
                with self.subTest(edges=edges, search_meta=search_meta):
                    full_meta = [(k,v) for k,v in meta if k != "projection_profile"]
                    want = (projection._fingerprint_rows(conn, iter(edges), full_meta),
                            projection._fingerprint_rows(conn, (), search_meta))
                    self.assertEqual(fingerprint_pair(conn, iter(edges), full_meta, search_meta), want)

    def test_rehashed_changed_edge_rejected(self):
        import json
        from hashlib import sha256
        p = self.root / "edges.csv"
        p.write_bytes(p.read_bytes().replace(b"value_dependency", b"type_dependency"))
        r = self.receipt
        r["files"]["edges.csv"] = {"bytes": p.stat().st_size, "sha256": sha256(p.read_bytes()).hexdigest()}
        (self.root / "receipt.json").write_text(json.dumps(r))
        with self.assertRaisesRegex(ValueError, "differs from accepted full"):
            verify_pair(self.root, self.fp)

    def test_rehashed_changed_search_index_rejected(self):
        import json
        from hashlib import file_digest
        db = self.root / "search.sqlite"
        with sqlite3.connect(db) as conn:
            conn.execute("DELETE FROM sources_fts")
        with db.open("rb") as f:
            self.receipt["files"]["search.sqlite"] = {
                "bytes": db.stat().st_size, "sha256": file_digest(f, "sha256").hexdigest()
            }
        (self.root / "receipt.json").write_text(json.dumps(self.receipt))
        for verify in (split_projection.verify_split_projection, verify_pair):
            with self.assertRaises(ValueError):
                verify(self.root, self.fp)

    def test_wrong_search_receipt_rejected(self):
        import json
        self.receipt["search_projection_fingerprint"] = "0"*64
        (self.root / "receipt.json").write_text(json.dumps(self.receipt))
        with self.assertRaisesRegex(ValueError, "receipt mismatch"):
            verify_pair(self.root, self.fp)

    def test_wrong_parent_rejected(self):
        with self.assertRaises(ValueError):
            verify_pair(self.root, "0"*64)


if __name__ == "__main__":
    unittest.main()
