"""Automatic enrichment must not promote partial lexical overlap."""
import unittest
from argparse import Namespace
from dataclasses import replace
from unittest.mock import Mock, patch

from tests.test_multicorpus import _search_hit
from theseus_repo_search.accepted_catalog import (
    AcceptedCatalog,
    AcceptedCorpus,
    accepted_catalog_sha256,
)
from theseus_repo_search.cli import agent_search_payload
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.helper_discovery import compose_discovery
from theseus_repo_search.multicorpus import MultiCorpusHit, MultiCorpusResult


class DiscoverySelectionTests(unittest.TestCase):
    def setUp(self):
        self.catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "owner/repo", (
            AcceptedCorpus("a", "tag", "asset", "receipt", "descriptor", "a"*64, "b"*64),
        ))
        self.digest = accepted_catalog_sha256(self.catalog)
        self.args = Namespace(operation="discover", query="hitting set transversal",
                              source_id=None, limit=5, mode="discovery", grouped=False,
                              depth=2, graph_limit=30, reverse=False)

    def hit(self, root, text, match_mode="any_terms"):
        row = replace(_search_hit(declaration_id=root, source_row_id=root or "row"),
                      text=text, match_mode=match_mode)
        return MultiCorpusHit("a::"+(root or "row"), "a", 1, row)

    def run_query(self, hits, factory, **changes):
        args = Namespace(**{**vars(self.args), **changes})
        search = Mock(return_value=MultiCorpusResult(self.digest, 1, (), tuple(hits)))
        result = agent_search_payload(args, self.catalog, search_catalog=search,
                                      graph_client=factory, lexical_backend="postgres")
        return result, search

    def test_partial_only_keeps_lexical_candidates_without_remote_graph(self):
        weak = self.hit("lean:Weak", "hitting time of a set")
        unbound = self.hit(None, "a transversal of a set")
        graph_client = Mock(side_effect=AssertionError("weak hits must not trigger graph"))
        result, search = self.run_query([weak, unbound], graph_client)
        self.assertTrue(search.call_args.kwargs["grouped"])
        self.assertEqual(search.call_args.kwargs["ranking"], "coverage")
        self.assertEqual(len(result["hits"]), 2)
        self.assertEqual(result["lexical_status"], "CANDIDATE")
        self.assertEqual(result["status"], "DEGRADED")
        self.assertEqual(result["graph_status"], "NOT_RUN")
        self.assertEqual(result["graph_skipped"][0]["candidate_id"], weak.candidate_id)
        self.assertEqual(result["graph_unavailable"][0]["code"], "NO_DECLARATION_ID")
        context = Mock(side_effect=AssertionError("weak hit must not trigger context"))
        output = compose_discovery(self.catalog, result, context)
        self.assertEqual(output["contexts"], [])
        self.assertEqual(output["context_skipped"][0]["root"], "lean:Weak")
        self.assertEqual(output["unbound_hits"], 1)
        graph_client.assert_not_called()
        context.assert_not_called()

    def test_full_and_exact_hits_still_enriched(self):
        strong = self.hit("lean:Strong", "hitting set transversal")
        exact = self.hit("lean:Exact", None, "exact")
        weak = self.hit("lean:Weak", "hitting time")
        factory = Mock()
        graph = {"graph_status": "FOUND", "graph_seeds": 2, "graphs": [], "graph_unavailable": []}
        with patch("theseus_repo_search.cli.expand_search_hits", return_value=graph) as expand:
            result, _ = self.run_query([weak, strong, exact], factory)
        self.assertEqual(expand.call_args.args[2], (strong, exact))
        self.assertEqual(result["graph_status"], "DEGRADED")
        self.assertEqual(len(result["hits"]), 3)
        context = Mock(side_effect=lambda s,r: {"status": "UNAVAILABLE"})
        output = compose_discovery(self.catalog, result, context)
        self.assertEqual([c.args[1] for c in context.call_args_list], ["lean:Strong", "lean:Exact"])
        self.assertEqual(len(output["context_skipped"]), 1)

    def test_skipped_root_does_not_spend_context_limit(self):
        weak = self.hit("lean:Weak", "hitting time")
        strong = self.hit("lean:Strong", "hitting set transversal")
        overflow = self.hit("lean:Overflow", "hitting set transversal")
        graph = {"graph_status": "FOUND", "graph_seeds": 2, "graphs": [], "graph_unavailable": []}
        with patch("theseus_repo_search.cli.expand_search_hits", return_value=graph):
            result, _ = self.run_query([weak, strong, overflow], Mock())
        context = Mock(return_value={"status": "UNAVAILABLE"})
        output = compose_discovery(self.catalog, result, context, context_limit=1)
        context.assert_called_once_with("a", "lean:Strong")
        self.assertEqual([x["root"] for x in output["context_skipped"]], ["lean:Weak"])
        self.assertEqual([x["root"] for x in output["omitted_exact"]], ["lean:Overflow"])

    def test_provider_failure_preserves_unbound_receipts(self):
        strong = self.hit("lean:Strong", "hitting set transversal")
        unbound = self.hit(None, "hitting time")
        with patch("theseus_repo_search.cli.expand_search_hits",
                   side_effect=RepoSearchError("UNAVAILABLE_KUSTO", "unavailable")):
            result, _ = self.run_query([strong, unbound], Mock())
        self.assertEqual(result["graph_status"], "UNAVAILABLE")
        self.assertEqual([x["code"] for x in result["graph_unavailable"]],
                         ["UNAVAILABLE_KUSTO", "NO_DECLARATION_ID"])
        self.assertEqual(len(result["hits"]), 2)

    def test_strong_occurrence_of_same_root_is_not_suppressed_by_weak_one(self):
        weak = self.hit("lean:Shared", "hitting time")
        strong = self.hit("lean:Shared", "hitting set transversal")
        graph = {"graph_status": "FOUND", "graph_seeds": 1, "graphs": [], "graph_unavailable": []}
        with patch("theseus_repo_search.cli.expand_search_hits", return_value=graph) as expand:
            result, _ = self.run_query([weak, strong], Mock())
        self.assertEqual(expand.call_args.args[2], (strong,))
        self.assertEqual(result["graph_skipped"], [])
        context = Mock(return_value={"status": "UNAVAILABLE"})
        output = compose_discovery(self.catalog, result, context)
        context.assert_called_once_with("a", "lean:Shared")
        self.assertNotIn("context_skipped", output)

    def test_explicit_graph_search_and_evidence_unchanged(self):
        weak = self.hit("lean:Weak", "hitting time")
        graph = {"graph_status": "FOUND", "graphs": [], "graph_unavailable": []}
        for change in ({"operation":"graph-search"}, {"mode":"evidence"}):
            with self.subTest(change=change), patch("theseus_repo_search.cli.expand_search_hits", return_value=graph) as expand:
                result, search = self.run_query([weak], Mock(), **change)
                self.assertEqual(expand.call_args.args[2], (weak,))
                self.assertNotIn("ranking", search.call_args.kwargs)
                self.assertFalse(search.call_args.kwargs["grouped"])
                self.assertNotIn("graph_skipped", result)
