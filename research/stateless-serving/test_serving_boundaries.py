"""Offline witnesses for local preparation and operator prerequisites."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from canary import CASES, prepare
from probe_federation_mcp import main


class ServingBoundaryTests(unittest.TestCase):
    def test_malformed_prepared_receipt_is_rejected(self):
        item = SimpleNamespace(source_id=next(iter(CASES)), artifact_identity='a'*64,
                               split_projection_sha256='b'*64)
        for prepared in ({'split': None, 'directory': 'fixture'},
                         {'split': {}, 'directory': None}):
            with (
                self.subTest(prepared=prepared),
                tempfile.TemporaryDirectory() as tmp,
                patch('canary.load_accepted_catalog', return_value=SimpleNamespace(corpora=[item])),
                patch('canary.prepare_catalog_graph', return_value=prepared),
                self.assertRaisesRegex(ValueError, 'invalid prepared graph receipt'),
            ):
                root = Path(tmp)
                prepare(root, root / 'cache', root / 'out', root / 'duckdb')

    def test_operator_prerequisite_checked_before_loading_or_network(self):
        with (
            patch('probe_federation_mcp.shutil.which', return_value=None),
            patch('probe_federation_mcp.load_accepted_catalog', side_effect=AssertionError('catalog must not be loaded')) as load,
            patch('probe_federation_mcp.group_reader', side_effect=AssertionError('no external reader')),
            patch('probe_federation_mcp.KustoClient', side_effect=AssertionError('no external reader')),
            self.assertRaisesRegex(RuntimeError, 'native DuckDB required'),
        ):
            main()
        load.assert_not_called()
