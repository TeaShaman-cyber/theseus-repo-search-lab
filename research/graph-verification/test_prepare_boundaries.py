"""Actual native graph preparation; fault injection only at publication/timeout seams."""
import csv
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from subprocess import TimeoutExpired
from unittest.mock import patch

from controls import get_root
from strict_transport import verify_strict

from theseus_repo_search import local_graph_cache as graph


class PrepareBoundariesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        source = get_root("bignum-memory")
        self.receipt = json.loads((source / "receipt.json").read_text())
        for name in ("nodes.csv", "edges.csv", "search.sqlite", "receipt.json"):
            shutil.copyfile(source / name, self.root / name)

    def prepare(self):
        return graph.prepare_local_graph(Path("unused"), self.root, self.receipt["full_projection_fingerprint"])

    def test_verifier_timeout_no_publication(self):
        with (
            patch.object(graph, "_verify_graph", side_effect=TimeoutExpired(["duckdb"], 180)),
            self.assertRaises(TimeoutExpired),
        ):
            self.prepare()
        self.assertFalse((self.root / "graph.duckdb").exists())
        self.assertFalse(list(self.root.glob(".graph-*")))

    def test_valid_concurrent_winner(self):
        def winner(src, dst):
            shutil.copyfile(src, dst)
            raise FileExistsError(dst)
        with patch.object(graph, "_verify_graph", verify_strict), patch.object(graph.os, "link", winner):
            self.assertEqual(self.prepare()["graph_status"], "REUSED")
        verify_strict(self.root, self.root / "graph.duckdb", "duckdb")
        self.assertFalse(list(self.root.glob(".graph-*")))

    def test_invalid_concurrent_winner_not_overwritten(self):
        winner_bytes = []
        def winner(src, dst):
            shutil.copyfile(src, dst)
            graph._native("duckdb", dst, "DELETE FROM compact_edges WHERE rowid=(SELECT min(rowid) FROM compact_edges); CHECKPOINT;")
            winner_bytes.append(dst.read_bytes())
            raise FileExistsError(dst)
        with (
            patch.object(graph, "_verify_graph", verify_strict),
            patch.object(graph.os, "link", winner),
            self.assertRaises(ValueError),
        ):
            self.prepare()
        self.assertEqual((self.root / "graph.duckdb").read_bytes(), winner_bytes[0])
        self.assertFalse(list(self.root.glob(".graph-*")))


class EmptyStringTests(unittest.TestCase):
    def test_empty_csv_current_builder_loses_value(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db = root / "graph.duckdb"
            for name, rows in (
                ("nodes.csv", [("node_key", "id"), (1, "lean:A"), (2, "lean:B")]),
                ("edges.csv", [("source_key", "target_key", "relation", "evidence_grade", "producer"),
                               (1, 2, "value_dependency", "ELABORATED_VALUE_DEPENDENCY", "")]),
            ):
                with (root / name).open("w", newline="", encoding="utf-8") as f:
                    csv.writer(f).writerows(rows)
            graph._build_graph(root, db, "duckdb")
            for verifier in (graph._verify_graph, verify_strict):
                with self.assertRaises(ValueError):
                    verifier(root, db, "duckdb")
            graph._native("duckdb", db, "UPDATE compact_edges SET producer='';")
            graph._verify_graph(root, db, "duckdb")
            verify_strict(root, db, "duckdb")


if __name__ == "__main__":
    unittest.main()
