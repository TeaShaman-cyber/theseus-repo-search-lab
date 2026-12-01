import json
import tempfile
import unittest
from pathlib import Path

from scripts.native_shard_plan import read_plan
from theseus_repo_search.errors import RepoSearchError


class NativeShardPlanTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "producer/sources").mkdir(parents=True)
        (self.root / "producer/runners").mkdir()
        (self.root / "producer/pilots").mkdir()
        (self.root / "producer/sources/example.json").write_text(json.dumps({
            "schema": "theseus.lean-git-source.v2", "source_id": "example",
            "source_repo": "example/repo", "source_commit": "a"*40, "source_subdir": "",
            "root_modules": ["A"], "build_target": "A", "exclude_source_prefixes": []}))
        (self.root / "producer/runners/example.json").write_text(json.dumps({
            "schema": "theseus.lean-producer-runner.v1", "extractor_repo": "example/tool",
            "extractor_commit": "b"*40, "extractor_main_sha256": "c"*64,
            "elan_version": "v4.2.3", "elan_sha256": "d"*64}))
        self.plan = {"schema": "theseus.native-shard-plan.v1",
                     "source_descriptor": "producer/sources/example.json",
                     "runner_config": "producer/runners/example.json",
                     "groups": [["A.One"], ["A.Two", "A.Three"]]}
        self.path = self.root / "producer/pilots/example.json"

    def read(self):
        self.path.write_text(json.dumps(self.plan))
        return read_plan(self.path, self.root)

    def test_valid_plan_has_one_pilot_and_ordered_remaining_groups(self):
        plan = self.read()
        self.assertEqual(plan.groups, (("A.One",), ("A.Two", "A.Three")))
        self.assertEqual(plan.source.root_modules, ("A",))

    def test_leaf_plan_is_not_a_complete_descriptor_scope(self):
        self.assertFalse(self.read().complete_scope)
        self.plan["groups"] = [["A.One"], ["A"]]
        self.assertTrue(self.read().complete_scope)

    def test_duplicate_empty_or_outside_scope_roots_rejected(self):
        for groups in ([], [[]], [["A.One"], ["A.One"]], [["B.X"]], [["A.X,foo"]], [["A.X\nbar"]]):
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                self.plan["groups"] = groups
                self.read()

    def test_git_project_subdirectory_is_bound_to_checkout(self):
        descriptor = self.root / "producer/sources/example.json"
        value = json.loads(descriptor.read_text())
        value["source_subdir"] = "lean"
        descriptor.write_text(json.dumps(value))
        checkout = self.root / "upstream"
        project = checkout / "lean"
        project.mkdir(parents=True)
        plan = self.read()
        self.assertEqual(plan.source.source_subdir, "lean")
        self.assertEqual(plan.source.resolve_source_root(checkout), project.resolve())

    def test_subdir_escape_is_rejected(self):
        descriptor = self.root / "producer/sources/example.json"
        value = json.loads(descriptor.read_text())
        for subdir in ("../outside", "/tmp/outside"):
            with self.subTest(subdir=subdir), self.assertRaisesRegex(RepoSearchError, "source_subdir"):
                descriptor.write_text(json.dumps({**value, "source_subdir": subdir}))
                self.read()

    def test_archive_authority_remains_unsupported(self):
        descriptor = self.root / "producer/sources/example.json"
        descriptor.write_text(json.dumps({
            "schema": "theseus.lean-archive-source.v1", "source_id": "example",
            "archive_url": "https://example.org/source.zip", "archive_sha256": "a"*64,
            "archive_format": "zip", "source_subdir": "", "root_modules": ["A"],
            "build_target": "A", "exclude_source_prefixes": []}))
        with self.assertRaisesRegex(TypeError, "requires Git source authority"):
            self.read()

    def test_resolved_symlink_subdir_cannot_escape_checkout(self):
        descriptor = self.root / "producer/sources/example.json"
        value = json.loads(descriptor.read_text())
        descriptor.write_text(json.dumps({**value, "source_subdir": "lean"}))
        checkout = self.root / "upstream"
        checkout.mkdir()
        outside = self.root / "outside"
        outside.mkdir()
        (checkout / "lean").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(RepoSearchError, "escapes materialized source"):
            self.read().source.resolve_source_root(checkout)

    def test_configuration_path_cannot_escape_checkout(self):
        self.plan["source_descriptor"] = "../source.json"
        with self.assertRaises(ValueError):
            self.read()
