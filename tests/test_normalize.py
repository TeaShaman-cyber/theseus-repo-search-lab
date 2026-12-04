import json
import unittest
from pathlib import Path

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.model import EvidenceGrade
from theseus_repo_search.normalize import normalize_leandepviz

FIXTURE = Path(__file__).parent / "fixtures" / "raw_leandepviz.json"


class NormalizeLeanDepVizTests(unittest.TestCase):
    def load_fixture(self):
        return json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_filters_external_nodes_and_inverts_native_edge_direction(self):
        nodes, edges = normalize_leandepviz(
            self.load_fixture(),
            source_commit="abc123",
            root_modules=("Zeta23",),
            producer_ref="LeanDepViz@7859d91",
        )
        self.assertEqual(
            [node.id for node in nodes],
            ["lean:Zeta23.Tiny.a", "lean:Zeta23.Tiny.b"],
        )
        self.assertEqual([node.name for node in nodes], ["a", "b"])
        self.assertEqual([node.kind for node in nodes], ["thm", "thm"])
        self.assertEqual([node.module for node in nodes], ["Zeta23.Tiny", "Zeta23.Tiny"])
        self.assertEqual([node.source_commit for node in nodes], ["abc123", "abc123"])
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0].source_id, "lean:Zeta23.Tiny.b")
        self.assertEqual(edges[0].target_id, "lean:Zeta23.Tiny.a")
        self.assertEqual(edges[0].relation, "value_dependency")
        self.assertEqual(edges[0].producer, "LeanDepViz@7859d91")
        self.assertEqual(
            edges[0].evidence_grade,
            EvidenceGrade.ELABORATED_VALUE_DEPENDENCY,
        )

    def test_static_edge_preserves_source_reference_evidence_grade(self):
        raw = {
            "nodes": [
                {"module": "Theorems.Thm_dep", "fullName": "dep", "name": "dep", "kind": "theorem"},
                {"module": "Theorems.Thm_use", "fullName": "use", "name": "use", "kind": "theorem"},
            ],
            "edges": [
                {"source": "dep", "target": "use", "kind": "static"}
            ],
        }
        nodes, edges = normalize_leandepviz(
            raw,
            source_commit="abc123",
            root_modules=("Theorems",),
            producer_ref="theseus/static-source@1",
        )
        self.assertEqual([node.id for node in nodes], ["lean:dep", "lean:use"])
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0].source_id, "lean:use")
        self.assertEqual(edges[0].target_id, "lean:dep")
        self.assertEqual(edges[0].relation, "static_reference")
        self.assertEqual(edges[0].evidence_grade, EvidenceGrade.STATIC_REFERENCE)

    def test_sorts_nodes_and_edges_and_removes_duplicate_edges(self):
        raw = self.load_fixture()
        raw["nodes"] = list(reversed(raw["nodes"]))
        raw["edges"].extend([
            {"source":"Zeta23.Tiny.a","target":"Zeta23.Tiny.b","kind":"value"},
            {"source":"Zeta23.Tiny.b","target":"Zeta23.Tiny.a","kind":"type"},
        ])
        nodes, edges = normalize_leandepviz(
            raw,
            source_commit="abc123",
            root_modules=("Zeta23",),
            producer_ref="LeanDepViz@7859d91",
        )
        self.assertEqual([n.id for n in nodes], sorted(n.id for n in nodes))
        self.assertEqual(len(edges), 2)
        self.assertEqual(
            [(e.source_id, e.target_id, e.relation, e.producer) for e in edges],
            sorted((e.source_id, e.target_id, e.relation, e.producer) for e in edges),
        )


    def test_non_list_collections_fail_closed(self):
        for key in ("nodes", "edges"):
            with self.subTest(key=key):
                raw = self.load_fixture()
                raw[key] = None
                with self.assertRaises(RepoSearchError) as caught:
                    normalize_leandepviz(
                        raw,
                        source_commit="abc123",
                        root_modules=("Zeta23",),
                        producer_ref="LeanDepViz@7859d91",
                    )
                self.assertEqual(caught.exception.code, "BLOCKED_ARTIFACT_INTEGRITY")
                self.assertIn(key, str(caught.exception))

    def test_non_object_rows_report_collection_and_index(self):
        for collection, label in (("nodes", "node[1]"), ("edges", "edge[1]")):
            with self.subTest(collection=collection):
                raw = self.load_fixture()
                raw[collection][1] = None
                with self.assertRaises(RepoSearchError) as caught:
                    normalize_leandepviz(
                        raw, source_commit="abc123", root_modules=("Zeta23",),
                        producer_ref="LeanDepViz@7859d91",
                    )
                self.assertEqual(caught.exception.code, "BLOCKED_ARTIFACT_INTEGRITY")
                self.assertIn(label, str(caught.exception))

    def test_malformed_node_fields_fail_closed_without_string_coercion(self):
        raw = self.load_fixture()
        raw["nodes"] = [
            {"module": "Zeta23.Tiny", "fullName": None, "name": None, "kind": None}
        ]
        raw["edges"] = []
        with self.assertRaises(RepoSearchError) as caught:
            normalize_leandepviz(
                raw,
                source_commit="abc123",
                root_modules=("Zeta23",),
                producer_ref="LeanDepViz@7859d91",
            )
        self.assertEqual(caught.exception.code, "BLOCKED_ARTIFACT_INTEGRITY")
        self.assertIn("node[0].fullName", str(caught.exception))

    def test_required_empty_string_fields_fail_closed(self):
        baseline = {
            "module": "Zeta23.Tiny",
            "fullName": "Zeta23.Tiny.a",
            "name": "a",
            "kind": "thm",
        }
        for field in ("module", "fullName", "name", "kind"):
            with self.subTest(field=field):
                raw = self.load_fixture()
                node = dict(baseline)
                node[field] = ""
                raw["nodes"] = [node]
                raw["edges"] = []
                with self.assertRaises(RepoSearchError) as caught:
                    normalize_leandepviz(
                        raw,
                        source_commit="abc123",
                        root_modules=("Zeta23",),
                        producer_ref="LeanDepViz@7859d91",
                    )
                self.assertEqual(caught.exception.code, "BLOCKED_ARTIFACT_INTEGRITY")
                self.assertIn(f"node[0].{field}", str(caught.exception))

    def test_duplicate_full_name_fails_closed(self):
        raw = self.load_fixture()
        raw["nodes"] = [raw["nodes"][0], dict(raw["nodes"][0])]
        raw["edges"] = []
        with self.assertRaises(RepoSearchError) as caught:
            normalize_leandepviz(
                raw,
                source_commit="abc123",
                root_modules=("Zeta23",),
                producer_ref="LeanDepViz@7859d91",
            )
        self.assertEqual(caught.exception.code, "BLOCKED_ARTIFACT_INTEGRITY")
        self.assertIn("duplicate LeanDepViz fullName", str(caught.exception))

    def test_malformed_edge_fields_fail_closed(self):
        for field in ("source", "target", "kind"):
            with self.subTest(field=field):
                raw = self.load_fixture()
                raw["edges"][0][field] = None
                with self.assertRaises(RepoSearchError) as caught:
                    normalize_leandepviz(
                        raw, source_commit="abc123", root_modules=("Zeta23",),
                        producer_ref="LeanDepViz@7859d91",
                    )
                self.assertEqual(caught.exception.code, "BLOCKED_ARTIFACT_INTEGRITY")
                self.assertIn(f"edge[0].{field}", str(caught.exception))

    def test_unique_short_endpoint_alias_resolves_exported_top_level_name(self):
        raw = {
            "nodes": [
                {"module": "Zeta23.Mod", "fullName": "Zeta23.Mod.dep", "name": "dep", "kind": "thm"},
                {"module": "Zeta23.Mod", "fullName": "Zeta23.Mod.use", "name": "use", "kind": "thm"},
            ],
            "edges": [
                {"source": "dep", "target": "use", "kind": "value"}
            ],
        }
        nodes, edges = normalize_leandepviz(
            raw,
            source_commit="abc123",
            root_modules=("Zeta23",),
            producer_ref="LeanDepViz@7859d91",
        )
        self.assertEqual(
            [node.id for node in nodes],
            ["lean:Zeta23.Mod.dep", "lean:Zeta23.Mod.use"],
        )
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0].source_id, "lean:Zeta23.Mod.use")
        self.assertEqual(edges[0].target_id, "lean:Zeta23.Mod.dep")

    def test_ambiguous_short_endpoint_resolves_unique_synthetic_top_level_candidate(self):
        raw = {
            "nodes": [
                {"module": "Zeta23.Top", "fullName": "Zeta23.Top.CS", "name": "CS", "kind": "inductive"},
                {"module": "Zeta23.Other.Module", "fullName": "Zeta23.Other.CS", "name": "CS", "kind": "def"},
                {"module": "Zeta23.Top", "fullName": "Zeta23.Top.use", "name": "use", "kind": "thm"},
            ],
            "edges": [
                {"source": "CS", "target": "use", "kind": "value"}
            ],
        }
        nodes, edges = normalize_leandepviz(
            raw,
            source_commit="abc123",
            root_modules=("Zeta23",),
            producer_ref="LeanDepViz@7859d91",
        )
        self.assertEqual(len(nodes), 3)
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0].source_id, "lean:Zeta23.Top.use")
        self.assertEqual(edges[0].target_id, "lean:Zeta23.Top.CS")

    def test_ambiguous_short_endpoint_alias_fails_closed(self):
        raw = {
            "nodes": [
                {"module": "Zeta23.A", "fullName": "Zeta23.A.foo", "name": "foo", "kind": "thm"},
                {"module": "Zeta23.B", "fullName": "Zeta23.B.foo", "name": "foo", "kind": "thm"},
                {"module": "Zeta23.C", "fullName": "Zeta23.C.use", "name": "use", "kind": "thm"},
            ],
            "edges": [
                {"source": "foo", "target": "use", "kind": "value"}
            ],
        }
        with self.assertRaises(RepoSearchError) as caught:
            normalize_leandepviz(
                raw,
                source_commit="abc123",
                root_modules=("Zeta23",),
                producer_ref="LeanDepViz@7859d91",
            )
        self.assertEqual(caught.exception.code, "BLOCKED_ARTIFACT_INTEGRITY")
        self.assertIn("ambiguous LeanDepViz edge endpoint", str(caught.exception))

    def test_unknown_endpoint_fails_closed_instead_of_being_filtered(self):
        raw = self.load_fixture()
        raw["edges"] = [
            {"source":"Zeta23.Tiny.missing","target":"Zeta23.Tiny.b","kind":"value"}
        ]
        with self.assertRaises(RepoSearchError) as caught:
            normalize_leandepviz(
                raw,
                source_commit="abc123",
                root_modules=("Zeta23",),
                producer_ref="LeanDepViz@7859d91",
            )
        self.assertEqual(caught.exception.code, "BLOCKED_ARTIFACT_INTEGRITY")
        self.assertIn("unknown LeanDepViz edge endpoint", str(caught.exception))

    def test_unknown_edge_kind_blocks_normalization(self):
        raw = self.load_fixture()
        raw["edges"] = [
            {"source":"Zeta23.Tiny.a","target":"Zeta23.Tiny.b","kind":"mystery"}
        ]
        with self.assertRaises(RepoSearchError) as caught:
            normalize_leandepviz(
                raw,
                source_commit="abc123",
                root_modules=("Zeta23",),
                producer_ref="LeanDepViz@7859d91",
            )
        self.assertEqual(caught.exception.code, "BLOCKED_ARTIFACT_INTEGRITY")
        self.assertIn("unknown LeanDepViz edge kind: mystery", str(caught.exception))
