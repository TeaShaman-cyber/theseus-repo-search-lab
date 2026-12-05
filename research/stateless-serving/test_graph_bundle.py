"""Immutable prepared graph bundle: no recovery, no arbitrary path."""
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from graph_bundle import GraphBundle, pack_graphs

from theseus_repo_search.accepted_catalog import (
    AcceptedCatalog,
    AcceptedCorpus,
)
from theseus_repo_search.errors import RepoSearchError

ITEM = AcceptedCorpus("sample", "tag", "asset", "receipt", "descriptor",
                      "a"*64, "b"*64, split_projection_sha256="c"*64)
CATALOG = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1","owner/repo",(ITEM,))
DATA=b"synthetic graph bytes"


class GraphBundleTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        graph=self.root/"fixture.duckdb"
        graph.write_bytes(DATA)
        self.out=self.root/"bundle"
        with patch("graph_bundle._check_cache",return_value=graph):
            pack_graphs(CATALOG,self.root,self.out)
        self.manifest=self.out/"manifest.json"

    def test_roundtrip_and_cleanup(self):
        bundle=GraphBundle(CATALOG,self.out)
        with bundle.open_graph(ITEM) as path:
            self.assertEqual(path.read_bytes(),DATA)
        self.assertFalse(path.exists())

    def test_changed_pin_rejected_before_io(self):
        row=json.loads(self.manifest.read_text())
        row["graphs"][ITEM.source_id]["split_projection_sha256"]="d"*64
        self.manifest.write_text(json.dumps(row))
        with self.assertRaises(RepoSearchError):
            GraphBundle(CATALOG,self.out)

    def test_corrupted_payload_fails_closed(self):
        bundle=GraphBundle(CATALOG,self.out)
        file=next(self.out.glob("*.gz"))
        file.write_bytes(gzip.compress(b"different graph",mtime=0))
        with self.assertRaises(RepoSearchError), bundle.open_graph(ITEM):
            self.fail("corrupted graph was exposed")

    def test_oversized_unpacked_graph_fails_closed(self):
        bundle=GraphBundle(CATALOG,self.out)
        file=next(self.out.glob("*.gz"))
        file.write_bytes(gzip.compress(DATA+b"extra",mtime=0))
        with self.assertRaises(RepoSearchError), bundle.open_graph(ITEM):
            self.fail("oversized graph was exposed")

    def test_unknown_item_does_not_fall_back(self):
        other=AcceptedCorpus("other","tag","asset","receipt","descriptor","a"*64,"b"*64,
                             split_projection_sha256="c"*64)
        with (
            self.assertRaises(RepoSearchError),
            GraphBundle(CATALOG, self.out).open_graph(other),
        ):
            self.fail("unknown graph was exposed")

    def test_empty_graph_cannot_be_packed(self):
        graph = self.root / "empty.duckdb"
        graph.touch()
        with (
            patch("graph_bundle._check_cache", return_value=graph),
            self.assertRaisesRegex(ValueError, "size bound"),
        ):
            pack_graphs(CATALOG, self.root, self.root / "empty-bundle")

    def test_manifest_catalog_mismatch_is_blocked(self):
        row = json.loads(self.manifest.read_text())
        row["catalog_sha256"] = "0" * 64
        self.manifest.write_text(json.dumps(row))
        with self.assertRaises(RepoSearchError) as caught:
            GraphBundle(CATALOG, self.out)
        self.assertEqual(caught.exception.code, "BLOCKED_LOCAL_GRAPH_INTEGRITY")

    def test_invalid_manifest_receipt_fields_are_blocked(self):
        original = self.manifest.read_text()
        for field, value in (
            ("artifact_identity", "0" * 64), ("sha256", None),
            ("sha256", "a"), ("sha256", "z" * 64),
            ("bytes", True), ("bytes", 0), ("bytes", 16777217),
        ):
            with self.subTest(field=field, value=value):
                row = json.loads(original)
                row["graphs"][ITEM.source_id][field] = value
                self.manifest.write_text(json.dumps(row))
                with self.assertRaises(RepoSearchError) as caught:
                    GraphBundle(CATALOG, self.out)
                self.assertEqual(caught.exception.code, "BLOCKED_LOCAL_GRAPH_INTEGRITY")
