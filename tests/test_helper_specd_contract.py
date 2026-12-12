"""Check declared requirement/test links; behavioral verification is separate."""
import re
import unittest
from pathlib import Path

import test_agent_cli
import test_discovery_selection
import test_helper_corpus
import test_helper_discovery
import test_helper_evidence_packet
import test_helper_evidence_selection
import test_helper_graph_ranking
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


RANKING_WITNESSES = {
    "GR-01": ("test_gr01_rejects_stale_and_wrong_target", "test_gr01_rejects_invalid_requests",
              "test_gr01_rejects_malformed_or_inconsistent_graph"),
    "GR-02": ("test_gr02_value_only_cycle_and_deterministic_ties", "test_gr02_zero_distance_and_depth_bound"),
    "GR-03": ("test_gr03_partial_and_preview", "test_gr03_no_witness_is_not_absence"),
}


PACKET_WITNESSES = {
    "EP-01": ("test_ep01_rejects_conflicting_identity", "test_ep01_preserves_independent_degraded_status"),
    "EP-02": ("test_ep02_exact_roundtrip_and_shared_edges", "test_ep02_different_edge_provenance_is_not_deduplicated",
              "test_ep02_rejects_bad_references"),
    "EP-03": ("test_ep03_byte_budget_exact", "test_ep03_invalid_bounds_and_estimates"),
}


SELECTION_WITNESSES = {
    "ES-01": ("test_es01_bounds",),
    "ES-02": ("test_es02_partial_whole_paths_and_empty_block", "test_es02_degraded_retrieval_and_zero_path"),
    "ES-03": ("test_es03_exact_independent_enumeration", "test_es03_objectives_choose_different_paths",
              "test_es03_greedy_explicit_and_deterministic"),
}


DISCOVERY_WITNESSES = {
    "ND-01": ("test_nd01_finite_order_and_budget", "test_nd01_invalid_limit",
              "test_partial_only_keeps_lexical_candidates_without_remote_graph", "test_full_and_exact_hits_still_enriched"),
    "ND-02": ("test_nd02_wrong_identity_refused", "test_nd02_individual_failures_preserved",
              "test_nd02_unavailable_is_not_no_signal", "test_nd02_archive_revision_binding",
              "test_strong_occurrence_of_same_root_is_not_suppressed_by_weak_one"),
    "ND-03": ("test_nd03_discover_matches_direct_graph_and_context", "test_explicit_graph_search_and_evidence_unchanged"),
}


class HelperSpecDContractTests(unittest.TestCase):
    def test_requirements_have_named_discoverable_test_witnesses(self):
        cases = (
            (SPEC, WITNESSES, test_helper_corpus.CorpusAwarenessTests),
            (SPEC.parent / "discovery", DISCOVERY_WITNESSES, test_helper_discovery.DiscoveryTests),
            (SPEC.parent / "evidence-routing", ROUTING_WITNESSES, test_helper_routing.RoutingTests),
            (SPEC.parent / "graph-ranking", RANKING_WITNESSES, test_helper_graph_ranking.GraphRankingTests),
            (SPEC.parent / "evidence-packet", PACKET_WITNESSES, test_helper_evidence_packet.EvidencePacketTests),
            (SPEC.parent / "evidence-selection", SELECTION_WITNESSES, test_helper_evidence_selection.EvidenceSelectionTests),
        )
        for spec, witnesses, test_class in cases:
            for name in ("spec.md", "verify.md"):
                ids = re.findall(r"^### Requirement: ((?:CA|ER|GR|EP|ES|ND)-\d+) ", (spec / name).read_text(), re.MULTILINE)
                self.assertEqual(len(ids), len(set(ids)))
                self.assertEqual(set(ids), set(witnesses))
            discovered = set(unittest.defaultTestLoader.getTestCaseNames(test_class))
            if spec.name == "discovery":
                discovered.update(unittest.defaultTestLoader.getTestCaseNames(test_agent_cli.AgentCliTests))
                discovered.update(unittest.defaultTestLoader.getTestCaseNames(test_discovery_selection.DiscoverySelectionTests))
            for requirement, tests in witnesses.items():
                with self.subTest(requirement=requirement):
                    self.assertTrue(tests)
                    self.assertLessEqual(set(tests), discovered)

    def test_ranking_cli_witness_is_discoverable(self):
        self.assertIn("test_rank_branches_uses_existing_exact_graph",
                      unittest.defaultTestLoader.getTestCaseNames(test_agent_cli.AgentCliTests))

    def test_packet_cli_witness_is_discoverable(self):
        self.assertIn("test_evidence_packet_matches_independent_rank_and_context",
                      unittest.defaultTestLoader.getTestCaseNames(test_agent_cli.AgentCliTests))

    def test_selection_cli_witness_is_discoverable(self):
        self.assertIn("test_select_evidence_matches_existing_packet",
                      unittest.defaultTestLoader.getTestCaseNames(test_agent_cli.AgentCliTests))
