import sqlite3
import tempfile
import unittest
from pathlib import Path

import test_retrieval

from theseus_repo_search.retrieval import search_connection


class BatchBindingTests(unittest.TestCase):
    def test_multiple_lexical_hits_share_one_node_scan(self):
        with tempfile.TemporaryDirectory() as d:
            db, _ = test_retrieval.RetrievalTests().build_db(Path(d))
            with sqlite3.connect(db) as conn:
                statements = []
                conn.set_trace_callback(statements.append)
                hits = search_connection(conn, "rank moment", limit=20)
                self.assertEqual({h.declaration_id for h in hits}, {
                    "lean:Zeta23.Tiny.lemmaR_tight_two",
                    "lean:Zeta23.Tiny.N0star_lower_moment",
                })
                scans = [s for s in statements if s.startswith("SELECT id,") and "FROM nodes WHERE name " in s]
                self.assertEqual(len(scans), 1, scans)

    def test_exact_lookup_skips_batch(self):
        with tempfile.TemporaryDirectory() as d:
            db, _ = test_retrieval.RetrievalTests().build_db(Path(d))
            with sqlite3.connect(db) as conn:
                statements = []
                conn.set_trace_callback(statements.append)
                hits = search_connection(conn, "lean:Zeta23.Tiny.lemmaR_tight_two")
                self.assertEqual(hits[0].match_mode, "exact")
                self.assertFalse(any("FROM nodes WHERE name IN" in s for s in statements))

    def test_batch_keeps_ambiguity_and_qualified_aliases(self):
        from theseus_repo_search.retrieval import _binding_rows, _declaration_id_for_hit

        with sqlite3.connect(":memory:") as conn:
            conn.execute("CREATE TABLE nodes (id TEXT PRIMARY KEY, name TEXT, source_path TEXT, source_start_line INTEGER, source_end_line INTEGER)")
            conn.executemany("INSERT INTO nodes VALUES (?,?,?,?,?)", [
                ("lean:A.foo", "foo", "A.lean", 1, 3),
                ("lean:B.foo", "foo", "B.lean", 4, 6),
                ("lean:C.bar", "C.bar", "C.lean", 2, 4),
                ("lean:D.foo", "foo", "A.lean", 7, 9),
                ("lean:E.foo", "foo", "A.lean", 7, 9),
                ("lean:F.baz", "baz", None, None, None),
                ("lean:G.quux", "quux", "G.lean", 10, 11),
            ])
            hints = ["foo", "A.foo", "C.bar", "baz", "quux", "absent", "foo"]
            strict = _binding_rows(conn, hints, allow_qualified_hint=True)
            loose = _binding_rows(conn, hints, allow_qualified_hint=False)
            self.assertEqual(len(strict["foo"]), 4)
            self.assertEqual(strict["A.foo"], [("lean:A.foo", "A.lean", 1, 3)])
            self.assertEqual(loose["A.foo"], [])
            self.assertEqual(len(strict["C.bar"]), 1)
            self.assertEqual(strict["absent"], [])
            for hint, path, lo, hi, exact, expected in (
                ("foo", "A.lean", 1, 3, True, "lean:A.foo"),
                ("foo", "A.lean", 7, 9, True, None),
                ("foo", "A.lean", 1, 4, False, "lean:A.foo"),
                ("foo", "B.lean", 1, 2, False, "lean:B.foo"),
                ("foo", "Unknown.lean", 1, 3, False, None),
                ("baz", "Unknown.lean", 1, 3, False, "lean:F.baz"),
                ("baz", "Unknown.lean", 1, 3, True, None),
                ("quux", "G.lean", 9, 12, True, None),
                ("absent", "Unknown.lean", 1, 3, False, None),
            ):
                with self.subTest(hint=hint, path=path, lo=lo, exact=exact):
                    self.assertEqual(_declaration_id_for_hit(strict[hint],
                        source_path=path, source_start_line=lo, source_end_line=hi,
                        require_exact_binding=exact), expected)

    def test_bounded_parameters_and_cross_batch_alias(self):
        from theseus_repo_search.retrieval import _binding_rows

        with sqlite3.connect(":memory:") as conn:
            conn.execute("CREATE TABLE nodes (id TEXT PRIMARY KEY, name TEXT, source_path TEXT, source_start_line INTEGER, source_end_line INTEGER)")
            conn.execute("INSERT INTO nodes VALUES (?,?,?,?,?)",
                         ("lean:A.foo", "foo", "A.lean", 1, 2))
            conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 100)
            hints = ["foo"] + [f"x{i}" for i in range(99)] + ["A.foo", "foo", "quoted'name"]
            result = _binding_rows(conn, hints, allow_qualified_hint=True)
            self.assertEqual(result["foo"], [("lean:A.foo", "A.lean", 1, 2)])
            self.assertEqual(result["A.foo"], result["foo"])
            self.assertEqual(result["quoted'name"], [])
            self.assertEqual(len(result), 102)

    def test_no_hints_requires_no_sql(self):
        from theseus_repo_search.retrieval import _binding_rows

        with sqlite3.connect(":memory:") as conn:
            self.assertEqual(_binding_rows(conn, [], allow_qualified_hint=True), {})

    def test_legacy_qualified_recovery_requires_exact_coordinates(self):
        with tempfile.TemporaryDirectory() as d:
            db, _ = test_retrieval.RetrievalTests().build_db(Path(d))
            target = "lean:Zeta23.Tiny.lemmaR_tight_two"
            with sqlite3.connect(db) as conn:
                conn.execute("UPDATE sources SET declaration_hint=? WHERE declaration_hint=?",
                             (target.removeprefix("lean:"), "lemmaR_tight_two"))
                conn.execute("INSERT INTO sources_fts(sources_fts) VALUES('rebuild')")
                for path, lo, hi, expected in (
                    ("Zeta23/Tiny.lean", 1, 2, target),
                    (None, None, None, None),
                    ("Other.lean", 1, 2, None),
                    ("Zeta23/Tiny.lean", 1, 1, None),
                    ("Zeta23/Tiny.lean", 2, 2, None),
                ):
                    with self.subTest(path=path, lo=lo, hi=hi):
                        conn.execute("UPDATE nodes SET source_path=?,source_start_line=?,source_end_line=? WHERE id=?",
                                     (path, lo, hi, target))
                        statements = []
                        conn.set_trace_callback(statements.append)
                        hits = search_connection(conn, "rank trace tightness", limit=1)
                        conn.set_trace_callback(None)
                        recovery = [sql for sql in statements if sql.startswith("SELECT id,") and " IN (" in sql and "lean:Zeta23.Tiny.lemmaR_tight_two" in sql]
                        self.assertEqual(len(recovery), 1)
                        self.assertIn("WHERE id IN (", recovery[0])
                        self.assertNotIn("name IN (", recovery[0])
                        self.assertEqual(len(hits), 1)
                        self.assertEqual(hits[0].declaration_id, expected)
                        self.assertEqual(hits[0].source_row_id, "src:Zeta23/Tiny.lean:1:2")
