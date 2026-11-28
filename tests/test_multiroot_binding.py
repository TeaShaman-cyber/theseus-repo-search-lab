"""Producer/consumer regression for #248."""
import json
import tempfile
from unittest.mock import patch
from scripts import producer_guard
from theseus_repo_search.cli import _verify_raw_depgraph_receipt
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from raw_fixture import raw_depgraph_bytes, receipt_bytes
from types import SimpleNamespace
from theseus_repo_search.artifact import load_artifact, write_artifact
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.model import ArtifactScope, Node, ProducerPin
from theseus_repo_search.sources import _chunks_from_text, bind_node_sources


class MultiRootBindingTests(unittest.TestCase):
    def setUp(self):
        self.path = "proof/maintheorem/CountedRoute/Main.lean"
        self.node = Node.from_lean(
            full_name="CountedRoute.mainTheoremHolds", name="mainTheoremHolds",
            kind="thm", module="CountedRoute.Main", source_commit="a" * 40,
        )
        self.chunks = _chunks_from_text(
            self.path, "namespace CountedRoute\ntheorem mainTheoremHolds : True := by trivial\n",
            source_revision="a" * 40,
        )
        self.paths = {self.node.module: self.path}
        self.producer = ProducerPin("lean-dep-viz", "example/producer", "b" * 40, "c" * 64)
        self.scope = ArtifactScope(("CountedRoute",), "internal_only")
        self.raw = raw_depgraph_bytes([self.node], [])
        self.receipt = json.loads(receipt_bytes(SimpleNamespace(
            source_repo="example/repo", source_commit="a" * 40, source_subdir="eth",
            root_modules=self.scope.root_modules), self.producer, self.raw))
        self.receipt["schema"] = "theseus.raw-depgraph-receipt.v5"
        self.receipt["module_source_paths"] = self.paths

    def bound(self):
        return replace(self.node, source_path=self.path,
                       source_start_line=self.chunks[0].source_start_line,
                       source_end_line=self.chunks[0].source_end_line)

    def write(self, path, receipt=None, node=None, chunks=None):
        return write_artifact(path, nodes=[node or self.bound()], edges=[],
            sources=self.chunks if chunks is None else chunks,
            source_repo="example/repo", source_commit="a" * 40, source_subdir="eth",
            producer=self.producer, scope=self.scope, created_from_authoritative_commit=True,
            authority_receipt=json.dumps(self.receipt if receipt is None else receipt).encode(),
            raw_depgraph=self.raw)

    def test_declaration_in_library_srcdir_retains_real_path(self):
        self.assertIsNone(bind_node_sources([self.node], self.chunks)[0].source_path)
        self.assertEqual(bind_node_sources([self.node], self.chunks, module_source_paths=self.paths)[0], self.bound())

    def test_source_free_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "artifact"
            self.write(p)
            self.assertEqual(load_artifact(p)[1], [self.bound()])

    def test_mapping_must_cover_exact_graph_modules(self):
        for paths in ({}, {"Other": self.path}, {**self.paths, "Extra": "Extra.lean"}):
            with self.subTest(paths=paths), tempfile.TemporaryDirectory() as d:
                with self.assertRaises(RepoSearchError):
                    self.write(Path(d) / "artifact", receipt={**self.receipt, "module_source_paths": paths})

    def test_legacy_receipt_does_not_authorize_non_root_location(self):
        receipt = dict(self.receipt)
        receipt.pop("module_source_paths")
        receipt["schema"] = "theseus.raw-depgraph-receipt.v2"
        with tempfile.TemporaryDirectory() as d, self.assertRaises(RepoSearchError):
            self.write(Path(d) / "artifact", receipt=receipt)

    def test_mapping_rejects_traversal_wrong_suffix_and_missing_source(self):
        for path in ("../CountedRoute/Main.lean", "proof/Other.lean", "other/CountedRoute/Main.lean"):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as d:
                with self.assertRaises(RepoSearchError):
                    self.write(Path(d) / "artifact", receipt={**self.receipt, "module_source_paths": {self.node.module: path}})

    def test_rehashed_node_location_still_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "artifact"
            self.write(p)
            f = p / "nodes.jsonl"
            node = json.loads(f.read_text())
            node["source_path"] = "other/CountedRoute/Main.lean"
            f.write_text(json.dumps(node) + "\n")
            m = p / "manifest.json"
            manifest = json.loads(m.read_text())
            manifest["members"]["nodes"]["sha256"] = sha256(f.read_bytes()).hexdigest()
            m.write_text(json.dumps(manifest))
            with self.assertRaises(RepoSearchError):
                load_artifact(p)


    def test_guard_emits_v5_and_cli_reads_same_map(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root / "eth"
            source.mkdir()
            (source / "lean-toolchain").write_text("leanprover/lean4:v4.33.1\n")
            raw = root / "raw.json"
            receipt = root / "receipt.json"
            def fake_extract(argv, cwd):
                raw.write_bytes(self.raw)
            with patch.object(producer_guard, "verify_checked_out_commit"), \
                 patch.object(producer_guard, "verify_tracked_source_clean"), \
                 patch.object(producer_guard, "run_exact_command", side_effect=fake_extract), \
                 patch.object(producer_guard, "resolve_lake_module_paths", return_value=self.paths):
                producer_guard.run_bound_extraction(
                    ["lake", "env", "lean"], cwd=source, repo_dir=root,
                    expected_commit="a" * 40, raw_depgraph=raw, receipt_path=receipt,
                    source_repo="example/repo", source_subdir="eth",
                    root_modules=self.scope.root_modules,
                    producer_kind=self.producer.kind, producer_tool_repo=self.producer.tool_repo,
                    producer_tool_commit=self.producer.tool_commit,
                    producer_tool_hash=self.producer.tool_hash, lake_module_paths=True,
                )
            value = _verify_raw_depgraph_receipt(
                receipt, raw, source_repo="example/repo", source_commit="a" * 40,
                source_subdir="eth", root_modules=self.scope.root_modules,
                producer_kind=self.producer.kind, producer_tool_repo=self.producer.tool_repo,
                producer_tool_commit=self.producer.tool_commit,
                producer_tool_hash=self.producer.tool_hash,
            )
            self.assertEqual(value, self.paths)
