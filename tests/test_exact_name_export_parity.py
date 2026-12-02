"""Identity repair must preserve graph content and distinguish same short names."""
import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from scripts.check_exact_name_export import compare_exports, main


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

    def test_rejects_changed_node_metadata(self):
        raw = copy.deepcopy(self.exact)
        raw["nodes"][0]["kind"] = "def"
        with self.assertRaisesRegex(ValueError, "node metadata"):
            compare_exports(self.legacy, raw, ("A", "D"))

    def test_rejects_duplicate_exact_identity(self):
        raw = copy.deepcopy(self.exact)
        legacy = copy.deepcopy(self.legacy)
        raw["nodes"].append(raw["nodes"][0])
        legacy["nodes"].append(legacy["nodes"][0])
        with self.assertRaisesRegex(ValueError, "duplicate exact name"):
            compare_exports(legacy, raw, ("A", "D"))

    def test_cli_reports_exact_scope_and_preserves_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, value in (("legacy", self.legacy), ("exact", self.exact),
                                ("descriptor", {"root_modules": ["A", "D"]})):
                (root / name).write_text(json.dumps(value))
            output = io.StringIO()
            with redirect_stdout(output):
                main(["--legacy", str(root / "legacy"), "--exact", str(root / "exact"),
                      "--descriptor", str(root / "descriptor")])
            result = json.loads(output.getvalue())
            self.assertEqual(result["normalized_nodes"], 2)
            self.assertEqual(result["normalized_edges"], 1)
            self.assertEqual(json.loads((root / "exact").read_text()), self.exact)
