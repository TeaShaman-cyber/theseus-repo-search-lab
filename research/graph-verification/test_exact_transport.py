"""Real DuckDB boundary controls for the research verifier."""
import csv
import tempfile
import unittest
from pathlib import Path
from subprocess import CalledProcessError

from probe import verify_combined
from strict_transport import verify_strict

from theseus_repo_search.local_graph_cache import _build_graph, _native, _verify_graph

VIEW = ("CREATE OR REPLACE VIEW edges AS SELECT {source} source_id,b.id target_id,"
        "e.relation,e.evidence_grade,{producer} producer FROM compact_edges e "
        "JOIN nodes a ON a.node_key=e.source_key JOIN nodes b ON b.node_key=e.target_key;")


class ExactTransportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "graph.duckdb"
        names = sorted(["lean:Alpha", 'lean:β,"x"\n雪', "lean:e\u0301", "lean:é"])
        with (self.root / "nodes.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(("node_key", "id"))
            w.writerows(enumerate(names, 1))
        with (self.root / "edges.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(("source_key", "target_key", "relation", "evidence_grade", "producer"))
            w.writerow((1, 2, "value_dependency", "ELABORATED_VALUE_DEPENDENCY", "NULL"))
            w.writerow((3, 4, "type_dependency", "ELABORATED_TYPE_DEPENDENCY", '雪,"quote"\nline'))
        _build_graph(self.root, self.db, "duckdb")

    def change(self, sql):
        _native("duckdb", self.db, sql)

    def rejected(self):
        for full in (False, True):
            with self.subTest(full=full), self.assertRaises((ValueError, CalledProcessError)):
                verify_strict(self.root, self.db, "duckdb", full=full)

    def test_exact_unicode_and_literal_null(self):
        _verify_graph(self.root, self.db, "duckdb")
        for full in (False, True):
            verify_strict(self.root, self.db, "duckdb", full=full)

    def test_case_collation_counterexample(self):
        self.change(VIEW.format(source="CASE WHEN a.node_key=1 THEN upper(a.id) ELSE a.id END COLLATE NOCASE",
                                producer="e.producer"))
        with self.assertRaises(ValueError):
            _verify_graph(self.root, self.db, "duckdb")
        verify_combined(self.root, self.db, True)
        self.rejected()

    def test_null_literal_counterexample(self):
        self.change(VIEW.format(source="a.id", producer="CASE WHEN a.node_key=1 THEN NULL::VARCHAR ELSE e.producer END"))
        _verify_graph(self.root, self.db, "duckdb")
        verify_combined(self.root, self.db, True)
        self.rejected()

    def test_hidden_dangling_row(self):
        self.change("INSERT INTO compact_edges VALUES (-1,2,'value_dependency','ELABORATED_VALUE_DEPENDENCY','extra');")
        _verify_graph(self.root, self.db, "duckdb")
        verify_combined(self.root, self.db, True)
        self.rejected()

    def test_wrong_column_type(self):
        self.change("ALTER TABLE nodes ALTER node_key TYPE VARCHAR;")
        self.rejected()

    def test_hidden_replaced_row_with_same_count(self):
        # Keep the exported serving rows correct but change the underlying table.
        self.change("CREATE TABLE saved AS SELECT * FROM edges; "
                    "UPDATE compact_edges SET source_key=-1 WHERE source_key=1; "
                    "CREATE OR REPLACE VIEW edges AS SELECT * FROM saved;")
        _verify_graph(self.root, self.db, "duckdb")
        verify_strict(self.root, self.db, "duckdb", full=False)
        with self.assertRaises(ValueError):
            verify_strict(self.root, self.db, "duckdb", full=True)


if __name__ == "__main__":
    unittest.main()
