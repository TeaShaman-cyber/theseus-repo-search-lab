import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.package_accepted_artifact import (
    CHECKPOINT_REF,
    build_release_package,
    validate_checkpoint_acceptance,
)
from tests.test_release_package import (
    _accepted_context,
    _write_consumer_receipt,
    _write_replay,
)
from tests.test_replay_ten_proofs_multicolor import DESCRIPTOR, write_fixture
from theseus_repo_search.artifact import artifact_identity, load_artifact
from theseus_repo_search.producer_config import load_lean_git_source

ROOT = Path(__file__).resolve().parents[1]
HEAD = "a" * 40


class CheckpointPackageAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.pins = json.loads((ROOT / "producer/pilots/lentil-recovery.json").read_text())
        self.expected_pins = self.pins.copy()
        self.plan = json.loads((ROOT / self.pins["plan"]).read_text())
        self.acceptance = {
            "repository_head": HEAD,
            "workflow_sha": HEAD,
            "workflow_ref": "TeaShaman-cyber/theseus-repo-search-lab/.github/workflows/lean-native-checkpoint-consumer.yml@refs/heads/main",
        }
        self.blobs = {
            "producer/pilots/lentil-recovery.json": json.dumps(self.pins).encode(),
            self.pins["plan"]: json.dumps(self.plan).encode(),
            ".github/workflows/lean-native-checkpoint-consumer.yml": b"fixture workflow",
        }

    def validate(self):
        def blob(root, commit, path, label):
            self.assertEqual(root, ROOT)
            self.assertEqual(commit, HEAD)
            return self.blobs[path.relative_to(ROOT).as_posix()]

        with patch("scripts.package_accepted_artifact._git_blob", side_effect=blob):
            validate_checkpoint_acceptance(
                self.acceptance, ROOT, "lentil",
                "producer/sources/lentil.json",
                "producer/runners/leandepviz-exact-names.json",
                self.expected_pins["artifact_identity"], self.expected_pins["raw_sha256"],
                self.expected_pins["receipt_sha256"],
            )

    def test_exact_recovery_binding(self):
        self.validate()

    def test_workflow_revision_mismatch_rejected(self):
        self.acceptance["workflow_sha"] = "b" * 40
        with self.assertRaisesRegex(ValueError, "workflow revision"):
            self.validate()

    def test_missing_recovery_binding_rejected(self):
        self.blobs["producer/pilots/lentil-recovery.json"] = b"{}"
        with self.assertRaises(ValueError):
            self.validate()

    def test_different_runner_rejected(self):
        self.plan["runner_config"] = "producer/runner.json"
        self.blobs[self.pins["plan"]] = json.dumps(self.plan).encode()
        with self.assertRaisesRegex(ValueError, "plan binding"):
            self.validate()

    def test_artifact_and_raw_receipt_bindings_are_independent(self):
        for field in ("artifact_identity", "raw_sha256", "receipt_sha256"):
            with self.subTest(field=field):
                self.blobs["producer/pilots/lentil-recovery.json"] = json.dumps(
                    {**self.expected_pins, field: "0" * 64}
                ).encode()
                with self.assertRaisesRegex(ValueError, "artifact binding"):
                    self.validate()

    def test_other_repository_or_branch_is_not_authorized(self):
        for ref in ("other/repo/.github/workflows/lean-native-checkpoint-consumer.yml@refs/heads/main",
                    self.acceptance["workflow_ref"].replace("heads/main", "heads/topic")):
            with self.subTest(ref=ref), self.assertRaisesRegex(ValueError, "workflow revision"):
                self.acceptance["workflow_ref"] = ref
                self.validate()

    def test_invalid_plan_path_rejected(self):
        self.pins["plan"] = "unregistered.json"
        self.blobs["producer/pilots/lentil-recovery.json"] = json.dumps(self.pins).encode()
        with self.assertRaisesRegex(ValueError, "plan path"):
            self.validate()

    def test_package_accepts_pinned_checkpoint_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            artifact = write_fixture(root)
            replay = root / "replay.json"
            _write_replay(replay, artifact)
            repo, descriptor, runner, consumer, original = _accepted_context(
                root, artifact, replay, descriptor_source=DESCRIPTOR,
            )
            source = load_lean_git_source(descriptor)
            plan_path = repo / "producer/pilots/fixture-native.json"
            plan_path.parent.mkdir()
            plan_path.write_text(json.dumps({
                "schema": "theseus.native-shard-plan.v1",
                "source_descriptor": descriptor.relative_to(repo).as_posix(),
                "runner_config": runner.relative_to(repo).as_posix(),
                "groups": [list(source.root_modules)],
            }))
            pins = {**self.expected_pins, "plan": plan_path.relative_to(repo).as_posix(),
                    "producer_head": original,
                    "artifact_identity": artifact_identity(load_artifact(artifact)[0]),
                    "raw_sha256": hashlib.sha256((artifact / "raw-depgraph.json").read_bytes()).hexdigest(),
                    "receipt_sha256": hashlib.sha256((artifact / "authority-receipt.json").read_bytes()).hexdigest()}
            recovery = plan_path.parent / f"{source.source_id}-recovery.json"
            recovery.write_text(json.dumps(pins))
            workflow = repo / ".github/workflows/lean-native-checkpoint-consumer.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text("name: fixture")
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-qm", "checkpoint"], cwd=repo, check=True)
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
            receipt = _write_consumer_receipt(consumer, artifact, replay, head)
            receipt["workflow"]["workflow_ref"] = CHECKPOINT_REF
            consumer.write_text(json.dumps(receipt))
            result = build_release_package(
                artifact=artifact, replay=replay, source_descriptor=descriptor,
                runner_config=runner, consumer_receipt=consumer, repository_root=repo,
                archive=root / "package.tar.gz", receipt=root / "package.json",
            )
            self.assertEqual(result["acceptance"]["workflow_ref"], CHECKPOINT_REF)
            self.assertEqual(result["artifact"]["identity"], pins["artifact_identity"])
