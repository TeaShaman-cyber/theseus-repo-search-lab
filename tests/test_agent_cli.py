import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_retrieval

from theseus_repo_search import cli
from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus


class AgentCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db, _ = test_retrieval.RetrievalTests().build_db(Path(self.tmp.name))
        self.identity = "a" * 64
        self.item = AcceptedCorpus("zeta", "tag", "asset", "receipt", "descriptor", self.identity, "b"*64)
        self.catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "example/repo", (self.item,))
        self.local = sqlite3.connect(self.db)
        self.addCleanup(self.local.close)
        self.local.execute("INSERT OR REPLACE INTO meta VALUES ('artifact_identity', ?)", (self.identity,))
        self.local.commit()
        self.client = Mock()
        self.client.get_database.return_value = {"hostname": "db.example"}
        self.client.query_rows.side_effect = lambda _h, _t, sql, args=(): self.local.execute(sql,args).fetchall()

    def invoke(self, *args):
        with patch.dict("os.environ", {"REPO_SEARCH_CATALOG": "/example/catalog.json",
                        "REPO_SEARCH_TURSO_ORGANIZATION": "example",
                        "REPO_SEARCH_TURSO_PLATFORM_URL": "https://turso.int.exe.xyz"}, clear=True), patch.object(cli, "load_accepted_catalog", return_value=self.catalog), patch.object(cli, "_turso_client", return_value=self.client), patch.object(cli, "_emit") as emit:
            rc = cli.main(["query", *args])
        return rc, emit.call_args.args[0]

    def test_corpora_lists_catalog_not_live_availability(self):
        rc, result = self.invoke("corpora")
        self.assertEqual(rc, 0)
        self.assertEqual(result["corpora"][0]["artifact_identity"], self.identity)
        self.assertEqual(result["availability"], "NOT_CHECKED")
        self.client.get_database.assert_not_called()

    def test_search_carries_artifact_identity(self):
        rc, result = self.invoke("search", "moment", "--limit", "2")
        self.assertEqual(rc, 0)
        self.assertEqual(result["searched_corpora"], 1)
        self.assertTrue(result["hits"])
        self.assertEqual(result["hits"][0]["artifact_identity"], self.identity)

    def test_graph_and_context_use_same_profile(self):
        for op in ("deps", "rdeps", "context"):
            rc, result = self.invoke(op, "zeta", "Zeta23.Tiny.lemmaR_tight_two")
            self.assertEqual(rc, 0)
            self.assertEqual(result["artifact_identity"], self.identity)
            self.assertEqual(result["source_id"], "zeta")

    def test_rank_branches_uses_existing_exact_graph(self):
        source = "lean:Zeta23.Tiny.lemmaR_tight_two"
        target = "lean:Zeta23.Tiny.N0star_lower_moment"
        rc, result = self.invoke("rank-branches", "zeta", target, "--candidate", source,
                                 "--candidate", "lean:Unwitnessed", "--depth", "1")
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["artifact_identity"], self.identity)
        self.assertEqual(result["ranked"][0]["candidate_id"], source)
        self.assertEqual(result["ranked"][0]["distance"], 1)
        self.assertEqual(result["ranked"][0]["path"][0]["target_id"], target)
        self.assertEqual(result["unwitnessed"], ["lean:Unwitnessed"])
        self.assertEqual(result["bounds"], {"depth": 1, "max_edges": 200})

    def test_evidence_packet_matches_independent_rank_and_context(self):
        from theseus_repo_search.helper_evidence_packet import expand_packet
        target = "lean:Zeta23.Tiny.N0star_lower_moment"
        candidate = "lean:Zeta23.Tiny.lemmaR_tight_two"
        args = ("zeta", target, "--candidate", candidate, "--depth", "1")
        _, rank = self.invoke("rank-branches", *args)
        _, context = self.invoke("context", "zeta", target, "--depth", "0")
        rc, packet = self.invoke("evidence-packet", *args)
        self.assertEqual(rc, 0)
        self.assertEqual(expand_packet(packet), (rank, context))
        self.assertEqual(packet["status"], "FOUND")
        self.assertEqual(packet["source_token_budget"], 4000)

    def test_select_evidence_matches_existing_packet(self):
        from theseus_repo_search.helper_evidence_packet import (
            expand_packet,
            packet_bytes,
        )
        target = "lean:Zeta23.Tiny.N0star_lower_moment"
        candidate = "lean:Zeta23.Tiny.lemmaR_tight_two"
        args = ("zeta", target, "--candidate", candidate, "--depth", "1")
        _, original = self.invoke("evidence-packet", *args)
        rc, selected = self.invoke("select-evidence", *args, "--objective", "paths", "--algorithm", "exact")
        self.assertEqual(rc, 0)
        self.assertEqual(selected["status"], "FOUND")
        self.assertEqual(expand_packet(selected["packet"]), expand_packet(original))
        self.assertEqual(selected["metrics"], {"edges": 1, "paths": 1, "entrances": 1})
        self.assertEqual(selected["omitted_candidates"], [])
        self.assertLessEqual(len(packet_bytes(selected)), selected["max_bytes"])

    def test_path(self):
        rc, result = self.invoke("path", "zeta", "Zeta23.Tiny.lemmaR_tight_two", "Zeta23.Tiny.N0star_lower_moment")
        self.assertEqual(rc, 0)
        self.assertTrue(result["found"])

    def test_path_context_preserves_path_and_target_source(self):
        source = "Zeta23.Tiny.lemmaR_tight_two"
        target = "Zeta23.Tiny.N0star_lower_moment"
        _, path = self.invoke("path", "zeta", "lean:" + source, "lean:" + target)
        _, context = self.invoke("context", "zeta", "lean:" + target, "--depth", "0")
        rc, result = self.invoke("path-context", "zeta", source, target)
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["path"]["edges"], path["edges"])
        self.assertEqual(result["context"]["chunks"], context["chunks"])
        self.assertEqual(result["identity"]["artifact_identity"], self.identity)
        self.assertEqual(result["bounds"]["context_depth"], 0)

    def test_path_context_missing_path_is_unknown(self):
        rc, result = self.invoke("path-context", "zeta", "Zeta23.Tiny.N0star_lower_moment",
                                 "Zeta23.Tiny.lemmaR_tight_two", "--depth", "0")
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertFalse(result["path"]["found"])

    def test_path_context_missing_source_chunk_is_degraded(self):
        rc, result = self.invoke("path-context", "zeta", "Zeta23.Tiny.lemmaR_tight_two",
                                 "Zeta23.Tiny.N0star_lower_moment", "--token-budget", "1")
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "DEGRADED")
        self.assertFalse(result["context"]["chunks"])
        _, direct = self.invoke("context", "zeta", "Zeta23.Tiny.N0star_lower_moment",
                                "--depth", "0", "--token-budget", "1")
        self.assertEqual(direct["status"], "DEGRADED")
        self.assertEqual(result["context"]["omitted_chunks"], direct["omitted_chunks"])
        self.assertEqual(result["context"]["missing_source"], [])
        self.assertTrue(result["path"]["found"])


    def test_path_context_preserves_partial_path_status(self):
        source = "Zeta23.Tiny.lemmaR_tight_two"
        target = "Zeta23.Tiny.N0star_lower_moment"
        _, path = self.invoke("path", "zeta", "lean:" + source, "lean:" + target)
        _, context = self.invoke("context", "zeta", "lean:" + target, "--depth", "0")
        path["status"] = "DEGRADED"
        path["complete_within_scope"] = False
        result = cli._path_context_payload(path, context, "lean:" + source, "lean:" + target,
                                           depth=5, max_edges=200, token_budget=4000)
        self.assertEqual(result["status"], "DEGRADED")
        self.assertFalse(result["path"]["complete_within_scope"])

    def test_path_context_rejects_identity_drift(self):
        from theseus_repo_search.errors import RepoSearchError

        source = "Zeta23.Tiny.lemmaR_tight_two"
        target = "Zeta23.Tiny.N0star_lower_moment"
        _, path = self.invoke("path", "zeta", "lean:" + source, "lean:" + target)
        _, context = self.invoke("context", "zeta", "lean:" + target, "--depth", "0")
        for key, value in (("artifact_identity", "different"), ("source_revision", "different"),
                           ("scope_root_modules_truncated", True), ("target_id", "lean:wrong")):
            with self.subTest(key=key), self.assertRaises(RepoSearchError):
                cli._path_context_payload(path, {**context, key: value}, "lean:" + source,
                                          "lean:" + target, depth=5, max_edges=200, token_budget=4000)

    def test_scoped_search_rejects_unknown_corpus(self):
        rc, result = self.invoke("search", "moment", "--source", "missing")
        self.assertEqual(rc, 2)
        self.assertEqual(result["status"], "BLOCKED")
        self.client.get_database.assert_not_called()

    def test_partial_search_reports_unavailable(self):
        self.client.get_database.return_value = None
        rc, result = self.invoke("search", "moment")
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertEqual(result["searched_corpora"], 0)

    def test_profile_missing_fails_closed(self):
        with patch.dict("os.environ", {}, clear=True), patch.object(cli, "_emit") as emit:
            self.assertEqual(cli.main(["query", "search", "moment"]), 2)
        self.assertEqual(emit.call_args.args[0]["code"], "BLOCKED_QUERY_PROFILE")

    def test_profile_explicit_flags(self):
        with patch.dict("os.environ", {}, clear=True), patch.object(cli, "load_accepted_catalog", return_value=self.catalog), patch.object(cli, "_emit"):
            self.assertEqual(cli.main(["query", "--catalog", "catalog.json", "corpora"]), 0)

    def test_graph_search_preserves_lexical_when_graph_unavailable(self):
        from theseus_repo_search.errors import RepoSearchError

        with patch.object(cli, "_agent_kusto_client", side_effect=RepoSearchError("UNAVAILABLE_KUSTO_AUTH", "unavailable")):
            rc, result = self.invoke("graph-search", "moment", "--limit", "2")
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "DEGRADED")
        self.assertEqual(result["graph_status"], "UNAVAILABLE")
        self.assertTrue(result["hits"])
        self.assertEqual(result["searched_corpora"], 1)

    def test_graph_search_passes_search_seeds_and_bounds(self):
        with patch.object(cli, "_agent_kusto_client"), patch.object(cli, "expand_search_hits", return_value={
                "graph_status": "FOUND", "graphs": [], "graph_seeds": 1}) as expand:
            rc, result = self.invoke("graph-search", "moment", "--limit", "2", "--depth", "1", "--graph-limit", "3", "--reverse")
        self.assertEqual(rc, 0)
        self.assertEqual(result["backend"], "turso+kusto")
        self.assertTrue(expand.call_args.args[2])
        self.assertEqual(expand.call_args.kwargs, {"depth": 1, "limit": 3, "reverse": True})

    def test_grouped_graph_search_exposes_bounded_occurrence_provenance(self):
        with patch.object(cli, "_agent_kusto_client"), patch.object(cli, "expand_search_hits", return_value={
                "graph_status": "FOUND", "graphs": [], "graph_seeds": 1}):
            rc, result = self.invoke("graph-search", "moment", "--limit", "2", "--grouped")
        self.assertEqual(rc, 0)
        self.assertEqual(result["grouping"]["candidate_limit_per_corpus"], 6)
        self.assertEqual(result["grouping"]["coverage"], "bounded_candidates_only")
        self.assertEqual(result["graph_coverage"], "selected_group_representatives_only")
        for hit, group in zip(result["hits"], result["groups"], strict=True):
            self.assertEqual(hit["candidate_id"], group["representative_candidate_id"])
            self.assertEqual(len(group["occurrences"]), group["occurrence_count"])
            self.assertEqual(result["grouping"]["occurrence_encoding"], "representative_delta_v1")
            for row in group["occurrences"]:
                occurrence = {**{k: v for k, v in hit.items() if k != "text" and k not in row.get("omit", [])},
                              **row["overrides"]}
                self.assertEqual(occurrence["artifact_identity"], self.identity)
                self.assertNotIn("text", occurrence)

    def test_nd03_discover_matches_direct_graph_and_context(self):
        with patch.object(cli, "_agent_kusto_client"), patch.object(cli, "expand_search_hits", return_value={
                "graph_status": "FOUND", "graphs": [], "graph_seeds": 5, "graph_unavailable": []}):
            _, direct = self.invoke("graph-search", "moment", "--mode", "evidence")
            rc, result = self.invoke("discover", "moment", "--mode", "evidence")
        self.assertEqual(rc, 0)
        self.assertEqual(result["discovery"], direct)
        self.assertTrue(result["contexts"])
        self.assertLessEqual(len(result["contexts"]), 2)
        for row in result["contexts"]:
            _, context = self.invoke("context", row["source_id"], row["root"],
                                     "--depth", "1", "--max-edges", "30", "--token-budget", "1000")
            self.assertEqual(row["evidence"], context)

    def test_nd01_discover_empty_no_graph_or_context(self):
        with patch.object(cli, "_agent_kusto_client") as kusto, patch.object(cli, "query_graph") as context:
            rc, result = self.invoke("discover", "zz_missing_probe_zz")
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["contexts"], [])
        kusto.assert_not_called()
        context.assert_not_called()

    def test_nd02_discover_preserves_graph_failure(self):
        from theseus_repo_search.errors import RepoSearchError

        with patch.object(cli, "_agent_kusto_client", side_effect=RepoSearchError("UNAVAILABLE_KUSTO_AUTH", "unavailable")):
            rc, result = self.invoke("discover", "moment", "--context-limit", "1")
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "DEGRADED")
        self.assertEqual(result["discovery"]["graph_status"], "UNAVAILABLE")
        self.assertTrue(result["discovery"]["hits"])

    def test_nd02_discover_preserves_context_failure(self):
        from theseus_repo_search.errors import RepoSearchError

        with patch.object(cli, "_agent_kusto_client"), patch.object(cli, "expand_search_hits", return_value={
                "graph_status": "FOUND", "graphs": [], "graph_seeds": 5, "graph_unavailable": []}), patch.object(
                    cli, "_turso_graph_query_payload", side_effect=RepoSearchError("UNAVAILABLE_LOCAL_GRAPH", "unavailable")):
            rc, result = self.invoke("discover", "moment", "--context-limit", "1")
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "DEGRADED")
        self.assertTrue(result["discovery"]["hits"])
        self.assertEqual(result["contexts"][0]["failure"]["code"], "UNAVAILABLE_LOCAL_GRAPH")

    def test_nd02_discover_preserves_context_timeout(self):
        with patch.object(cli, "_agent_kusto_client"), patch.object(cli, "expand_search_hits", return_value={
                "graph_status": "FOUND", "graphs": [], "graph_seeds": 5, "graph_unavailable": []}), patch.object(
                    cli, "_turso_graph_query_payload", side_effect=TimeoutError("native graph session timed out")):
            rc, result = self.invoke("discover", "moment", "--context-limit", "1")
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "DEGRADED")
        self.assertTrue(result["discovery"]["hits"])
        self.assertEqual(result["contexts"][0]["status"], "UNAVAILABLE")
        self.assertEqual(result["contexts"][0]["failure"]["code"], "UNAVAILABLE_LOCAL_GRAPH")

    def test_graph_search_empty_does_not_need_kusto(self):
        with patch.object(cli, "_agent_kusto_client") as client:
            rc, result = self.invoke("graph-search", "zz_missing_probe_zz")
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["graph_status"], "NOT_RUN")
        client.assert_not_called()

    def test_reach_all_uses_entire_catalog_without_turso(self):
        with patch.object(cli, "_agent_kusto_client"), patch.object(cli, "federated_reach", return_value={
                "status": "FOUND", "searched_corpora": 1}) as reach_all:
            rc, result = self.invoke("reach-all", "A", "--reverse")
        self.assertEqual(rc, 0)
        self.assertEqual(result["searched_corpora"], 1)
        self.assertEqual(reach_all.call_args.args[0], self.catalog)
        self.client.get_database.assert_not_called()

    def test_overlap_runs_read_only_scan_with_profile(self):
        rc, result = self.invoke("overlap", "--limit", "1")
        self.assertEqual(rc, 0)
        self.assertEqual(result["searched_corpora"], 1)
        self.assertEqual(result["shared_names"], 0)
        self.assertEqual(result["scanned_nodes"], self.local.execute("SELECT count(*) FROM nodes").fetchone()[0])
        self.assertEqual(result["filter"], "theorem_candidates_v1")

    def test_overlap_unavailable_is_not_empty_success(self):
        self.client.get_database.return_value = None
        rc, result = self.invoke("overlap")
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertEqual(result["unavailable_corpora"], 1)
