import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from hosted_materialize import ensure_capacity
from materialize import layout_files, statement_timeout
from shard_plan import CAPACITY_BYTES, POINCARE_CAPACITY_BYTES, planned_selection

from theseus_repo_search.accepted_catalog import load_accepted_catalog

ROOT = Path(__file__).resolve().parents[2]
CATALOG = load_accepted_catalog(ROOT / "producer/accepted-corpora.json")
ITEM = next(i for i in CATALOG.corpora if i.source_id == "poincare-proof-endpoints")
OTHER = next(i for i in CATALOG.corpora if i.source_id == "clrs-lean")


class PoincareAdmissionTests(unittest.TestCase):
    def test_exact_poincare_uses_dedicated_shard_and_qualified_layout(self):
        self.assertEqual(planned_selection(ROOT, ITEM.source_id),
                         {"shard_id": "10", "sources": [ITEM.source_id]})
        self.assertEqual(tuple(p.name for p in layout_files(ITEM)),
                         ("schema-compact.sql", "finish-compact.sql"))
        self.assertEqual(tuple(p.name for p in layout_files(OTHER)),
                         ("schema.sql", "finish.sql"))
        self.assertEqual(statement_timeout(OTHER), "90s")
        self.assertEqual(statement_timeout(ITEM), "300s")

    def test_changed_pin_is_not_qualified(self):
        for changed in (replace(ITEM, artifact_identity="a"*64),
                        replace(ITEM, split_projection_sha256="b"*64)):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                layout_files(changed)

    def test_capacity_exception_is_bounded_and_only_for_exact_corpus(self):
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = (8 * 1024**2,)
        self.assertEqual(ensure_capacity(conn, 256102400, ITEM, "10"), 8 * 1024**2)
        with self.assertRaises(ValueError):
            ensure_capacity(conn, 256102400, ITEM, "01")
        with self.assertRaises(ValueError):
            ensure_capacity(conn, 256102401, ITEM, "10")
        conn.execute.return_value.fetchone.return_value = (POINCARE_CAPACITY_BYTES - 875 * 1024**2 + 1,)
        with self.assertRaises(ValueError):
            ensure_capacity(conn, 256102400, ITEM, "10")
        conn.execute.return_value.fetchone.return_value = (CAPACITY_BYTES - 49,)
        with self.assertRaises(ValueError):
            ensure_capacity(conn, 10, OTHER, "02")
