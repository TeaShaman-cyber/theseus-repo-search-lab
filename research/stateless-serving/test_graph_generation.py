"""Offline data generations share immutable graph blobs, not server builds."""
import gzip
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from graph_bundle import GraphProjectionSet, pack_graphs
from test_graph_bundle import CATALOG, DATA, ITEM

from theseus_repo_search.errors import RepoSearchError


class GraphGenerationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.first = self.root / "first"
        self.second = self.root / "second"
        self.graph = self.root / "fixture.duckdb"
        self.graph.write_bytes(DATA)
        self.other_graph = self.root / "other.duckdb"
        self.other_graph.write_bytes(b"other synthetic graph")
        self.other = replace(ITEM, source_id="second", release_tag="second",
                             artifact_identity="d" * 64, split_projection_sha256="e" * 64)
        self.new_catalog = replace(CATALOG, corpora=(ITEM, self.other))
        with patch("graph_bundle._check_cache",
                   side_effect=lambda _root, item: self.graph if item == ITEM else self.other_graph):
            self.old_manifest = pack_graphs(CATALOG, self.root, self.first)
            self.new_manifest = pack_graphs(self.new_catalog, self.root, self.second)
        self.reads = []

    def open_blob(self, digest):
        self.reads.append(digest)
        return (self.second / (digest + ".gz")).open("rb")

    def test_generation_change_does_not_change_inflight_reader(self):
        old = GraphProjectionSet(CATALOG, self.old_manifest, self.open_blob)
        new = GraphProjectionSet(self.new_catalog, self.new_manifest, self.open_blob)
        self.assertEqual(self.reads, [])
        with old.open_graph(ITEM) as path:
            with new.open_graph(self.other) as new_path:
                self.assertEqual(path.read_bytes(), DATA)
                self.assertEqual(new_path.read_bytes(), b"other synthetic graph")
            with self.assertRaises(RepoSearchError) as error, old.open_graph(self.other):
                self.fail("old generation observed new member")
            self.assertEqual(error.exception.code, "UNAVAILABLE_LOCAL_GRAPH")
        self.assertEqual(len(self.reads), 2)
        self.assertFalse(path.exists())
        self.assertFalse(new_path.exists())

    def test_partial_generation_fails_before_read(self):
        with self.assertRaises(RepoSearchError):
            GraphProjectionSet(self.new_catalog, self.old_manifest, self.open_blob)
        self.assertEqual(self.reads, [])

    def test_corrupted_shared_blob_is_rejected(self):
        new = GraphProjectionSet(self.new_catalog, self.new_manifest, self.open_blob)
        path = self.second / (self.new_manifest["graphs"][self.other.source_id]["sha256"] + ".gz")
        path.write_bytes(gzip.compress(b"not the verified graph", mtime=0))
        with self.assertRaises(RepoSearchError) as error, new.open_graph(self.other):
            self.fail("corrupted blob exposed")
        self.assertEqual(error.exception.code, "BLOCKED_LOCAL_GRAPH_INTEGRITY")

    def test_provider_unavailable_is_not_integrity_or_old_generation_fallback(self):
        def unavailable(_digest):
            raise RepoSearchError("UNAVAILABLE_LOCAL_GRAPH", "fixture unavailable")

        new = GraphProjectionSet(self.new_catalog, self.new_manifest, unavailable)
        with self.assertRaises(RepoSearchError) as error, new.open_graph(self.other):
            self.fail("unavailable blob exposed")
        self.assertEqual(error.exception.code, "UNAVAILABLE_LOCAL_GRAPH")

    def test_manifest_mutation_does_not_change_bound_snapshot(self):
        old = GraphProjectionSet(CATALOG, self.old_manifest, self.open_blob)
        self.old_manifest["graphs"][ITEM.source_id]["sha256"] = "0" * 64
        with old.open_graph(ITEM) as path:
            self.assertEqual(path.read_bytes(), DATA)
