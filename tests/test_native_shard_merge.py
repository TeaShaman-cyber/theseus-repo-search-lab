import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from theseus_repo_search.model import ProducerPin
from theseus_repo_search.native_shards import merge_native_shard_checkpoints
from theseus_repo_search.raw_receipt import verify_graph_receipt

SOURCE = {"repo": "example/repo", "commit": "a" * 40, "subdir": ""}
PRODUCER = ProducerPin("lean-dep-viz", "example/tool", "b" * 40, "c" * 64)
SCOPE = ("A",)
ROOTS = (("A.One",), ("A.Two",))


class NativeShardMergeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.write(0, ["A.One"], {"A.One": "src/A/One.lean"})
        self.write(1, ["A.One", "A.Two"], {"A.One": "src/A/One.lean", "A.Two": "src/A/Two.lean"})

    def write(self, index, modules, paths, *, source=SOURCE):
        d = self.root / f"shard-{index:03d}"
        d.mkdir(exist_ok=True)
        raw = {"nodes": [{"module": m, "fullName": m + ".x", "name": "x", "kind": "thm"} for m in modules],
               "edges": [{"source": "A.One.x", "target": "A.Two.x", "kind": "value"}] if len(modules) == 2 else []}
        data = json.dumps(raw).encode()
        (d / "raw-depgraph.json").write_bytes(data)
        receipt = {"schema": "theseus.raw-depgraph-receipt.v5", "source": source,
                   "scope": {"root_modules": list(SCOPE)},
                   "producer": {"kind": PRODUCER.kind, "tool_repo": PRODUCER.tool_repo,
                                "tool_commit": PRODUCER.tool_commit, "tool_hash": PRODUCER.tool_hash},
                   "observed": {"lean_toolchain": "leanprover/lean4:v4.32.0-rc1"},
                   "raw_depgraph": {"sha256": sha256(data).hexdigest()}, "module_source_paths": paths}
        (d / "raw-depgraph-receipt.json").write_text(json.dumps(receipt))
        (d / "roots.json").write_text(json.dumps(list(ROOTS[index])))

    def merge(self, *, source=SOURCE):
        return merge_native_shard_checkpoints(self.root, source=source, scope=SCOPE,
                                             producer=PRODUCER, planned_roots=ROOTS)

    def test_merge_keeps_cross_module_edge_and_native_paths(self):
        raw, receipt = self.merge()
        graph = json.loads(raw)
        self.assertEqual(len(graph["nodes"]), 2)
        self.assertEqual(graph["edges"], [{"source": "A.One.x", "target": "A.Two.x", "kind": "value"}])
        checked = verify_graph_receipt(receipt, source=SOURCE, root_modules=SCOPE,
                                      producer=PRODUCER, raw_sha256=sha256(raw).hexdigest())
        self.assertEqual(checked.module_source_paths, {"A.One": "src/A/One.lean", "A.Two": "src/A/Two.lean"})

    def test_subdir_identity_preserved_across_merge(self):
        source = {**SOURCE, "subdir": "lean"}
        self.write(0, ["A.One"], {"A.One": "src/A/One.lean"}, source=source)
        self.write(1, ["A.One", "A.Two"],
                   {"A.One": "src/A/One.lean", "A.Two": "src/A/Two.lean"}, source=source)
        raw, receipt = self.merge(source=source)
        checked = verify_graph_receipt(receipt, source=source, root_modules=SCOPE,
                                       producer=PRODUCER, raw_sha256=sha256(raw).hexdigest())
        self.assertEqual(json.loads(receipt)["source"], source)
        self.assertEqual(checked.module_source_paths["A.One"], "src/A/One.lean")
        with self.assertRaisesRegex(ValueError, "source mismatch"):
            self.merge()
        self.write(1, ["A.One", "A.Two"],
                   {"A.One": "src/A/One.lean", "A.Two": "src/A/Two.lean"})
        with self.assertRaisesRegex(ValueError, "source mismatch"):
            self.merge(source=source)

    def test_missing_checkpoint_never_yields_complete_graph(self):
        (self.root / "shard-001").rename(self.root / "missing")
        with self.assertRaisesRegex(ValueError, "inventory"):
            self.merge()

    def test_wrong_roots_are_not_substitutable(self):
        (self.root / "shard-001/roots.json").write_text('["A.Other"]')
        with self.assertRaisesRegex(ValueError, "roots"):
            self.merge()

    def test_conflicting_native_path_rejected(self):
        self.write(1, ["A.One", "A.Two"], {"A.One": "other/A/One.lean", "A.Two": "src/A/Two.lean"})
        with self.assertRaisesRegex(ValueError, "conflicting"):
            self.merge()

    def test_unbound_module_rejected(self):
        self.write(1, ["A.One", "A.Two"], {"A.One": "src/A/One.lean"})
        with self.assertRaisesRegex(ValueError, "module inventory"):
            self.merge()

    def test_tampered_graph_rejected(self):
        (self.root / "shard-001/raw-depgraph.json").write_text('{"nodes":[],"edges":[]}')
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            self.merge()
