"""Qualification evidence must not grant publication authority."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.compare_lexical_refresh import compare
from scripts.verify_lexical_refresh_qualification import verify
from scripts.write_consumer_receipt import build_receipt
from tests.test_consumer_receipt import _producer_config_args
from tests.test_replay_ten_proofs_multicolor import write_fixture
from theseus_repo_search.artifact import artifact_identity, load_artifact
from theseus_repo_search.projection import build_projection
from theseus_repo_search.replay_contract import registered_replay_provenance

HEAD = "a" * 40
REF = "TeaShaman-cyber/theseus-repo-search-lab/.github/workflows/lentil-lexical-refresh-pilot.yml@refs/heads/main"


class QualificationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.old = write_fixture(self.root / "old")
        self.new = write_fixture(self.root / "new", bound=True)
        self.baseline = artifact_identity(load_artifact(self.old)[0])
        manifest = load_artifact(self.new)[0]
        self.candidate = artifact_identity(manifest)
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        self.write("parity", compare(self.old, self.new, self.baseline))
        self.write("replay", {"status": "PASS", "artifact_identity": self.candidate,
                             "provenance": registered_replay_provenance(self.new, manifest)})
        self.write("coverage", {"status": "PASS", "artifact_identity": self.candidate})
        db = self.root / "index.sqlite"
        build_projection(self.new, db)
        receipt = build_receipt(
            artifact=self.new, db=db, replay=self.evidence / "replay.json",
            artifact_name="fixture", repository_head=HEAD, workflow_run_id="123",
            workflow_run_attempt="1", workflow_ref=REF, workflow_sha=HEAD,
            **_producer_config_args(self.root),
        )
        self.write("consumer-receipt", receipt)
        self.qualification = {
            "schema": "theseus.lexical-refresh-qualification.v2", "status": "PASS",
            "baseline_identity": self.baseline, "candidate_identity": self.candidate,
            "repository_head": HEAD, "source_free_replay": True, "release_authority": "NONE",
        }
        self.rebind()

    def write(self, name, value):
        (self.evidence / f"{name}.json").write_text(json.dumps(value))

    def digest(self, name):
        return hashlib.sha256((self.evidence / f"{name}.json").read_bytes()).hexdigest()

    def rebind(self):
        for name in ("consumer-receipt", "parity", "coverage", "replay"):
            self.qualification[name.replace("-", "_") + "_sha256"] = self.digest(name)
        self.write("qualification", self.qualification)
        self.pin = self.digest("qualification")

    def verify(self, **overrides):
        args = {"baseline_identity": self.baseline, "candidate_identity": self.candidate,
                "repository_head": HEAD, "run_id": "123", "run_attempt": "1",
                "qualification_sha256": self.pin}
        return verify(self.old, self.new, self.evidence, **(args | overrides))

    def test_exact_pinned_evidence(self):
        result = self.verify()
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["release_authority"], "NONE")
        self.assertEqual(result["candidate_identity"], self.candidate)

    def test_wrong_external_pins(self):
        for field, value in (("run_id", "124"), ("run_attempt", "2"),
                             ("repository_head", "b"*40), ("qualification_sha256", "0"*64),
                             ("baseline_identity", "0"*64), ("candidate_identity", "0"*64)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.verify(**{field: value})

    def test_member_tampering(self):
        self.write("coverage", {"status": "PASS", "artifact_identity": "0"*64})
        with self.assertRaisesRegex(ValueError, "digest"):
            self.verify()
        self.rebind()
        with self.assertRaisesRegex(ValueError, "coverage"):
            self.verify()

    def test_rebound_false_graph_parity(self):
        payload = compare(self.old, self.new, self.baseline)
        payload["added_bindings"] = 100
        self.write("parity", payload)
        self.rebind()
        with self.assertRaisesRegex(ValueError, "parity"):
            self.verify()

    def test_rebound_consumer_wrong_workflow(self):
        receipt = json.loads((self.evidence / "consumer-receipt.json").read_text())
        receipt["workflow"]["workflow_ref"] = REF.replace("heads/main", "heads/topic")
        self.write("consumer-receipt", receipt)
        self.rebind()
        with self.assertRaisesRegex(ValueError, "workflow"):
            self.verify()

    def test_expansion_requires_explicit_exact_workflow_pin(self):
        ref = REF.replace('lentil-lexical-refresh-pilot.yml', 'lexical-refresh-expansion.yml')
        receipt = json.loads((self.evidence / "consumer-receipt.json").read_text())
        receipt["workflow"]["workflow_ref"] = ref
        self.write("consumer-receipt", receipt)
        self.rebind()
        with self.assertRaisesRegex(ValueError, "workflow"):
            self.verify()
        self.assertEqual(self.verify(expected_workflow_ref=ref)["release_authority"], "NONE")

    def test_unregistered_workflow_rejected_even_when_explicitly_pinned(self):
        ref = REF.replace('lentil-lexical-refresh-pilot.yml', 'arbitrary.yml')
        receipt = json.loads((self.evidence / "consumer-receipt.json").read_text())
        receipt["workflow"]["workflow_ref"] = ref
        self.write("consumer-receipt", receipt)
        self.rebind()
        with self.assertRaisesRegex(ValueError, "workflow"):
            self.verify(expected_workflow_ref=ref)

    def test_qualification_cannot_grant_authority(self):
        self.qualification["release_authority"] = "ACCEPTED"
        self.rebind()
        with self.assertRaises(ValueError):
            self.verify()

    def test_every_evidence_member_requires_original_digest(self):
        for name in ("consumer-receipt", "parity", "coverage", "replay"):
            path = self.evidence / f"{name}.json"
            original = path.read_bytes()
            try:
                path.write_bytes(original + b" ")
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "digest"):
                    self.verify()
            finally:
                path.write_bytes(original)

    def test_consumer_fields_cannot_contradict_qualified_artifact(self):
        path = self.evidence / "consumer-receipt.json"
        original = path.read_bytes()
        for section, key, value in (
            ("artifact", "source_commit", "b"*40),
            ("artifact", "identity", "0"*64),
            ("artifact", "source_repo", "other/repo"),
            ("artifact", "source_subdir", "wrong"),
            ("projection", "artifact_identity", "0"*64),
            ("replay", "artifact_identity", "0"*64),
            ("workflow", "run_id", "999"),
            ("workflow", "repository_head", "b"*40),
            ("workflow", "workflow_sha", "b"*40),
            ("projection", "quick_check", "not ok"),
            ("projection", "db_sha256", "invalid"),
            ("replay", "sha256", "0"*64),
        ):
            receipt = json.loads(original)
            receipt[section][key] = value
            self.write("consumer-receipt", receipt)
            self.rebind()
            with self.subTest(section=section, key=key), self.assertRaises(ValueError):
                self.verify()

    def test_invalid_pin_shapes(self):
        for field, value in (("repository_head", "main"), ("candidate_identity", ""),
                             ("run_id", "0"), ("run_attempt", "x")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.verify(**{field: value})

    def test_strict_json_rejects_nonobject_and_duplicate_keys(self):
        path = self.evidence / "qualification.json"
        for payload, error in ((b"[]", TypeError), (b'{"status":"PASS","status":"FAIL"}', ValueError)):
            path.write_bytes(payload)
            self.pin = self.digest("qualification")
            with self.subTest(payload=payload), self.assertRaises(error):
                self.verify()

    def test_nonpass_reports_and_consumer_schema_rejected(self):
        for name in ("coverage", "replay", "consumer-receipt"):
            path = self.evidence / f"{name}.json"
            original = path.read_bytes()
            changes = (("schema", "wrong"), ("result", "FAIL")) if name == "consumer-receipt" else (("status", "PARTIAL"),)
            for field, value in changes:
                payload = json.loads(original)
                payload[field] = value
                self.write(name, payload)
                self.rebind()
                with self.subTest(name=name, field=field), self.assertRaises(ValueError):
                    self.verify()
            path.write_bytes(original)
            self.rebind()
