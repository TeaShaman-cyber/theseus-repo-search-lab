"""Preserve dedicated Neon limits while qualifying shared PostgreSQL storage."""
import unittest
from pathlib import Path
from unittest.mock import Mock

from materialize import (
    GenerationValidationError,
    check_compact_size,
    check_shared_size,
    statement_timeout,
)
from shard_plan import POINCARE_CAPACITY_BYTES

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.pg_generation import generation_schema

CATALOG = load_accepted_catalog(Path(__file__).resolve().parents[2] / "producer/accepted-corpora.json")
POINCARE = next(x for x in CATALOG.corpora if x.source_id == "poincare-proof-endpoints")
EULER = next(x for x in CATALOG.corpora if x.source_id == "openai-euler")
SCHEMA = generation_schema("a"*64)
LIMIT = 16*1024**3


class SharedCapacityTests(unittest.TestCase):
    def test_local_import_timeout_preserves_remote_limits(self):
        for item, remote in ((EULER, "90s"), (POINCARE, "300s")):
            with self.subTest(source=item.source_id):
                self.assertEqual(statement_timeout(item), remote)
                self.assertEqual(statement_timeout(item, local_copy=True), "900s")

    def test_existing_dedicated_capacity_unchanged(self):
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = (POINCARE_CAPACITY_BYTES+1,)
        with self.assertRaises(GenerationValidationError):
            check_compact_size(conn, POINCARE)

    def test_shared_database_can_contain_multiple_corpora(self):
        conn = Mock()
        conn.execute.return_value.fetchone.side_effect = [(2*1024**3,), (POINCARE_CAPACITY_BYTES-1,)]
        check_shared_size(conn, POINCARE, SCHEMA, LIMIT)
        query, parameters = conn.execute.call_args.args
        self.assertIn("pg_total_relation_size", query)
        self.assertEqual(parameters, (SCHEMA,))

    def test_shared_guard_rejects_database_or_compact_overflow(self):
        for rows, item in (([(LIMIT+1,)], EULER),
                           ([(1024,), (POINCARE_CAPACITY_BYTES+1,)], POINCARE),
                           ([(1024,), (None,)], POINCARE),
                           ([(1024,), (0,)], POINCARE)):
            conn = Mock()
            conn.execute.return_value.fetchone.side_effect = rows
            with self.subTest(rows=rows), self.assertRaises(GenerationValidationError):
                check_shared_size(conn, item, SCHEMA, LIMIT)

    def test_invalid_budget_rejected_without_sql(self):
        for limit in (True, 0, -1, None):
            conn = Mock()
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                check_shared_size(conn, EULER, SCHEMA, limit)
            conn.execute.assert_not_called()
