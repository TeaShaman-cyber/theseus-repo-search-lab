"""Lossless native graph CSV transport for canonical non-null string fields."""
import csv
import shutil
import tempfile
import unittest
from pathlib import Path

from theseus_repo_search.local_graph_cache import _build_graph, _native, _verify_graph


@unittest.skipUnless(shutil.which("duckdb"), "native DuckDB CLI required")
class GraphCSVValueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "graph.duckdb"

    def build(self, nodes, edges):
        for name, rows in (
            ("nodes.csv", [("node_key", "id"), *nodes]),
            ("edges.csv", [("source_key", "target_key", "relation", "evidence_grade", "producer"), *edges]),
        ):
            with (self.root / name).open("w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows(rows)
        _build_graph(self.root, self.db, "duckdb")

    def test_empty_and_literal_null_are_text(self):
        self.build([(1, ""), (2, "lean:NULL"), (3, 'lean:雪,"x"\nβ')],
                   [(1, 2, "", "ELABORATED_VALUE_DEPENDENCY", ""),
                    (2, 3, "value_dependency", "ELABORATED_VALUE_DEPENDENCY", "NULL"),
                    (3, 1, "type_dependency", "ELABORATED_TYPE_DEPENDENCY", '雪,"quote"\nline')])
        _verify_graph(self.root, self.db, "duckdb")

    def test_sql_null_producer_is_not_literal_null(self):
        self.build([(1, "lean:A"), (2, "lean:B")],
                   [(1, 2, "value_dependency", "ELABORATED_VALUE_DEPENDENCY", "NULL")])
        _verify_graph(self.root, self.db, "duckdb")
        _native("duckdb", self.db, "UPDATE compact_edges SET producer=NULL;")
        with self.assertRaises(ValueError):
            _verify_graph(self.root, self.db, "duckdb")

    def test_sql_null_node_is_not_literal_null(self):
        self.build([(1, "NULL")], [])
        _verify_graph(self.root, self.db, "duckdb")
        _native("duckdb", self.db, "UPDATE nodes SET id=NULL;")
        with self.assertRaises(ValueError):
            _verify_graph(self.root, self.db, "duckdb")

    def test_sql_null_relation_is_not_literal_null(self):
        self.build([(1, "lean:A"), (2, "lean:B")],
                   [(1, 2, "NULL", "ELABORATED_VALUE_DEPENDENCY", "fixture")])
        _native("duckdb", self.db, "UPDATE compact_edges SET relation=NULL;")
        with self.assertRaises(ValueError):
            _verify_graph(self.root, self.db, "duckdb")

    def test_sql_null_evidence_grade_is_not_literal_null(self):
        self.build([(1, "lean:A"), (2, "lean:B")],
                   [(1, 2, "value_dependency", "NULL", "fixture")])
        _verify_graph(self.root, self.db, "duckdb")
        _native("duckdb", self.db, "UPDATE compact_edges SET evidence_grade=NULL;")
        with self.assertRaises(ValueError):
            _verify_graph(self.root, self.db, "duckdb")

    def test_sql_null_node_key_is_rejected(self):
        self.build([(1, "lean:A")], [])
        _native("duckdb", self.db, "UPDATE nodes SET node_key=NULL;")
        with self.assertRaises(ValueError):
            _verify_graph(self.root, self.db, "duckdb")

    def test_sql_null_endpoint_key_removes_expected_edge(self):
        self.build([(1, "lean:A"), (2, "lean:B")],
                   [(1, 2, "value_dependency", "ELABORATED_VALUE_DEPENDENCY", "fixture")])
        for column in ("source_key", "target_key"):
            with self.subTest(column=column):
                _native("duckdb", self.db, f"UPDATE compact_edges SET {column}=NULL;")
                with self.assertRaises(ValueError):
                    _verify_graph(self.root, self.db, "duckdb")
                _native("duckdb", self.db, "UPDATE compact_edges SET source_key=1,target_key=2;")
                _verify_graph(self.root, self.db, "duckdb")

    def test_empty_graph(self):
        self.build([], [])
        _verify_graph(self.root, self.db, "duckdb")


if __name__ == "__main__":
    unittest.main()
