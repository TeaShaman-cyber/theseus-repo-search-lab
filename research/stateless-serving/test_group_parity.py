"""Offline operator parity checks; external readers are replaced at the boundary."""
import contextlib
import io
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

import probe_turso_group as probe

from theseus_repo_search.multicorpus import (
    MultiCorpusHit,
    MultiCorpusResult,
    UnavailableCorpus,
)


class GroupParityTests(unittest.TestCase):
    def setUp(self):
        hit = MultiCorpusHit("fixture::lean:T", probe.SOURCE, 1, None)
        self.direct = MultiCorpusResult("a" * 64, 1, (), (hit,))
        self.full = replace(self.direct, searched_corpora=2)
        self.enterContext(patch.object(probe, "load_accepted_catalog", return_value=Mock(corpora=(1, 2))))
        self.enterContext(patch.object(probe, "group_reader", return_value=Mock()))
        self.enterContext(patch.object(probe, "TursoHttpClient"))
        self.reference = self.enterContext(patch.object(probe, "search_turso_catalog", return_value=self.direct))
        self.search = self.enterContext(patch.object(probe, "search_reader_catalog"))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_complete_parity(self):
        self.search.side_effect = [self.full, self.direct]
        probe.main()
        self.assertIn("ALL_CATALOG_READS_PASS", self.output.getvalue())

    def test_partial_catalog_is_not_success(self):
        partial = replace(self.full, unavailable_corpora=(
            UnavailableCorpus("missing", "UNAVAILABLE", "fixture"),))
        self.search.side_effect = [partial, self.direct]
        with self.assertRaisesRegex(SystemExit, "PARTIAL_FEDERATION"):
            probe.main()
        self.assertNotIn("ALL_CATALOG_READS_PASS", self.output.getvalue())

    def test_reference_mismatch_is_not_success(self):
        self.search.side_effect = [self.full, replace(self.direct, hits=())]
        with self.assertRaises(AssertionError):
            probe.main()
        self.assertNotIn("ALL_CATALOG_READS_PASS", self.output.getvalue())
