import hashlib
import unittest
from dataclasses import replace
from pathlib import Path

from theseus_repo_search.lean_axioms_output import extract_exact_axiom_reports
from theseus_repo_search.proof_evidence_sidecar import _axioms_from_exact_report
from theseus_repo_search.research_evidence import (
    AuditObservation,
    Claim,
    Completeness,
    DeclarationPin,
    Disposition,
    Policy,
    Profile,
    ProofSystem,
    Provenance,
    select_declarations,
)


def pin(name, system=ProofSystem.LEAN4):
    return DeclarationPin("a" * 64, "source-revision", name, system, "b" * 64)


def observed(target, axioms=(), *, proof_present=True, checked=True):
    return AuditObservation(target, checked, proof_present, axioms, "c" * 64)


def strict(system=ProofSystem.LEAN4):
    return Policy(system, Profile.STRICT, ("propext",) if system == ProofSystem.LEAN4 else ("ax-1",))


class ResearchEvidenceTests(unittest.TestCase):
    def test_mixed_corpus_selects_individual_declarations_and_counts_unknown(self):
        targets = tuple(pin(x) for x in ("complete", "direct", "transitive", "conditional", "legacy", "statement"))
        complete, direct, transitive, conditional, _legacy, statement = targets
        claims = {
            complete: Claim(Completeness.COMPLETE, Provenance.AI),
            statement: Claim(Completeness.STATEMENT, Provenance.HUMAN),
        }
        observations = {
            complete: observed(complete, ("propext",)),
            direct: observed(direct, ("sorryAx",)),
            transitive: observed(transitive, ("propext", "sorryAx")),
            conditional: observed(conditional, ("PaperLib.privateAxiom",)),
        }
        result = select_declarations(targets, claims, observations, strict())
        self.assertEqual(result.selected, (complete,))
        self.assertEqual(result.decisions[0].claim, claims[complete])
        self.assertEqual(result.decisions[0].observation, observations[complete])
        self.assertEqual(result.counts, {"INCLUDE": 1, "EXCLUDE": 4, "UNKNOWN": 1})
        self.assertEqual(result.decisions[1].reason, "ADMITTED_DEPENDENCY")
        self.assertEqual(result.decisions[2].reason, "ADMITTED_DEPENDENCY")
        self.assertEqual(result.decisions[3].reason, "EXTRA_AXIOM")
        self.assertEqual(result.decisions[4].reason, "MISSING_OBSERVATION")

    def test_conditional_requires_explicit_named_axiom_and_never_admits_sorry(self):
        conditional, unknown, admitted = (pin(x) for x in ("c", "u", "s"))
        p = Policy(ProofSystem.LEAN4, Profile.CONDITIONAL, ("propext",), ("PaperLib.extra", "sorryAx"))
        result = select_declarations(
            (conditional, unknown, admitted), {},
            {conditional: observed(conditional, ("PaperLib.extra",)),
             unknown: observed(unknown, ("PaperLib.other",)),
             admitted: observed(admitted, ("sorryAx",))}, p,
        )
        self.assertEqual(result.selected, (conditional,))
        self.assertEqual(result.decisions[0].reason, "CONDITIONAL_AXIOMS")
        self.assertEqual(result.decisions[1].reason, "EXTRA_AXIOM")
        self.assertEqual(result.decisions[2].reason, "ADMITTED_DEPENDENCY")

    def test_reported_complete_or_empty_axiom_claim_is_not_an_observation(self):
        target = pin("claimed")
        result = select_declarations((target,), {target: Claim(Completeness.COMPLETE, Provenance.AI, reported_checked=True)}, {}, strict())
        self.assertEqual(result.decisions[0].disposition, Disposition.UNKNOWN)

    def test_wrong_observation_identity_never_selects(self):
        target = pin("target")
        for wrong in (
            replace(target, artifact_identity="d" * 64),
            replace(target, source_revision="other"),
            replace(target, declaration="other"),
            replace(target, environment_sha256="d" * 64),
            replace(target, proof_system=ProofSystem.METAMATH),
        ):
            with self.subTest(wrong=wrong):
                result = select_declarations((target,), {}, {target: observed(wrong)}, strict())
                self.assertEqual(result.decisions[0].reason, "OBSERVATION_PIN_MISMATCH")

    def test_incomplete_audit_failed_check_and_missing_proof_are_distinct(self):
        target = pin("target")
        for audit, reason in (
            (observed(target, None), "AXIOM_SCOPE_UNKNOWN"),
            (observed(target, checked=False), "CHECK_FAILED"),
            (observed(target, proof_present=False), "NO_PROOF"),
            (observed(target, proof_present=None), "PROOF_PRESENCE_UNKNOWN"),
        ):
            with self.subTest(reason=reason):
                result = select_declarations((target,), {}, {target: audit}, strict())
                self.assertEqual(result.decisions[0].reason, reason)
                self.assertFalse(result.selected)

    def test_native_verification_uses_its_own_policy_and_local_hypotheses_are_not_global_axioms(self):
        # The observed dependency set for a theorem with an ordinary local hypothesis is empty.
        lean, mm = pin("implication"), pin("mm-thm", ProofSystem.METAMATH)
        result = select_declarations((lean, mm), {}, {lean: observed(lean), mm: observed(mm, ("ax-1",))}, strict())
        self.assertEqual(result.selected, (lean,))
        self.assertEqual(result.decisions[1].reason, "PROOF_SYSTEM_MISMATCH")
        result = select_declarations((mm,), {}, {mm: observed(mm, ("ax-1",))}, strict(ProofSystem.METAMATH))
        self.assertEqual(result.selected, (mm,))

    def test_contradictory_claim_is_not_silently_promoted(self):
        target = pin("conflict")
        result = select_declarations((target,), {target: Claim(Completeness.STATEMENT, Provenance.UNKNOWN)},
                                     {target: observed(target)}, strict())
        self.assertEqual(result.decisions[0].reason, "CLAIM_OBSERVATION_CONFLICT")

    def test_observed_lean_mixed_fixture_replays_selection(self):
        fixture = Path(__file__).parent / "fixtures" / "lean_axioms"
        source = (fixture / "ResearchSelection.lean").read_bytes()
        raw = (fixture / "research-selection-lean-4.28.0.stdout").read_bytes()
        source_pin = "1d9f8e3e0422f6337d0cdc6dfd7ecd3d209aa430c1269609f078c6d68cfdee5c"
        stdout_pin = "704372fab6302e6058c907fdfb84e3a2485051af90cefbfc659e6b7497fce885"
        self.assertEqual(hashlib.sha256(source).hexdigest(), source_pin)
        names = tuple("ResearchSelection." + name for name in
                      ("ordinaryHypothesis", "admitted", "transitive", "conditional"))
        reports = extract_exact_axiom_reports(raw, expected_declarations=names, exit_code=0,
                                             expected_stdout_sha256=stdout_pin)
        # Test fixture identities only; a real accepted artifact/environment and
        # independent execution receipt must be resolved by the downstream caller.
        targets = tuple(pin(name) for name in names)
        observations = {target: observed(target, _axioms_from_exact_report(reports[target.declaration],
                                                                          target.declaration))
                        for target in targets}
        result = select_declarations(targets, {}, observations, strict())
        self.assertEqual(result.selected, (targets[0],))
        self.assertEqual(result.counts, {"INCLUDE": 1, "EXCLUDE": 3, "UNKNOWN": 0})
        conditional = Policy(ProofSystem.LEAN4, Profile.CONDITIONAL, (),
                             ("ResearchSelection.additional",))
        result = select_declarations(targets, {}, observations, conditional)
        self.assertEqual(result.selected, (targets[0], targets[3]))

    def test_duplicate_population_is_rejected(self):
        target = pin("duplicate")
        with self.assertRaises(ValueError):
            select_declarations((target, target), {}, {}, strict())


if __name__ == "__main__":
    unittest.main()
