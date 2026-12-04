"""Independent lexical refresh parity contract."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from scripts.compare_lexical_refresh import compare, main, snapshot
from tests.test_replay_ten_proofs_multicolor import write_fixture
from theseus_repo_search.artifact import artifact_identity, load_artifact
from theseus_repo_search.errors import RepoSearchError


class LexicalRefreshTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.old = write_fixture(self.root / "old")
        self.new = write_fixture(self.root / "new", bound=True)
        self.identity = artifact_identity(load_artifact(self.old)[0])

    def test_exact_graph_with_improved_bindings(self):
        result = compare(self.old, self.new, self.identity)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["schema"], "theseus.lexical-refresh-parity.v1")
        self.assertEqual(result["release_authority"], "NONE")
        self.assertEqual(result["added_bindings"], 2)
        self.assertEqual(result["old_bound"], 0)
        self.assertEqual(result["new_bound"], 2)
        self.assertEqual(result["edges"], 1)
        self.assertEqual(result["baseline_identity"], self.identity)
        self.assertNotEqual(result["candidate_identity"], self.identity)

    def test_unchanged_artifact_is_not_an_improvement(self):
        result = compare(self.old, self.old, self.identity)
        self.assertEqual(result["status"], "UNCHANGED")
        self.assertEqual(result["added_bindings"], 0)

    def test_wrong_baseline_and_lost_bindings_rejected(self):
        with self.assertRaisesRegex(ValueError, "baseline identity"):
            compare(self.old, self.new, "0" * 64)
        with self.assertRaisesRegex(ValueError, "lost binding"):
            compare(self.new, self.old, artifact_identity(load_artifact(self.new)[0]))

    def test_graph_change_and_non_authoritative_candidate_rejected(self):
        changed = write_fixture(self.root / "changed", deps=())
        with self.assertRaisesRegex(ValueError, "nonlexical manifest"):
            compare(self.old, changed, self.identity)
        untrusted = write_fixture(self.root / "untrusted", authoritative=False)
        with self.assertRaisesRegex(ValueError, "authoritative"):
            compare(self.old, untrusted, self.identity)

    def test_nonlexical_node_fields_are_independently_compared(self):
        old = snapshot(self.old)
        manifest, nodes, count = snapshot(self.new)
        changed = [replace(nodes[0], kind="changed"), *nodes[1:]]
        with (
            patch("scripts.compare_lexical_refresh.snapshot",
                  side_effect=[old, (manifest, changed, count)]),
            self.assertRaisesRegex(ValueError, "nonlexical node fields"),
        ):
            compare(self.old, self.new, self.identity)

    def test_each_authority_guard_rejects_independently(self):
        manifest, nodes, edges, sources = load_artifact(self.new)
        for changed in (
            replace(manifest, producer=replace(manifest.producer, kind="lexical_only")),
            replace(manifest, authority_receipt_sha256=None),
            replace(manifest, sources_sha256=None),
        ):
            with (
                self.subTest(manifest=changed),
                patch("scripts.compare_lexical_refresh.load_artifact",
                      return_value=(changed, nodes, edges, sources)),
                self.assertRaisesRegex(ValueError, "authoritative"),
            ):
                snapshot(self.new)

    def test_member_tamper_rejected_by_existing_verifier(self):
        with (self.new / "nodes.jsonl").open("a") as stream:
            stream.write("{}\n")
        with self.assertRaises(RepoSearchError):
            compare(self.old, self.new, self.identity)

    def test_cli_reports_exact_bound_identities(self):
        output = io.StringIO()
        with patch("sys.argv", ["compare", "--baseline", str(self.old),
                               "--candidate", str(self.new), "--baseline-identity", self.identity]), redirect_stdout(output):
            main()
        self.assertEqual(json.loads(output.getvalue())["candidate_identity"],
                         artifact_identity(load_artifact(self.new)[0]))
