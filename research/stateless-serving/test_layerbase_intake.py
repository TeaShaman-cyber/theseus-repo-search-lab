"""Offline intake contract: no network or credentials."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from layerbase_intake import ingest, verify
from remote_frontier import compact_graph_tables
from test_runtime_federation import ITEM

from theseus_repo_search.errors import RepoSearchError


class IntakeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.nodes = self.root / "nodes.csv"
        self.edges = self.root / "edges.csv"
        self.nodes.write_text("node_key,id\n1,lean:A\n2,lean:B\n")
        self.edges.write_text("source_key,target_key,relation,evidence_grade,producer\n1,2,value_dependency,ELABORATED_DEPENDENCY,lean\n")
        self.files = [self.nodes, self.edges]
        self.names = compact_graph_tables(ITEM)

    def verify_session(self):
        session = MagicMock()
        cursors = [MagicMock(), MagicMock()]
        cursors[0].__enter__.return_value.__iter__.return_value = iter([(1, "lean:A"), (2, "lean:B")])
        cursors[1].__enter__.return_value.__iter__.return_value = iter([(1, 2, "value_dependency", "ELABORATED_DEPENDENCY", "lean")])
        session.fixture_cursors = cursors
        session.cursor.side_effect = cursors
        session.execute.return_value.fetchall.return_value = [(ITEM.artifact_identity, ITEM.split_projection_sha256)]
        return session

    def test_exact_typed_readback(self):
        self.assertEqual(verify(self.verify_session(), ITEM, self.files), (2, 1))

    def test_metadata_mismatch(self):
        session = self.verify_session()
        session.execute.return_value.fetchall.return_value = [("wrong", "wrong")]
        with self.assertRaises(RepoSearchError):
            verify(session, ITEM, self.files)

    def test_missing_extra_or_corrupt_row_rejected(self):
        for rows in ([], [(1, "lean:A"), (2, "wrong")], [(1, "lean:A"), (2, "lean:B"), (3, "extra")]):
            session = self.verify_session()
            session.fixture_cursors[0].__enter__.return_value.__iter__.return_value = iter(rows)
            with self.subTest(rows=rows), self.assertRaises(RepoSearchError):
                verify(session, ITEM, self.files)

    def run_intake(self, inventory, apply=False, fail_verify=False):
        first, second = MagicMock(), MagicMock()
        writer = first.__enter__.return_value
        writer.execute.return_value.fetchall.return_value = inventory
        connect = Mock(side_effect=[first, second])
        with (
            patch("layerbase_intake._check_cache", return_value=self.root / "graph.duckdb"),
            patch("layerbase_intake.export_graph", return_value=self.files),
            patch("layerbase_intake.verify", side_effect=RepoSearchError("BLOCKED_GRAPH_INTEGRITY", "mismatch")
                  if fail_verify else [(2, 1), (2, 1)]) as check,
        ):
            try:
                result = ingest(ITEM, self.root, connect, apply=apply)
            except RepoSearchError as exc:
                result = exc
        return result, writer, connect, first, check

    def test_default_missing_is_not_written(self):
        result, writer, connect, _, check = self.run_intake([])
        self.assertIsInstance(result, RepoSearchError)
        self.assertEqual(writer.execute.call_count, 1)
        self.assertEqual(connect.call_count, 1)
        check.assert_not_called()

    def test_partial_or_view_target_refused_even_on_apply(self):
        for inventory in ([(self.names[0], "BASE TABLE")], [(n, "VIEW") for n in sorted(self.names)]):
            result, writer, _, _, check = self.run_intake(inventory, True)
            self.assertIsInstance(result, RepoSearchError)
            self.assertEqual(writer.execute.call_count, 1)
            check.assert_not_called()

    def test_existing_is_reused_and_verified_without_writes(self):
        result, writer, connect, _, check = self.run_intake([(n, "BASE TABLE") for n in sorted(self.names)], True)
        self.assertEqual(result["status"], "REUSED")
        self.assertEqual(writer.execute.call_count, 1)
        self.assertEqual(connect.call_count, 2)
        self.assertEqual(check.call_count, 2)

    def test_apply_copies_then_verifies_after_commit(self):
        result, writer, connect, first, check = self.run_intake([], True)
        self.assertEqual(result["status"], "CREATED")
        self.assertEqual(writer.execute.call_count, 5)
        self.assertEqual(writer.cursor.call_count, 2)
        self.assertEqual(connect.call_count, 2)
        self.assertEqual(check.call_count, 2)
        first.__exit__.assert_called_once_with(None, None, None)

    def test_precommit_failure_rolls_back_no_second_connection(self):
        result, _, connect, first, _ = self.run_intake([], True, True)
        self.assertIsInstance(result, RepoSearchError)
        self.assertEqual(connect.call_count, 1)
        self.assertIs(first.__exit__.call_args.args[0], RepoSearchError)
