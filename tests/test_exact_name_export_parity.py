"""Identity repair must preserve graph content and distinguish same short names."""
import copy
import unittest

from scripts.check_exact_name_export import compare_exports


class ExactNameExportParityTests(unittest.TestCase):
    def setUp(self):
        self.exact = {
            "nodes": [
                {"fullName": "not_iff", "name": "not_iff", "module": "A", "kind": "thm"},
                {"fullName": "B.not_iff", "name": "not_iff", "module": "B", "kind": "thm"},
                {"fullName": "C.not_iff", "name": "not_iff", "module": "C", "kind": "thm"},
                {"fullName": "D.use", "name": "use", "module": "D", "kind": "thm"},
            ],
            "edges": [{"source": "not_iff", "target": "D.use", "kind": "value"}],
        }
        self.legacy = copy.deepcopy(self.exact)
        self.legacy["nodes"][0]["fullName"] = "A.not_iff"

    def test_exact_identity_repairs_ambiguous_alias_without_losing_edges(self):
        result = compare_exports(self.legacy, self.exact, ("A", "B", "C", "D"))
        self.assertEqual(result["changed_node_names"], 1)
        self.assertEqual(result["raw_edges"], 1)
        self.assertEqual(result["normalized_edges"], 1)
        self.assertEqual(result["legacy_ambiguous"]["not_iff"],
                         ["A.not_iff", "B.not_iff", "C.not_iff"])

    def test_rejects_lost_or_changed_edges(self):
        for edges in ([], [{"source": "B.not_iff", "target": "D.use", "kind": "value"}]):
            with self.subTest(edges=edges), self.assertRaises(ValueError):
                compare_exports(self.legacy, {**self.exact, "edges": edges}, ("A", "D"))

    def test_rejects_unknown_endpoint_without_alias_guess(self):
        raw = copy.deepcopy(self.exact)
        raw["edges"][0]["source"] = "missing"
        legacy = copy.deepcopy(self.legacy)
        legacy["edges"] = raw["edges"]
        with self.assertRaises(ValueError):
            compare_exports(legacy, raw, ("A", "D"))
