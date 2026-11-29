"""Check declared requirement/test links; behavioral verification is separate."""
import re
import unittest
from pathlib import Path

import test_helper_corpus
import test_helper_routing

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "specs/helper/corpus-awareness"
WITNESSES = {
    "CA-01": ("test_ca01_current_selection",),
    "CA-02": ("test_ca02_unrelated_addition", "test_ca02_removed_or_unknown",
              "test_ca02_changed_pins", "test_ca02_changed_repository"),
    "CA-03": ("test_ca03_order_is_not_drift_or_health", "test_ca03_digests_survive_removal"),
}


ROUTING_WITNESSES = {
    "ER-01": ("test_er01_wrong_digest_and_missing_or_duplicate_selection",
              "test_er01_grouped_member_not_representative", "test_er01_catalog_addition_and_replacement",
              "test_er01_inconsistent_source_or_candidate_binding"),
    "ER-02": ("test_er02_snippet_and_dependencies", "test_er02_exact_path_target",
              "test_er02_missing_and_invalid_inputs", "test_er02_malformed_graph_binding", "test_er02_quoted_lean_id"),
    "ER-03": ("test_er03_decision_is_not_execution", "test_er03_option_shaped_source_and_explicit_identity"),
}


class HelperSpecDContractTests(unittest.TestCase):
    def test_requirements_have_named_discoverable_test_witnesses(self):
        cases = (
            (SPEC, WITNESSES, test_helper_corpus.CorpusAwarenessTests),
            (SPEC.parent / "evidence-routing", ROUTING_WITNESSES, test_helper_routing.RoutingTests),
        )
        for spec, witnesses, test_class in cases:
            for name in ("spec.md", "verify.md"):
                ids = re.findall(r"^### Requirement: ((?:CA|ER)-\d+) ", (spec / name).read_text(), re.MULTILINE)
                self.assertEqual(len(ids), len(set(ids)))
                self.assertEqual(set(ids), set(witnesses))
            discovered = set(unittest.defaultTestLoader.getTestCaseNames(test_class))
            for requirement, tests in witnesses.items():
                with self.subTest(requirement=requirement):
                    self.assertTrue(tests)
                    self.assertLessEqual(set(tests), discovered)
