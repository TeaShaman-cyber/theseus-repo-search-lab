"""Placement document is reproducible from the verified generation inventory."""
import json
import unittest
from pathlib import Path

from scripts.build_gce_catalog_routes import build

ROOT = Path(__file__).resolve().parents[1]


class GceRouteBuildTests(unittest.TestCase):
    def test_reproduce_routes_and_reject_incomplete_inventory(self):
        expected = json.loads((ROOT / "research/stateless-serving/gce_catalog_routes.json").read_text())
        pins = {row["source_id"]: row["generation_id"] for row in expected["routes"]}
        self.assertEqual(build(ROOT, pins), expected)
        with self.assertRaises(ValueError):
            build(ROOT, {})
