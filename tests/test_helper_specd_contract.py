"""Check declared requirement/test links; behavioral verification is separate."""
import re
import unittest
from pathlib import Path

import test_helper_corpus

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "specs/helper/corpus-awareness"
WITNESSES = {
    "CA-01": ("test_ca01_current_selection",),
    "CA-02": ("test_ca02_unrelated_addition", "test_ca02_removed_or_unknown",
              "test_ca02_changed_pins", "test_ca02_changed_repository"),
    "CA-03": ("test_ca03_order_is_not_drift_or_health", "test_ca03_digests_survive_removal"),
}


class HelperSpecDContractTests(unittest.TestCase):
    def test_requirements_have_named_discoverable_test_witnesses(self):
        for name in ("spec.md", "verify.md"):
            ids = re.findall(r"^### Requirement: (CA-\d+) ", (SPEC / name).read_text(), re.MULTILINE)
            self.assertEqual(len(ids), len(set(ids)))
            self.assertEqual(set(ids), set(WITNESSES))
        discovered = set(unittest.defaultTestLoader.getTestCaseNames(test_helper_corpus.CorpusAwarenessTests))
        for requirement, tests in WITNESSES.items():
            with self.subTest(requirement=requirement):
                self.assertTrue(tests)
                self.assertLessEqual(set(tests), discovered)
