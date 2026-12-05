import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tests.test_coverage_ranking import hit
from theseus_repo_search import cli
from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.multicorpus import UnavailableCorpus, federate_search
from theseus_repo_search.search_pages import create_snapshot, read_page
from theseus_repo_search.turso_query import search_turso_catalog


def catalog():
    return AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "example/repo", tuple(
        AcceptedCorpus(s, "tag", "a", "r", "descriptor", "a"*64, "b"*64) for s in ("a", "b")))


class SearchPagesTests(unittest.TestCase):
    def payload(self, grouped=False):
        with patch("theseus_repo_search.turso_query._search_one", side_effect=[
            [hit("a1", "alpha"), hit("a2", "alpha beta")],
            [hit("b1", "alpha beta"), hit("b2", "beta")],
        ]) as search:
            result = search_turso_catalog(catalog(), Mock(), query="alpha beta", limit=1,
                                          workers=1, grouped=grouped, ranking="coverage", snapshot_budget=2)
        self.assertEqual([c.kwargs["limit"] for c in search.call_args_list], [2,2])
        args = cli.build_parser().parse_args(["query", "search", "alpha beta", "--limit", "1"])
        return cli._multicorpus_payload(args, result, catalog=catalog())

    def test_fixed_roster_pages_preserve_all_hits_and_provenance(self):
        for grouped in (False, True):
            with self.subTest(grouped=grouped), tempfile.TemporaryDirectory() as d:
                p = Path(d)/"snapshot.json"
                payload = self.payload(grouped)
                first = create_snapshot(p, payload, 1)
                self.assertEqual(len(payload["hits"]), 3 if grouped else 4)
                pages = [first]
                while pages[-1]["pagination"]["next_cursor"]:
                    pages.append(read_page(p, pages[-1]["pagination"]["next_cursor"]))
                self.assertEqual([h for page in pages for h in page["hits"]], payload["hits"])
                if grouped:
                    self.assertEqual([g for page in pages for g in page["groups"]], payload["groups"])
                    self.assertEqual(sum(page["grouping"]["returned_occurrence_count"] for page in pages), 4)
                self.assertEqual(read_page(p), first)
                self.assertEqual(pages[-1]["pagination"]["coverage"], "bounded_candidates_only")
                self.assertTrue(pages[-1]["pagination"]["exhausted"])
                self.assertEqual(p.stat().st_mode & 0o777, 0o600)

    def test_reject_different_snapshot_invalid_cursor_and_corruption(self):
        with tempfile.TemporaryDirectory() as d:
            p, q = (Path(d)/name for name in ("p","q"))
            payload = self.payload()
            cursor = create_snapshot(p, payload, 1)["pagination"]["next_cursor"]
            create_snapshot(q, payload, 2)
            for path, token in ((q,cursor),(p,"bad"),(p,cursor.rsplit(".",1)[0]+".999")):
                with self.assertRaises(RepoSearchError):
                    read_page(path, token)
            p.write_bytes(p.read_bytes().replace(b"alpha", b"alter"))
            with self.assertRaises(RepoSearchError):
                read_page(p, cursor)

    def test_no_overwrite_and_offline_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"snapshot"
            first = create_snapshot(p, self.payload(), 1)
            raw = p.read_bytes()
            with self.assertRaises(RepoSearchError):
                create_snapshot(p, self.payload(), 1)
            self.assertEqual(p.read_bytes(), raw)
            with patch.dict(os.environ, {}, clear=True), patch.object(cli, "_turso_client") as turso, patch.object(cli, "load_accepted_catalog") as load, patch.object(cli,"_emit") as emit:
                self.assertEqual(cli.main(["query","search-page",str(p),"--cursor",first["pagination"]["next_cursor"]]),0)
                self.assertEqual(emit.call_args.args[0]["pagination"]["offset"],1)
                turso.assert_not_called()
                load.assert_not_called()

    def test_partial_and_empty_roster_keep_status(self):
        for status in ("DEGRADED","UNKNOWN"):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as d:
                payload = self.payload()
                payload.update(status=status,hits=[],unavailable_corpora=int(status=="DEGRADED"))
                first = create_snapshot(Path(d)/"s",payload,5)
                self.assertEqual(first["status"],status)
                self.assertTrue(first["pagination"]["exhausted"])
                self.assertIsNone(first["pagination"]["next_cursor"])

    def test_reject_invalid_grouped_snapshot_before_publish(self):
        for case in ("missing_groups", "missing_grouping", "length",
                     "non_object", "empty_occurrences", "count", "representative"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as d:
                payload = self.payload(grouped=True)
                if case == "missing_groups":
                    del payload["groups"]
                elif case == "missing_grouping":
                    del payload["grouping"]
                elif case == "length":
                    payload["groups"].pop()
                elif case == "non_object":
                    payload["groups"][0] = None
                elif case == "empty_occurrences":
                    payload["groups"][0].update(occurrences=[], occurrence_count=0)
                elif case == "count":
                    payload["groups"][0]["occurrence_count"] = -1
                elif case == "representative":
                    payload["groups"][0]["representative_candidate_id"] = "unrelated"
                path = Path(d) / "snapshot"
                with self.assertRaises(RepoSearchError) as caught:
                    create_snapshot(path, payload, 1)
                self.assertEqual(caught.exception.code, "BLOCKED_SEARCH_SNAPSHOT")
                self.assertFalse(path.exists())

    def test_snapshot_budget_bounds_before_reads(self):
        for budget in (0,51,True):
            with self.subTest(budget=budget), patch("theseus_repo_search.turso_query._search_one") as search:
                with self.assertRaises(RepoSearchError):
                    search_turso_catalog(catalog(),Mock(),query="alpha",snapshot_budget=budget)
                search.assert_not_called()

    def test_snapshot_budget_caps_selected_corpora_before_reads(self):
        large = AcceptedCatalog(
            "theseus.repo-search.accepted-catalog.v1", "example/repo",
            tuple(AcceptedCorpus(f"source-{i}", "tag", "a", "r", "descriptor",
                                 "a" * 64, "b" * 64) for i in range(201)),
        )
        with patch("theseus_repo_search.turso_query._search_one", return_value=[]) as search:
            with self.assertRaisesRegex(RepoSearchError, "10000 candidate slots"):
                search_turso_catalog(large, Mock(), query="alpha", snapshot_budget=50)
            search.assert_not_called()
            result = search_turso_catalog(
                large, Mock(), query="alpha", source_id="source-0",
                grouped=True, ranking="coverage", snapshot_budget=3,
            )
            search.assert_called_once()
            self.assertEqual(search.call_args.kwargs["limit"], 3)
            self.assertEqual(result.candidate_limit_per_corpus, 3)
            self.assertEqual(result.searched_corpora, 1)

    def test_partial_pages_keep_actual_failure_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            result = federate_search(
                (("a", lambda: [hit("a1", "alpha"), hit("a2", "beta")]),),
                (UnavailableCorpus("b","UNAVAILABLE_PROJECTION","fixture unavailable"),),
                catalog_sha256="d"*64, limit=2)
            args = cli.build_parser().parse_args(["query","search","alpha beta","--limit","1"])
            payload = cli._multicorpus_payload(args,result,catalog=catalog())
            p=Path(d)/"snapshot"
            first=create_snapshot(p,payload,1)
            second=read_page(p,first["pagination"]["next_cursor"])
            for page in (first,second):
                self.assertEqual(page["status"],"DEGRADED")
                self.assertEqual(page["unavailable"],payload["unavailable"])
                self.assertEqual(page["searched_corpora"],1)
                self.assertEqual(page["pagination"]["current_availability"],"NOT_RECHECKED")

    def test_snapshot_size_limit_does_not_leave_partial_file(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"snapshot"
            with patch("theseus_repo_search.search_pages.MAX_BYTES",100), self.assertRaises(RepoSearchError):
                create_snapshot(p,self.payload(),1)
            self.assertFalse(p.exists())
            self.assertEqual(list(Path(d).iterdir()),[])

    def test_cli_capture_explicit_budget(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"snapshot"
            with patch.object(cli,"load_accepted_catalog",return_value=catalog()), patch.object(cli,"_turso_client"), patch.object(cli,"_emit") as emit, patch("theseus_repo_search.turso_query._search_one",return_value=[hit("a","alpha beta")]) as search:
                rc=cli.main(["query","--catalog","fixture.json","--organization","fixture","search","alpha beta","--ranking","coverage","--limit","1","--snapshot",str(p),"--candidate-budget","7"])
                self.assertEqual(rc,0)
                self.assertEqual([c.kwargs["limit"] for c in search.call_args_list],[7,7])
                page=emit.call_args.args[0]
                self.assertEqual(page["pagination"]["total"],2)
                self.assertEqual(page["ranking"]["candidate_limit_per_corpus"],7)
                self.assertEqual(read_page(p),page)
