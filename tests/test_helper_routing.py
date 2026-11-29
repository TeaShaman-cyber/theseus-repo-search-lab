"""ER-01 through ER-03 behavioral scenarios."""
import unittest
from dataclasses import replace
from pathlib import Path

from theseus_repo_search.accepted_catalog import (
    accepted_catalog_sha256,
    load_accepted_catalog,
)
from theseus_repo_search.helper_routing import recommend_followup
from theseus_repo_search.model import EvidenceGrade
from theseus_repo_search.multicorpus import MultiCorpusHit, MultiCorpusResult
from theseus_repo_search.retrieval import SearchHit


class RoutingTests(unittest.TestCase):
    def setUp(self):
        catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
        self.entry, self.other = catalog.corpora[:2]
        self.old = replace(catalog, corpora=(self.entry,))
        self.current = replace(catalog, corpora=(self.entry, self.other))
        hit = SearchHit(
            declaration_id="lean:Example.root", declaration_hint="Example.hint",
            source_kind="git", source_revision="rev", source_authority=None,
            source_path="Example.lean", source_start_line=1, source_end_line=2,
            evidence_grade=EvidenceGrade.LEXICAL_HIT, score=1.0, text="theorem root",
            created_from_authoritative_source=True,
        )
        self.selected = MultiCorpusHit(self.entry.source_id + "::lean:Example.root",
                                      self.entry.source_id, 1, hit)
        self.result = MultiCorpusResult(accepted_catalog_sha256(self.old), 1, (), (self.selected,))

    def route(self, intent="snippet", *, result=None, current=None, target=None, candidate=None):
        return recommend_followup(result or self.result, self.old, current or self.current,
                                  candidate or self.selected.candidate_id, intent, target=target)

    def test_er01_wrong_digest_and_missing_or_duplicate_selection(self):
        for result, candidate in (
            (replace(self.result, catalog_sha256="wrong"), self.selected.candidate_id),
            (self.result, "absent"),
            (replace(self.result, hits=(self.selected, self.selected)), self.selected.candidate_id),
        ):
            with self.subTest(result=result, candidate=candidate):
                decision = self.route(result=result, candidate=candidate)
                self.assertEqual(decision.status, "ERROR")
                self.assertIsNone(decision.argv)

    def test_er01_inconsistent_source_or_candidate_binding(self):
        for member in (
            replace(self.selected, source_id=self.other.source_id),
            replace(self.selected, candidate_id="wrong"),
        ):
            with self.subTest(member=member):
                result = replace(self.result, hits=(member,))
                decision = self.route("deps", result=result, candidate=member.candidate_id)
                self.assertEqual(decision.status, "ERROR")
                self.assertIsNone(decision.argv)

    def test_er02_malformed_graph_binding(self):
        for root in ("Example.root", "lean:", "lean:" + "x"*508):
            with self.subTest(root=root):
                hit = replace(self.selected.hit, declaration_id=root)
                member = replace(self.selected, hit=hit, candidate_id=self.entry.source_id + "::" + root)
                decision = self.route("deps", result=replace(self.result, hits=(member,)),
                                      candidate=member.candidate_id)
                self.assertEqual(decision.status, "ERROR")
                self.assertIsNone(decision.argv)

    def test_er01_grouped_member_not_representative(self):
        lexical = replace(self.selected.hit, declaration_id=None, source_row_id="chunk")
        member = replace(self.selected, candidate_id=self.entry.source_id + "::chunk", hit=lexical)
        result = replace(self.result, groups=((self.selected, member),))
        decision = self.route(result=result, candidate=member.candidate_id)
        self.assertEqual(decision.status, "READY")
        self.assertEqual(decision.candidate_id, member.candidate_id)

    def test_er01_catalog_addition_and_replacement(self):
        decision = self.route()
        self.assertEqual(decision.status, "READY")
        self.assertTrue(decision.reconciliation.federation_stale)
        current = replace(self.current, corpora=(replace(self.entry, artifact_identity="0"*64), self.other))
        decision = self.route("deps", current=current)
        self.assertEqual(decision.status, "UNKNOWN")
        self.assertIsNone(decision.argv)

    def test_er02_snippet_and_dependencies(self):
        self.assertEqual(self.route().text, "theorem root")
        self.assertIsNone(self.route().argv)
        decision = self.route("deps")
        self.assertEqual(decision.status, "PROBE")
        self.assertEqual(decision.argv, ("query", "deps", self.entry.source_id,
                                        "lean:Example.root", "--depth", "1", "--max-edges", "200"))

    def test_er02_exact_path_target(self):
        decision = self.route("path", target="lean:Example.target")
        self.assertEqual(decision.status, "PROBE")
        self.assertEqual(decision.argv, ("query", "path-context", self.entry.source_id,
                                        "lean:Example.root", "lean:Example.target", "--depth", "5",
                                        "--max-edges", "200", "--token-budget", "1000"))

    def test_er02_missing_and_invalid_inputs(self):
        lexical = replace(self.selected.hit, declaration_id=None, source_row_id="chunk", text=None)
        member = replace(self.selected, candidate_id=self.entry.source_id + "::chunk", hit=lexical)
        result = replace(self.result, hits=(member,))
        for intent in ("snippet", "deps", "path"):
            with self.subTest(intent=intent):
                decision = self.route(intent, result=result, candidate=member.candidate_id)
                self.assertEqual(decision.status, "UNKNOWN")
                self.assertIsNone(decision.argv)
        self.assertEqual(self.route("path").status, "UNKNOWN")
        self.assertEqual(self.route("path", target="--help").status, "ERROR")
        self.assertEqual(self.route("prove").status, "NO_CALL")

    def test_er03_decision_is_not_execution(self):
        decision = self.route("deps")
        self.assertEqual(decision.availability, "NOT_CHECKED")
        self.assertEqual(decision.candidate_id, self.selected.candidate_id)
        self.assertEqual(decision.artifact_identity, self.entry.artifact_identity)
        self.assertEqual(decision.source_id, self.entry.source_id)
        self.assertTrue(decision.reason)
        self.assertIsNone(decision.text)

    def test_er02_quoted_lean_id(self):
        root = "lean:«odd name».root"
        member = replace(self.selected, hit=replace(self.selected.hit, declaration_id=root),
                         candidate_id=self.entry.source_id + "::" + root)
        decision = self.route("path", result=replace(self.result, hits=(member,)),
                              candidate=member.candidate_id, target="lean:«other name».target")
        self.assertEqual(decision.status, "PROBE")
        self.assertIn(root, decision.argv)
        self.assertIn("lean:«other name».target", decision.argv)

    def test_er03_option_shaped_source_and_explicit_identity(self):
        for source in ("--help", "part::name"):
            with self.subTest(source=source):
                entry = replace(self.entry, source_id=source)
                catalog = replace(self.old, corpora=(entry,))
                member = replace(self.selected, source_id=source,
                                 candidate_id=source + "::lean:Example.root")
                result = MultiCorpusResult(accepted_catalog_sha256(catalog), 1, (), (member,))
                decision = recommend_followup(result, catalog, catalog, member.candidate_id, "deps")
                self.assertEqual(decision.source_id, source)
                if source.startswith("-"):
                    self.assertEqual(decision.status, "ERROR")
                    self.assertIsNone(decision.argv)
                else:
                    self.assertEqual(decision.status, "PROBE")
