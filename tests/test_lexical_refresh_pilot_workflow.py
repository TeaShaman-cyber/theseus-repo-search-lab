"""Contract for the bounded no-Lean-build refresh qualification."""
import unittest
from pathlib import Path

WORKFLOW = Path(".github/workflows/lentil-lexical-refresh-pilot.yml")


class LexicalRefreshPilotWorkflowTests(unittest.TestCase):
    def test_pilot_is_manual_read_only_and_source_free_in_consumer(self):
        text = WORKFLOW.read_text()
        prepare, consume = text.split("  consume:\n", 1)
        self.assertIn("workflow_dispatch:", prepare)
        self.assertIn("permissions:\n  contents: read", prepare)
        self.assertNotIn("pull_request:", text)
        self.assertNotIn("contents: write", text)
        self.assertIn("needs: prepare", consume)
        self.assertIn("test ! -e _target/source", consume)
        self.assertNotIn("checkout_exact", consume)
        self.assertNotIn("producer_guard.py checkout", consume)
        self.assertNotIn("GH_TOKEN:", consume)
        self.assertNotIn("lake build", text)
        self.assertNotIn("gh release create", text)

    def test_both_jobs_require_exact_identity_and_replay_parity(self):
        text = WORKFLOW.read_text()
        prepare, consume = text.split("  consume:\n", 1)
        self.assertIn("isImmutable", prepare)
        self.assertIn("sha256sum --check", prepare)
        self.assertIn("consume_accepted_release.py", prepare)
        self.assertIn("producer_guard.py verify", prepare)
        self.assertIn("build-source-artifact", prepare)
        for job in (prepare, consume):
            self.assertIn("compare_lexical_refresh.py", job)
            self.assertIn("CANDIDATE_ID", job)
            self.assertIn("replay_queued_intake.py", job)
            self.assertIn("replay_intake_coverage.py", job)
        self.assertIn("cmp", consume)
        self.assertIn("release_authority", consume)

    def test_exact_context_and_coverage_acceptance(self):
        text = WORKFLOW.read_text()
        prepare, consume = text.split("  consume:\n", 1)
        for declaration in (
            "Lentil.IsSafety.iff_bad_prefix",
            "Lentil.safetyClosure",
            "Lentil.safety_liveness_decomposition",
        ):
            self.assertIn(declaration, consume)
        self.assertIn('.status=="FOUND" and (.missing_source|length)==0', consume)
        self.assertIn('.added_bindings==10', prepare)
        self.assertIn('.release_authority=="NONE"', prepare)
        for job, directory in ((prepare, "_out"), (consume, "_consumer")):
            self.assertIn(f"""'.status=="PASS" and .artifact_identity==$identity' {directory}/coverage.json""", job)
            self.assertIn("timeout-minutes: 10", job)
            self.assertIn("retention-days: 7", job)

    def test_independent_runner_emits_canonical_bound_receipt(self):
        prepare, consume = WORKFLOW.read_text().split("  consume:\n", 1)
        self.assertNotIn("write_consumer_receipt.py", prepare)
        self.assertIn("write_consumer_receipt.py", consume)
        self.assertIn('--db _consumer/fresh.sqlite', consume)
        self.assertIn('--workflow-run-id "$GITHUB_RUN_ID"', consume)
        self.assertIn('--workflow-run-attempt "$GITHUB_RUN_ATTEMPT"', consume)
        self.assertIn('--workflow-ref "$GITHUB_WORKFLOW_REF"', consume)
        self.assertIn('--workflow-sha "$GITHUB_WORKFLOW_SHA"', consume)
        self.assertIn('_consumer/consumer-receipt.json', consume)
        for name in ("consumer-receipt", "parity", "coverage", "replay"):
            self.assertIn(f"sha256sum _consumer/{name}.json", consume)
        self.assertIn('release_authority:"NONE"', consume)
