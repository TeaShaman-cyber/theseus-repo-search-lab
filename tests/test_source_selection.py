import sqlite3
import unittest

from theseus_repo_search.retrieval import _source_row_for_node


class BoundedConnection:
    """Simulate a transport that cannot deliver a whole large source file."""

    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, parameters=()):
        cursor = self.conn.execute(sql, parameters)
        rows = cursor.fetchall()
        if sum(len(str(value).encode()) for row in rows for value in row) > 4096:
            raise RuntimeError("response too large")
        return Rows(rows)


class Rows:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class SourceSelectionTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE sources (id TEXT PRIMARY KEY, source_commit TEXT, source_path TEXT, source_start_line INTEGER, source_end_line INTEGER, declaration_hint TEXT, text TEXT)")
        self.db.executemany("INSERT INTO sources VALUES (?,?,?,?,?,?,?)", [
            ("target", "rev", "A.lean", 10, 12, "foo", "theorem foo : True := by trivial"),
            *[(str(i), "rev", "A.lean", i, i, "other", "x"*3000) for i in range(20, 200)],
        ])

    def select(self, path="A.lean", line=10, end=12, name="foo", strict=False, qualified=False):
        return _source_row_for_node(BoundedConnection(self.db),
            ("lean:A.foo",name,path,line,end,"rev","A"),
            revision_column="source_commit", require_bound_location=strict,
            allow_qualified_hint=qualified)

    def test_large_file_returns_only_containing_source(self):
        self.assertEqual(self.select()[0],"target")

    def test_ambiguous_containing_rows_fall_back_to_unique_hint(self):
        self.db.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?)",
                        ("overlap","rev","A.lean",9,13,"bar","y"*3000))
        self.assertEqual(self.select()[0],"target")
        self.db.execute("UPDATE sources SET declaration_hint='foo' WHERE id='overlap'")
        self.assertIsNone(self.select())

    def test_missing_line_falls_back_to_hint_and_single_file(self):
        self.assertEqual(self.select(line=None)[0],"target")
        self.db.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?)",
                        ("singleton","rev","B.lean",1,2,"bar","text"))
        self.assertEqual(self.select(path="B.lean",line=50)[0],"singleton")
        self.assertEqual(self.select(path="B.lean",line=None)[0],"singleton")
        self.assertEqual(self.select(path=None)[0],"target")

    def test_strict_binding_keeps_ambiguity_and_qualified_policy(self):
        self.assertEqual(self.select(strict=True)[0],"target")
        self.db.execute("UPDATE sources SET declaration_hint='A.foo' WHERE id='target'")
        self.assertIsNone(self.select(strict=True))
        self.assertEqual(self.select(strict=True,qualified=True)[0],"target")
        self.db.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?)",
                        ("duplicate","rev","A.lean",10,12,"foo","text"))
        self.assertIsNone(self.select(strict=True,qualified=True))

    def test_ambiguity_does_not_transfer_large_unselected_text(self):
        self.db.execute("UPDATE sources SET text=? WHERE id='target'",("a"*5000,))
        self.db.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?)",
                        ("duplicate","rev","A.lean",10,12,"foo","b"*5000))
        self.assertIsNone(self.select(strict=True))
        self.assertIsNone(self.select())
