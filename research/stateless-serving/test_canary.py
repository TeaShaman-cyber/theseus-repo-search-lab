"""Research gate: no external service, real prepared projections and MCP."""
import tempfile
import unittest
from pathlib import Path

from canary import Bundle


class BoundaryTests(unittest.TestCase):
    def test_missing_manifest_is_not_recovered_at_query_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises((ValueError, FileNotFoundError)):
                Bundle(Path(tmp), Path("/missing/duckdb"))

    def test_unknown_scope_is_not_silently_substituted(self):
        bundle = Bundle.__new__(Bundle)
        bundle.rows = {}
        with self.assertRaises(ValueError):
            bundle.paths("not-accepted")
