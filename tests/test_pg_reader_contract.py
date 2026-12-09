"""Shared retrieval seam; real PostgreSQL integration runs in Actions."""
import sqlite3
import unittest

from theseus_repo_search.projection import ProjectionProvenance
from theseus_repo_search.retrieval import search_connection


class SharedLexicalSeamTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.executescript("""
            CREATE TABLE nodes(id TEXT, name TEXT, source_path TEXT,
                source_start_line INTEGER, source_end_line INTEGER,
                source_revision TEXT, module TEXT);
            INSERT INTO nodes VALUES ('lean:Foo.bar','bar','Foo.lean',3,4,'rev','Foo');
            CREATE TABLE sources(id TEXT, source_revision TEXT, source_path TEXT,
                source_start_line INTEGER, source_end_line INTEGER, declaration_hint TEXT, text TEXT);
            INSERT INTO sources VALUES ('s','rev','Foo.lean',3,4,'bar','theorem bar');
        """)
        self.provenance = ProjectionProvenance(
            "theseus.repo-index.v1", "git", "rev", None, True, "source_revision")

    def test_external_ranked_rows_reuse_declaration_binding_and_provenance(self):
        def read(terms, operator, limit):
            self.assertEqual((terms, operator, limit), (["word", "bar"], "AND", 7))
            return [("s", "rev", "Foo.lean", 3, 4, "bar", "theorem bar", -1.25)]

        result = search_connection(self.conn, "word bar", limit=7, mode="evidence",
                                   provenance=self.provenance, lexical_reader=read)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].declaration_id, "lean:Foo.bar")
        self.assertEqual(result[0].source_revision, "rev")
        self.assertEqual(result[0].source_row_id, "s")
        self.assertEqual(result[0].match_mode, "all_terms")
        self.assertEqual(result[0].score, -1.25)

    def test_exact_lookup_precedes_external_lexical_reader(self):
        def no_lexical(*args):
            self.fail("exact hit must not request lexical ranking")
        result = search_connection(self.conn, "Foo.bar", provenance=self.provenance,
                                   lexical_reader=no_lexical)
        self.assertEqual(result[0].declaration_id, "lean:Foo.bar")
        self.assertEqual(result[0].match_mode, "exact")
        self.assertEqual(result[0].text, "theorem bar")
