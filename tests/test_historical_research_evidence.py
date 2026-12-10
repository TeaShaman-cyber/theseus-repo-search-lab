import hashlib
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from tests.test_proof_evidence_sidecar import _prepare
from theseus_repo_search.artifact import load_artifact
from theseus_repo_search.proof_evidence_sidecar import read_bound_axiom_report
from theseus_repo_search.research_evidence import (
    AuditObservation,
    DeclarationPin,
    Disposition,
    Policy,
    Profile,
    ProofSystem,
    select_declarations,
)


class HistoricalEvidenceTests(unittest.TestCase):
    def _fixture(self, root, axioms):
        artifact, sidecar, transcript, identity = _prepare(root, axioms=axioms)
        report = read_bound_axiom_report(
            artifact=artifact, sidecar=sidecar, transcript=transcript,
            expected_sidecar_sha256=hashlib.sha256(sidecar.read_bytes()).hexdigest(),
        )
        self.assertIsNotNone(report)
        target = DeclarationPin(identity, load_artifact(artifact)[0].source_revision,
                                "Zeta23.Tiny.a", ProofSystem.LEAN4, None)
        return target, report

    def test_bound_historical_sorry_excludes_without_claiming_fresh_verification(self):
        with tempfile.TemporaryDirectory() as d:
            target, report = self._fixture(Path(d), ("sorryAx",))
            for profile in Profile:
                policy = Policy(ProofSystem.LEAN4, profile)
                result = select_declarations((target,), {}, {}, policy,
                                             historical_reports={target: report})
                decision = result.decisions[0]
                self.assertEqual(decision.disposition, Disposition.EXCLUDE)
                self.assertEqual(decision.reason, "HISTORICAL_ADMITTED_REPORT")
                self.assertIsNone(decision.observation)
                self.assertEqual(decision.historical_report, report)

    def test_clean_historical_report_never_promotes(self):
        with tempfile.TemporaryDirectory() as d:
            target, report = self._fixture(Path(d), ())
            result = select_declarations((target,), {}, {}, Policy(ProofSystem.LEAN4, Profile.STRICT),
                                         historical_reports={target: report})
            self.assertEqual(result.decisions[0].disposition, Disposition.UNKNOWN)

    def test_wrong_report_pin_never_applies(self):
        with tempfile.TemporaryDirectory() as d:
            target, report = self._fixture(Path(d), ("sorryAx",))
            for wrong in (replace(target, declaration="Other"),
                          replace(target, source_revision="other"),
                          replace(target, artifact_identity="d" * 64)):
                with self.subTest(wrong=wrong):
                    result = select_declarations((wrong,), {}, {}, Policy(ProofSystem.LEAN4, Profile.STRICT),
                                                 historical_reports={wrong: report})
                    self.assertEqual(result.decisions[0].reason, "HISTORICAL_REPORT_PIN_MISMATCH")

    def test_missing_environment_cannot_upgrade_even_with_claimed_observation(self):
        with tempfile.TemporaryDirectory() as d:
            target, _ = self._fixture(Path(d), ())
            audit = AuditObservation(target, True, True, (), "c" * 64)
            result = select_declarations((target,), {}, {target: audit}, Policy(ProofSystem.LEAN4, Profile.STRICT))
            self.assertEqual(result.decisions[0].reason, "ENVIRONMENT_PIN_UNKNOWN")
            self.assertFalse(result.selected)

    def test_conflicting_observation_and_historical_report_require_resolution(self):
        with tempfile.TemporaryDirectory() as d:
            target, report = self._fixture(Path(d), ("sorryAx",))
            target = replace(target, environment_sha256="b" * 64)
            audit = AuditObservation(target, True, True, (), "c" * 64)
            result = select_declarations((target,), {}, {target: audit}, Policy(ProofSystem.LEAN4, Profile.STRICT),
                                         historical_reports={target: report})
            self.assertEqual(result.decisions[0].reason, "HISTORICAL_OBSERVATION_CONFLICT")
            self.assertFalse(result.selected)
