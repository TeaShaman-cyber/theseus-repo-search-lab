"""One read per metadata snapshot, unchanged graph and identity semantics."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import test_graph

from theseus_repo_search.accepted_catalog import AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.graph import dependencies, traverse_connection
from theseus_repo_search.turso_query import ReadConnection, verify_corpus_connection


class MetadataReadsTests(unittest.TestCase):
    def test_graph_reads_full_metadata_once_and_checks_schema(self):
        with tempfile.TemporaryDirectory() as d:
            db = test_graph.GraphTests().build_db(Path(d))
            expected = dependencies(db, "Zeta23.G.A", depth=2)
            with sqlite3.connect(db) as local:
                client = Mock()
                client.query_rows.side_effect = lambda _h, _t, sql, args=(): local.execute(sql, args).fetchall()
                conn = ReadConnection(client, "fixture.invalid", "read")
                result = traverse_connection(conn, "Zeta23.G.A", depth=2, reverse=False)
                self.assertEqual(result, expected)
                sqls = [c.args[2] for c in client.query_rows.call_args_list]
                self.assertEqual(sqls.count("SELECT key, value FROM meta"), 1)
                self.assertIn("PRAGMA table_info(nodes)", sqls)
                self.assertIn("PRAGMA table_info(sources)", sqls)
                local.execute("ALTER TABLE nodes RENAME COLUMN source_commit TO source_revision")
                with self.assertRaisesRegex(RepoSearchError, "revision columns"):
                    traverse_connection(conn, "Zeta23.G.A", depth=2, reverse=False)

    def test_split_identity_one_read_and_fail_closed(self):
        item = AcceptedCorpus("fixture", "tag", "asset", "receipt", "descriptor",
                              "a"*64, "b"*64, split_projection_sha256="c"*64)
        identity = ("artifact_identity", item.artifact_identity)
        profile = ("projection_profile", "repo-search-split-v1")
        pin = ("split_projection_sha256", item.split_projection_sha256)
        valid = [identity, profile, pin]
        for rows, code in (
            (valid, None),
            ([profile, pin], "TURSO_DATABASE_IDENTITY_MISMATCH"),
            ([("artifact_identity", "wrong"), profile, pin], "TURSO_DATABASE_IDENTITY_MISMATCH"),
            ([identity, identity, profile, pin], "TURSO_DATABASE_IDENTITY_MISMATCH"),
            ([identity, profile], "BLOCKED_PROJECTION_INTEGRITY"),
            ([identity, profile, ("split_projection_sha256", "wrong")], "BLOCKED_PROJECTION_INTEGRITY"),
            ([identity, profile, profile, pin], "BLOCKED_PROJECTION_INTEGRITY"),
            ([identity, profile, pin, ("unexpected", "x")], "BLOCKED_PROJECTION_INTEGRITY"),
        ):
            with self.subTest(rows=rows):
                client = Mock()
                client.query_rows.return_value = rows
                conn = ReadConnection(client, "fixture.invalid", "read")
                if code is None:
                    self.assertIs(verify_corpus_connection(item, conn), conn)
                else:
                    with self.assertRaises(RepoSearchError) as err:
                        verify_corpus_connection(item, conn)
                    self.assertEqual(err.exception.code, code)
                self.assertEqual(client.query_rows.call_count, 1)


if __name__ == "__main__":
    unittest.main()
