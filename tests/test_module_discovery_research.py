"""Research controls for lexical metadata discovery, not semantic ranking."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests import test_projection
from theseus_repo_search.accepted_catalog import AcceptedCorpus
from theseus_repo_search.projection import build_projection
from theseus_repo_search.split_projection import build_split_projection
from theseus_repo_search.split_turso import split_projection_sha256

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research/module-discovery"))
try:
    from module_discovery import default_cache, discover, discover_cached, tokens
    from replay import compare, validate_context
finally:
    sys.path.pop(0)


class ModuleDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE nodes (id TEXT, name TEXT, module TEXT, source_path TEXT)")
        self.db.executemany("INSERT INTO nodes VALUES (?,?,?,?)", [
            ("lean:A.cost_triangle", "cost_triangle", "A.EditDistance.Metric", "A/EditDistance/Metric.lean"),
            ("lean:A.cost_symm", "cost_symm", "A.EditDistance.Metric", "A/EditDistance/Metric.lean"),
            ("lean:A.model", "model", "A.EditDistance.Model", "A/EditDistance/Model.lean"),
            ("lean:B.cost_triangle", "cost_triangle", "B.EditApproximation.Distance", "B/EditApproximation/Distance.lean"),
            ("lean:C.other", "other", "C.ResourceAnalysis", None),
        ])

    def test_normalizes_identifier_boundaries_not_semantic_synonyms(self):
        self.assertEqual(tokens("DBSP.ResourceAnalysis"), ("dbsp", "resource", "analysis"))
        self.assertEqual(tokens("editDistance"), tokens("edit_distance"))
        self.assertEqual(tokens("editDistance"), tokens("edit distance"))
        self.assertNotEqual(tokens("Levenshtein"), tokens("edit distance"))

    def test_module_phrase_does_not_match_discontiguous_words(self):
        result = discover(self.db, "editDistance", module_limit=5, candidate_limit=5)
        self.assertEqual(result["status"], "CANDIDATE")
        self.assertEqual([x["module"] for x in result["modules"]],
                         ["A.EditDistance.Metric", "A.EditDistance.Model"])
        self.assertEqual(result["matched_modules"], 2)

    def test_explicit_name_filter_does_not_invent_declaration(self):
        result = discover(self.db, "edit distance", name="triangle", module_limit=5, candidate_limit=5)
        self.assertEqual(result["matched_modules"], 1)
        self.assertEqual(result["modules"][0]["candidates"], [
            {"declaration_id": "lean:A.cost_triangle", "name": "cost_triangle",
             "source_path": "A/EditDistance/Metric.lean"}])
        self.assertEqual(discover(self.db, "Levenshtein")["status"], "UNKNOWN")

    def test_truncation_is_visible_at_both_boundaries(self):
        result = discover(self.db, "edit distance", module_limit=1, candidate_limit=1)
        self.assertEqual(result["status"], "DEGRADED")
        self.assertEqual(result["omitted_modules"], 1)
        self.assertEqual(result["modules"][0]["omitted_candidates"], 1)

    def test_no_tokens_and_out_of_bound_budgets_rejected(self):
        for query, options in (("???", {}), ("edit", {"module_limit": 0}),
                               ("edit", {"candidate_limit": 51}), ("edit", {"name": "???"})):
            with self.subTest(query=query, options=options), self.assertRaises(ValueError):
                discover(self.db, query, **options)

    def test_missing_projection_is_unavailable_not_no_signal(self):
        item = AcceptedCorpus("c", "tag", "package", "receipt", "descriptor",
                              "a" * 64, "b" * 64, split_projection_sha256="c" * 64)
        with tempfile.TemporaryDirectory() as tmp:
            result = discover_cached(item, Path(tmp), "d" * 64, "editDistance")
        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertEqual(result["artifact_identity"], item.artifact_identity)
        self.assertEqual(result["catalog_sha256"], "d" * 64)
        self.assertNotIn("modules", result)

    def test_missing_source_path_is_not_fabricated(self):
        result = discover(self.db, "resource analysis")
        self.assertIsNone(result["modules"][0]["candidates"][0]["source_path"])

    def test_replay_reads_verified_projection_not_unreceipted_sqlite(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            artifact = cache / "artifact"
            test_projection.ProjectionTests().build_artifact(artifact)
            full = cache / "full.sqlite"
            fingerprint = build_projection(artifact, full)
            with sqlite3.connect(full) as conn:
                identity = conn.execute("SELECT value FROM meta WHERE key='artifact_identity'").fetchone()[0]
            root = cache / "split-v1" / identity
            stale = root / "000-unreceipted"
            stale.mkdir(parents=True)
            (stale / "search.sqlite").write_bytes(b"not a database")
            receipt = build_split_projection(full, root / fingerprint, fingerprint)
            item = AcceptedCorpus("c", "tag", "package", "receipt", "descriptor",
                                  identity, "b" * 64, split_projection_sha256=split_projection_sha256(receipt))
            result = compare(item, cache, "d" * 64, "control", "Zeta23.Tiny")
            self.assertEqual(result["metadata"]["full_projection_fingerprint"], fingerprint)
            self.assertEqual(result["metadata"]["matched_modules"], 1)
            self.assertEqual(result["metadata"]["modules"][0]["matched_candidates"], 2)

    def test_default_cache_honors_configured_environment(self):
        with patch.dict("os.environ", {"REPO_SEARCH_GRAPH_CACHE": "/tmp/custom-graph-cache"}):
            self.assertEqual(default_cache(), Path("/tmp/custom-graph-cache"))

    def test_replay_rejects_wrong_status_identity_or_edge_even_when_optimized(self):
        root = "lean:OAI.EditDistortion.cost_triangle"
        metadata = {"catalog_sha256": "c", "artifact_identity": "a",
                    "source_revision": "r", "source_id": "s",
                    "split_projection_sha256": "p"}
        edge = {"source_id": root, "target_id": "lean:OAI.EditDistortion.cost_spec",
                "evidence_grade": "ELABORATED_VALUE_DEPENDENCY"}
        valid = {**metadata, "status": "FOUND", "target_id": root, "graph_edges": [edge]}
        validate_context(valid, metadata, root)
        for key, wrong in (("status", "UNKNOWN"), ("target_id", "wrong"),
                           ("catalog_sha256", "wrong"), ("artifact_identity", "wrong"),
                           ("source_revision", "wrong"), ("source_id", "wrong"),
                           ("split_projection_sha256", "wrong"), ("graph_edges", []),
                           ("graph_edges", [{**edge, "source_id": "wrong"}]),
                           ("graph_edges", [{**edge, "evidence_grade": "LEXICAL_HIT"}])):
            with self.subTest(key=key, wrong=wrong), self.assertRaises(ValueError):
                validate_context({**valid, key: wrong}, metadata, root)
